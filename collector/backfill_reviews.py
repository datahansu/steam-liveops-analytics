"""
리뷰 백필 (과거 리뷰를 한 번에 채워 넣기)

    python -m collector.backfill_reviews count                  # 게임별 리뷰 개수만 세기 (저장 안 함)
    python -m collector.backfill_reviews run --app-id 3321460   # 한 게임 리뷰를 받아서 BigQuery에 저장
    python -m collector.backfill_reviews run --app-id 3321460 --cursor "<로그에 찍힌 값>"   # 끊긴 곳부터 이어받기

기간: 2026-03-01 00:00 UTC ~ 실행 시각
- 붉은사막 출시(2026-03-19) 전부터 시작해서, 모든 게임을 같은 기간으로 맞춰요 (DiD는 기간이 같아야 비교 가능).

저장
- steam_raw.reviews: 리뷰 (작성자는 가명 값 author_hash만)
- steam_raw.review_authors: 가명 값 ↔ steamid 연결표 (유저 패널 구성용, 외부 공개 금지)
- 5,000개마다 나눠서 저장해요. 중간에 끊겨도 앞에서 저장한 건 남아 있어요.
- 이어받기나 재실행으로 같은 리뷰가 두 번 들어갈 수 있어요 → 정제 단계에서 recommendation_id로 중복 제거.
"""

from __future__ import annotations

import argparse
import math
import os
import sys
from datetime import datetime, timezone

from collector import steam_api as sa
from collector.main import load_games

WINDOW_START = datetime(2026, 3, 1, tzinfo=timezone.utc)
PAGE_SIZE = 100          # 한 번에 받을 수 있는 최대 리뷰 수
SEC_PER_REQUEST = 1.5    # 쉬는 시간 포함 예상
FLUSH_EVERY = 5_000      # 이만큼 모이면 BigQuery에 저장


# ── count: 개수만 세기 ──────────────────────────────
def count_reviews(client: sa.SteamClient, games: list[dict], start: datetime, end: datetime) -> list[dict]:
    """게임마다 요청 2번: ① 기간을 걸고 total_matching(기간 안 리뷰 수) ② 기간 없이 전체 리뷰 수.

    기간을 걸면 스팀이 요약(query_summary)도 그 기간 기준으로만 줘서, 전체 수는 따로 물어봐야 해요.
    """
    rows = []
    for g in games:
        try:
            resp = client.fetch_reviews(
                g["app_id"], int(start.timestamp()), int(end.timestamp()), num_per_page=1
            )
            in_window = int(resp.get("total_matching", 0))
            all_resp = client.fetch_reviews(g["app_id"], num_per_page=1)
            all_time = all_resp.get("query_summary", {}).get("total_reviews")
            rows.append({"game": g["name"], "role": g["role"], "in_window": in_window, "all_time": all_time})
        except Exception as e:  # noqa: BLE001
            rows.append({"game": g["name"], "role": g["role"], "error": str(e)})
    return rows


def print_count_report(rows: list[dict], start: datetime, end: datetime) -> int:
    print(f"기간: {start:%Y-%m-%d} ~ {end:%Y-%m-%d %H:%M} UTC\n")
    print(f"{'게임':<22}{'역할':<9}{'기간 안 리뷰':>12}{'전체 리뷰':>12}{'요청 수':>9}{'예상 시간':>10}")
    total_reviews = total_requests = 0
    for r in rows:
        if "error" in r:
            print(f"{r['game']:<22}{r['role']:<9}  오류: {r['error'][:60]}")
            continue
        n = r["in_window"]
        req = math.ceil(n / PAGE_SIZE)
        total_reviews += n
        total_requests += req
        all_time = f"{r['all_time']:,}" if r["all_time"] is not None else "-"
        print(f"{r['game']:<22}{r['role']:<9}{n:>12,}{all_time:>12}{req:>9,}{req * SEC_PER_REQUEST / 60:>8.0f}분")
    print(f"\n합계: 리뷰 {total_reviews:,}개 · 요청 {total_requests:,}번 · 예상 {total_requests * SEC_PER_REQUEST / 3600:.1f}시간")
    return 1 if all("error" in r for r in rows) else 0


# ── run: 실제로 받아서 저장 ─────────────────────────
def run_backfill(client, loader, game: dict, start: datetime, end: datetime, salt: str, cursor: str = "*") -> dict:
    """한 게임의 리뷰를 페이지마다 받아서, FLUSH_EVERY개씩 BigQuery에 저장해요.

    끝나는 조건: 받은 리뷰가 0개이거나, 다음 페이지 표시(cursor)가 바뀌지 않을 때.
    """
    collected_at = datetime.now(timezone.utc).isoformat()
    s, e = int(start.timestamp()), int(end.timestamp())
    buf_reviews: list[dict] = []
    buf_authors: list[dict] = []
    saved = pages = 0
    seen_ids: set[str] = set()   # 같은 실행 안에서 중복 방지

    def flush() -> None:
        nonlocal saved
        if buf_reviews:
            saved += loader.load("reviews", list(buf_reviews))
            loader.load("review_authors", list(buf_authors))
            print(f"  [저장] 누적 {saved:,}개 · 이어받기용 cursor: {cursor}", flush=True)
            buf_reviews.clear()
            buf_authors.clear()

    while True:
        resp = client.fetch_reviews(game["app_id"], s, e, cursor=cursor, num_per_page=PAGE_SIZE)
        pages += 1
        reviews, authors = sa.parse_reviews(resp, game, collected_at, salt)
        new_reviews = [r for r in reviews if r["recommendation_id"] not in seen_ids]
        seen_ids.update(r["recommendation_id"] for r in new_reviews)
        buf_reviews += new_reviews
        buf_authors += authors

        next_cursor = resp.get("cursor")
        done = not reviews or not next_cursor or next_cursor == cursor
        cursor = next_cursor or cursor   # 저장 로그에는 '다음에 받을 페이지' 표시가 찍혀요
        if pages % 20 == 0:
            print(f"  {pages}페이지 · 받은 리뷰 {len(seen_ids):,}개", flush=True)
        if len(buf_reviews) >= FLUSH_EVERY or done:
            flush()
        if done:
            break

    return {"pages": pages, "saved": saved, "expected": int(resp.get("total_matching", 0) or 0)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="리뷰 백필")
    parser.add_argument("mode", choices=["count", "run"])
    parser.add_argument("--app-id", type=int, help="run: 받을 게임 번호 (config/games.yaml)")
    parser.add_argument("--cursor", default="*", help="run: 끊긴 곳부터 이어받을 때 로그의 cursor 값")
    args = parser.parse_args(argv)

    games = load_games()
    end = datetime.now(timezone.utc)

    if args.mode == "count":
        rows = count_reviews(sa.SteamClient(), games, WINDOW_START, end)
        return print_count_report(rows, WINDOW_START, end)

    # run
    game = next((g for g in games if g["app_id"] == args.app_id), None)
    if game is None:
        print(f"games.yaml에 없는 게임 번호예요: {args.app_id}")
        return 1
    salt = os.environ.get("STEAMID_HASH_SALT")
    if not salt:
        print("STEAMID_HASH_SALT(가명 처리용 비밀값)가 없어요. GitHub Secrets에 STEAMID_HASH_SALT를 추가해 주세요.")
        return 1

    from collector.bigquery_loader import BigQueryLoader

    loader = BigQueryLoader(os.environ["GCP_PROJECT"])
    client = sa.SteamClient(max_retries=6)   # 오래 도니까 재시도를 넉넉하게
    print(f"{game['name']} ({game['app_id']}) 리뷰 받기: {WINDOW_START:%Y-%m-%d} ~ {end:%Y-%m-%d %H:%M} UTC", flush=True)
    result = run_backfill(client, loader, game, WINDOW_START, end, salt, cursor=args.cursor)
    print(f"\n완료: {result['pages']:,}페이지 · 저장 {result['saved']:,}개 (스팀이 알려준 기간 안 리뷰 수: {result['expected']:,})")
    return 0 if result["saved"] > 0 else 1


if __name__ == "__main__":
    sys.exit(main())
