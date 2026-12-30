"""
스팀에서 데이터를 받아오는 코드 (산지에서 재료 받아오기)

- fetch_* 함수: 스팀 서버에 요청을 보내고 응답(JSON)을 받아요.
- parse_* 함수: 받은 응답을 BigQuery에 넣기 좋은 "행(row) 목록"으로 정리해요.
  네트워크 없이도 테스트할 수 있게 받기와 정리하기를 나눠 두었어요.

사용하는 스팀 API
- 동접:        ISteamUserStats/GetNumberOfCurrentPlayers      (키 불필요)
- 업적 달성률: ISteamUserStats/GetGlobalAchievementPercentagesForApp (키 불필요)
- 업적 이름:   ISteamUserStats/GetSchemaForGame               (키 필요)
- 뉴스·패치:   ISteamNews/GetNewsForApp                       (키 불필요)
- 가격:        store.steampowered.com/api/appdetails          (키 불필요)
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from datetime import datetime, timezone

import requests

WEB_API = "https://api.steampowered.com"
STORE_API = "https://store.steampowered.com/api"

# 요청 사이에 쉬는 시간(초). 스팀 호출 제한을 넘지 않으려고 넣었어요.
REQUEST_PAUSE_SEC = 1.0


class SteamClient:
    def __init__(self, api_key: str | None = None, timeout: int = 20, max_retries: int = 3):
        self.api_key = api_key
        self.timeout = timeout
        self.max_retries = max_retries
        self.session = requests.Session()
        self.session.headers["User-Agent"] = "steam-liveops-analytics (portfolio project)"

    def _get(self, url: str, params: dict) -> dict:
        """GET 요청. 일시적인 오류(429, 5xx, 연결 끊김)는 잠깐 기다렸다가 다시 시도해요."""
        last_error: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = self.session.get(url, params=params, timeout=self.timeout)
                if resp.status_code == 429 or resp.status_code >= 500:
                    raise requests.HTTPError(f"HTTP {resp.status_code}", response=resp)
                resp.raise_for_status()
                time.sleep(REQUEST_PAUSE_SEC)
                return resp.json()
            except (requests.ConnectionError, requests.Timeout, requests.HTTPError) as e:
                status = getattr(getattr(e, "response", None), "status_code", None)
                # 400·403·404 같은 "요청 자체가 잘못된" 오류는 다시 해도 소용없어서 바로 멈춰요.
                if status is not None and 400 <= status < 500 and status != 429:
                    raise
                last_error = e
                time.sleep(5 * attempt)  # 5초, 10초, 15초 기다리며 재시도
        raise RuntimeError(f"요청 실패 ({self.max_retries}회 시도): {url}") from last_error

    # ── 받기(fetch) ────────────────────────────────
    def fetch_current_players(self, app_id: int) -> dict:
        return self._get(f"{WEB_API}/ISteamUserStats/GetNumberOfCurrentPlayers/v1/", {"appid": app_id})

    def fetch_prices(self, app_ids: list[int]) -> dict:
        # filters=price_overview 일 때만 여러 게임을 한 번에 물어볼 수 있어요. cc=kr: 한국 상점 가격.
        return self._get(
            f"{STORE_API}/appdetails",
            {"appids": ",".join(str(a) for a in app_ids), "cc": "kr", "filters": "price_overview"},
        )

    def fetch_achievement_percentages(self, app_id: int) -> dict:
        return self._get(
            f"{WEB_API}/ISteamUserStats/GetGlobalAchievementPercentagesForApp/v2/", {"gameid": app_id}
        )

    def fetch_achievement_schema(self, app_id: int) -> dict:
        if not self.api_key:
            return {}
        return self._get(
            f"{WEB_API}/ISteamUserStats/GetSchemaForGame/v2/",
            {"key": self.api_key, "appid": app_id, "l": "koreana"},
        )

    def fetch_news(self, app_id: int, count: int = 20, enddate: int | None = None) -> dict:
        # maxlength=0: 본문을 자르지 않고 전부 받기 (패치 내용 분류에 써요)
        # enddate(유닉스 초): 이 시각 이전 글만 받기 → 과거로 거슬러 올라갈 때 써요 (백필)
        params = {"appid": app_id, "count": count, "maxlength": 0}
        if enddate is not None:
            params["enddate"] = enddate
        return self._get(f"{WEB_API}/ISteamNews/GetNewsForApp/v2/", params)

    def fetch_owned_games(self, steamid: str, app_ids: list[int]) -> dict:
        """유저 1명의 게임별 플레이 기록 (프로필 공개 유저만 응답에 games가 있음).

        appids_filter를 쓰면 rtime_last_played(마지막 플레이)가 빠져서, 전체 목록을 받고 코드에서 걸러요.
        """
        body = {"steamid": steamid, "include_played_free_games": True}
        data = self._get(
            f"{WEB_API}/IPlayerService/GetOwnedGames/v1/",
            {"key": self.api_key, "input_json": json.dumps(body)},
        )
        return data.get("response", {}) or {}

    def fetch_reviews(
        self,
        app_id: int,
        date_start: int | None = None,
        date_end: int | None = None,
        cursor: str = "*",
        num_per_page: int = 100,
    ) -> dict:
        """리뷰 받기 (IUserReviewsService/GetAppReviews).

        예전 주소(store.steampowered.com/appreviews)는 2026년 10월 22일에 스팀이 없애서 이 새 주소를 써요.
        - filter=1: 최신순 / languages=all: 모든 언어 / purchase_type=1: 모든 구매 경로
        - filter_offtopic_activity=False: 리뷰 폭탄도 빼지 않고 받기 (패치 직후 반응을 봐야 해서)
        - date_start, date_end: 유닉스 시간(초). 둘 다 있어야 기간 필터가 적용돼요.
        - cursor: 다음 페이지 표시. 첫 페이지는 "*"
        """
        body = {
            "appid": app_id,
            "filter": 1,
            "languages": ["all"],
            "purchase_type": 1,
            "review_type": 0,
            "filter_offtopic_activity": False,
            "num_per_page": num_per_page,
            "cursor": cursor,
        }
        if date_start is not None and date_end is not None:
            body["date_range_start"] = date_start
            body["date_range_end"] = date_end
        data = self._get(
            f"{WEB_API}/IUserReviewsService/GetAppReviews/v1/", {"input_json": json.dumps(body)}
        )
        return data.get("response", data)


# ── 정리하기(parse) ─────────────────────────────────
# 모든 행에 collected_at(수집 시각, UTC)과 app_id, game_name을 붙여요.


def _base(collected_at: str, game: dict) -> dict:
    return {"collected_at": collected_at, "app_id": int(game["app_id"]), "game_name": game["name"]}


def parse_current_players(raw: dict, game: dict, collected_at: str) -> list[dict]:
    resp = raw.get("response", {})
    count = resp.get("player_count") if resp.get("result") == 1 else None
    return [{**_base(collected_at, game), "player_count": count}]


def parse_prices(raw: dict, games: list[dict], collected_at: str) -> list[dict]:
    rows = []
    for game in games:
        entry = raw.get(str(game["app_id"]), {})
        if not entry.get("success"):
            continue
        data = entry.get("data")
        # 무료 게임은 가격 정보가 없어서 data가 빈 목록([])으로 와요.
        po = data.get("price_overview") if isinstance(data, dict) else None
        rows.append(
            {
                **_base(collected_at, game),
                "is_free": po is None,
                "currency": po.get("currency") if po else None,
                # 스팀은 가격을 100배 한 정수로 줘요. (예: 39,500원 → 3950000) 정제 단계에서 /100.
                "initial_price": po.get("initial") if po else 0,
                "final_price": po.get("final") if po else 0,
                "discount_percent": po.get("discount_percent") if po else 0,
            }
        )
    return rows


def parse_achievements(raw_pct: dict, raw_schema: dict, game: dict, collected_at: str) -> list[dict]:
    items = raw_pct.get("achievementpercentages", {}).get("achievements", [])
    schema_list = (
        raw_schema.get("game", {}).get("availableGameStats", {}).get("achievements", []) if raw_schema else []
    )
    meta = {a.get("name"): a for a in schema_list}
    rows = []
    for item in items:
        api_name = item.get("name")
        m = meta.get(api_name, {})
        rows.append(
            {
                **_base(collected_at, game),
                "achievement_api_name": api_name,
                "display_name": m.get("displayName"),
                "description": m.get("description"),
                "hidden": bool(m.get("hidden")) if m else None,
                "percent": float(item.get("percent", 0)),  # 문자열로 올 때도 있어서 숫자로 변환
            }
        )
    return rows


def parse_news(raw: dict, game: dict, collected_at: str) -> list[dict]:
    rows = []
    for item in raw.get("appnews", {}).get("newsitems", []):
        rows.append(
            {
                **_base(collected_at, game),
                "gid": str(item.get("gid")),
                "title": item.get("title"),
                "url": item.get("url"),
                "author": item.get("author"),
                "feed_label": item.get("feedlabel"),
                "feed_name": item.get("feedname"),
                "published_at": datetime.fromtimestamp(int(item.get("date", 0)), tz=timezone.utc).isoformat(),
                # tags에 "patchnotes"가 있으면 공식 패치노트예요. 업데이트 날짜를 찾을 때 써요.
                "tags": list(item.get("tags") or []),
                "contents": item.get("contents"),
            }
        )
    return rows


def _ts(value) -> str | None:
    """유닉스 시간(초) → ISO 날짜 문자열. 0이나 빈 값은 None."""
    return datetime.fromtimestamp(int(value), tz=timezone.utc).isoformat() if value else None


def hash_steamid(steamid: str, salt: str) -> str:
    """작성자 번호를 알아볼 수 없는 값으로 바꿔요 (가명 처리).

    salt(비밀 문자열)를 섞어서, 누가 steamid를 하나씩 대입해 봐도 되돌릴 수 없게 해요.
    같은 사람이면 항상 같은 값이 나와서 "같은 사람이 쓴 리뷰인가"는 비교할 수 있어요.
    """
    return hashlib.sha256(f"{salt}:{steamid}".encode()).hexdigest()[:32]


def parse_reviews(resp: dict, game: dict, collected_at: str, salt: str) -> tuple[list[dict], list[dict]]:
    """리뷰 한 페이지 → (reviews 행 목록, review_authors 행 목록).

    원본 창고 원칙: 개인 식별 정보(steamid)만 빼고 나머지는 전부 저장.
    steamid 원본은 분석용 시트에 두지 않고, 나중에 유저 패널에 쓸 수 있게 별도 시트(review_authors)에만 둬요.
    """
    reviews, authors = [], []
    for r in resp.get("reviews", []):
        a = r.get("author") or {}
        hw = r.get("hardware") or {}
        steamid = str(a.get("steamid", ""))
        author_hash = hash_steamid(steamid, salt) if steamid else None
        reviews.append(
            {
                **_base(collected_at, game),
                "recommendation_id": str(r.get("recommendationid")),
                "author_hash": author_hash,
                "author_num_reviews": a.get("num_reviews"),
                "playtime_forever_min": a.get("playtime_forever"),
                "playtime_last_two_weeks_min": a.get("playtime_last_two_weeks"),
                "playtime_at_review_min": a.get("playtime_at_review"),
                "deck_playtime_at_review_min": a.get("deck_playtime_at_review"),
                "last_played_at": _ts(a.get("last_played")),
                "language": r.get("language"),
                "review_text": r.get("review"),
                "created_at": _ts(r.get("timestamp_created")),
                "updated_at": _ts(r.get("timestamp_updated")),
                "voted_up": r.get("voted_up"),
                "votes_up": r.get("votes_up"),
                "votes_funny": r.get("votes_funny"),
                "weighted_vote_score": float(r["weighted_vote_score"]) if r.get("weighted_vote_score") is not None else None,
                "comment_count": r.get("comment_count"),
                "steam_purchase": r.get("steam_purchase"),
                "received_for_free": r.get("received_for_free"),
                "refunded": r.get("refunded"),
                "written_during_early_access": r.get("written_during_early_access"),
                "primarily_steam_deck": r.get("primarily_steam_deck"),
                "dev_response_text": r.get("developer_response") or None,
                "dev_responded_at": _ts(r.get("timestamp_dev_responded")),
                "hw_os": hw.get("os"),
                "hw_cpu": hw.get("cpu_name"),
                "hw_gpu": hw.get("adapter_description"),
                "hw_ram_mb": hw.get("system_ram"),
                "hw_vram_mb": hw.get("vram_size"),
            }
        )
        if steamid:
            authors.append({**_base(collected_at, game), "author_hash": author_hash, "steamid": steamid})
    return reviews, authors


def parse_owned_games(resp: dict, author_hash: str, cohort_game: dict, games: list[dict], collected_at: str) -> list[dict]:
    """패널 1명의 하루 기록 → 게임별 행.

    - 비공개 프로필: games 없음 → visible=False 1행만
    - 공개 프로필: 대상 10개 게임마다 1행 (보유하지 않으면 owns=False)
    """
    base = {"collected_at": collected_at, "author_hash": author_hash, "cohort_app_id": int(cohort_game["app_id"])}
    if "games" not in resp:
        return [{**base, "app_id": int(cohort_game["app_id"]), "visible": False, "owns": None}]
    owned = {int(g["appid"]): g for g in resp.get("games") or []}
    if owned and os.environ.get("PANEL_DEBUG"):
        print("[게임 항목 칸]", sorted(next(iter(owned.values())).keys()))
    rows = []
    for g in games:
        o = owned.get(int(g["app_id"]))
        rows.append(
            {
                **base,
                "app_id": int(g["app_id"]),
                "visible": True,
                "owns": o is not None,
                "playtime_forever_min": o.get("playtime_forever") if o else None,
                "playtime_2weeks_min": o.get("playtime_2weeks", 0) if o else None,
                "last_played_at": _ts(o.get("rtime_last_played")) if o else None,
            }
        )
    return rows

