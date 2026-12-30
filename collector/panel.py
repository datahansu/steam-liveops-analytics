"""
유저 패널: 같은 리뷰어들을 정해 두고 매일 게임별 플레이 기록 찍기

    python -m collector.panel test   # 게임당 20명으로 프로필 공개 비율 확인 (저장 안 함)
    python -m collector.panel run    # 패널 전원 하루 기록 → panel_snapshots (첫 실행 때 panel_members도)

명단
- 기준일(ASOF) 전 90일 안에 리뷰를 쓴 사람 중 무작위 (고정 seed라 매일 같은 명단)
- 인원: 관찰 가능 기준 대상 500 / 비교군 200 / 붉은사막 100 → 공개 비율로 역산해 약 5,900명 뽑기
- 한 사람이 여러 게임 명단에 들어가도 API 요청은 1번
- steamid는 요청에만 쓰고 저장하지 않음 (author_hash만 저장)

이탈 판정(분석 단계): 최근 2주 플레이 0분 = 14일간 미플레이 (마지막 플레이 시각은 스팀이 주지 않음)
"""

from __future__ import annotations

import os
import statistics
import sys
from datetime import datetime, timezone

from collector import steam_api as sa
from collector.main import load_games, save_pending

ASOF = "2026-12-28T00:00:00+00:00"   # 리뷰 백필이 끝난 날. 바꾸면 명단이 바뀌므로 고정
SEED = "panel-v1"
# 목표: "공개 + 보유"로 실제 관찰 가능한 인원 (대상 500 / 비교군 200 / 붉은사막 100)
# 뽑는 인원 = 목표 ÷ (공개 비율 × 보유 비율) × 1.1(소모 대비)
# 비율은 12/30 첫 본수집 실측값 (시험 20명 값에서 갱신, 12/31부터 부족한 게임 인원 보충)
# 이미 뽑힌 사람은 순번이 고정이라 그대로 유지되고, 인원이 늘면 뒤 순번만 추가됨
PANEL_TARGET = {1808500: 500, 2073850: 500, 3321460: 100}   # 나머지 비교군은 200
TEST_RATES = {   # app_id: (공개 비율, 보유 비율) — 12/30 첫 본수집(게임당 245~1,563명) 실측값
    1808500: (0.46, 0.87), 2073850: (0.52, 0.89), 3321460: (0.47, 0.97),
    3932890: (0.69, 0.97), 594650: (0.67, 1.00), 3065800: (0.57, 0.69),
    2767030: (0.36, 0.89), 2357570: (0.49, 0.84), 1172470: (0.55, 0.90), 553850: (0.52, 0.99),
}
# 12/30 첫날 뽑은 인원. 패널에서 사람을 빼면 안 되므로 이보다 줄이지 않음 (늘리기만 가능)
FIRST_DRAW = {
    1808500: 1563, 2073850: 789, 3321460: 245, 3932890: 294, 594650: 245,
    3065800: 492, 2767030: 399, 2357570: 881, 1172470: 550, 553850: 441,
}
ATTRITION_BUFFER = 1.1
TEST_SIZE = 20


def target_size(app_id: int) -> int:
    """이 게임 명단에 뽑을 인원 (무작위 순번 1번부터 이 수까지)."""
    import math

    goal = PANEL_TARGET.get(app_id, 200)
    pub, own = TEST_RATES.get(app_id, (0.5, 0.9))
    need = math.ceil(goal / (pub * own) * ATTRITION_BUFFER)
    return max(need, FIRST_DRAW.get(app_id, 0))


def build_roster(candidates: list[dict], games: list[dict], size_fn) -> dict[int, list[dict]]:
    """후보(게임별 무작위 순번) → 게임별 명단."""
    roster: dict[int, list[dict]] = {}
    for g in games:
        n = size_fn(int(g["app_id"]))
        rows = sorted((c for c in candidates if int(c["app_id"]) == int(g["app_id"])), key=lambda c: c["sample_rank"])
        roster[int(g["app_id"])] = rows[:n]
    return roster


def snapshot(client, roster: dict[int, list[dict]], games: list[dict], collected_at: str) -> tuple[list[dict], list[str]]:
    """명단 전원의 하루 기록. 같은 사람은 1번만 요청하고 결과를 명단별로 나눠 적어요."""
    by_id = {int(g["app_id"]): g for g in games}
    app_ids = list(by_id)
    cache: dict[str, dict] = {}
    rows, errors = [], []
    for cohort_id, members in roster.items():
        for m in members:
            sid = m["steamid"]
            if sid not in cache:
                try:
                    cache[sid] = client.fetch_owned_games(sid, app_ids)
                except Exception as e:  # noqa: BLE001  한 명이 실패해도 계속
                    errors.append(f"{m['author_hash'][:8]}: {e}")
                    continue
            rows += sa.parse_owned_games(cache[sid], m["author_hash"], by_id[cohort_id], games, collected_at)
    return rows, errors


def summarize(rows: list[dict], games: list[dict], now: datetime) -> None:
    """시험용 요약: 게임별 공개 비율·보유 비율·최근 14일 활동 비율."""
    print(f"{'게임':<22}{'명단':>5}{'공개':>7}{'보유':>7}{'14일내 플레이':>12}{'2주 플레이 중앙값(분)':>20}")
    for g in games:
        gid = int(g["app_id"])
        people = {r["author_hash"]: r for r in rows if r["cohort_app_id"] == gid and r["app_id"] == gid}
        n = len(people)
        vis = [r for r in people.values() if r["visible"]]
        own = [r for r in vis if r["owns"]]
        active = [r for r in own if (r["playtime_2weeks_min"] or 0) > 0]   # 최근 2주에 플레이
        med = statistics.median([r["playtime_2weeks_min"] or 0 for r in own]) if own else 0
        pct = lambda a, b: f"{len(a) / len(b) * 100:5.0f}%" if b else "    -"
        print(f"{g['name']:<22}{n:>5}{pct(vis, people.values()) if n else '    -':>7}{pct(own, vis):>7}{pct(active, own):>12}{med:>20.0f}")


def main(argv: list[str] | None = None) -> int:
    mode = (argv or sys.argv[1:] or ["test"])[0]
    from collector.bigquery_loader import BigQueryLoader

    games = load_games()
    loader = BigQueryLoader(os.environ["GCP_PROJECT"])
    client = sa.SteamClient(api_key=os.environ["STEAM_API_KEY"], max_retries=4)
    now = datetime.now(timezone.utc)
    collected_at = now.isoformat()

    size_fn = (lambda _id: TEST_SIZE) if mode == "test" else target_size
    max_n = max(size_fn(int(g["app_id"])) for g in games)
    candidates = loader.panel_candidates(ASOF, SEED, max_n)
    roster = build_roster(candidates, games, size_fn)
    people = {m["steamid"] for ms in roster.values() for m in ms}
    print(f"패널 {mode}: 명단 {sum(map(len, roster.values())):,}자리 · 실제 {len(people):,}명 (기준일 {ASOF[:10]}, seed {SEED})\n")

    rows, errors = snapshot(client, roster, games, collected_at)
    print(f"기록 {len(rows):,}행 · 요청 실패 {len(errors)}명\n")
    summarize(rows, games, now)
    for e in errors[:10]:
        print("  [오류]", e)

    if mode == "test":
        # 응답 칸 확인용 (개인 정보 없이 칸 이름과 값 형태만)
        sample = next((r for r in rows if r.get("owns")), None)
        print("\n[응답 예시]", {k: v for k, v in (sample or {}).items() if k != "author_hash"})
        return 0

    # run: 저장 (실패하면 임시 보관함)
    tables = {"panel_snapshots": rows}
    try:   # 명단 테이블에 없는 사람만 추가 (인원을 늘린 날에는 새로 뽑힌 사람만 들어감)
        existing = {
            (r.author_hash, int(r.cohort_app_id))
            for r in loader.client.query(
                f"SELECT author_hash, cohort_app_id FROM `{loader.project}.steam_raw.panel_members`"
            ).result()
        }
    except Exception:  # noqa: BLE001  테이블이 아직 없음
        existing = set()
    new_members = [
        {"selected_at": collected_at, "author_hash": m["author_hash"], "cohort_app_id": gid,
         "sample_rank": m["sample_rank"], "asof": ASOF}
        for gid, ms in roster.items() for m in ms if (m["author_hash"], gid) not in existing
    ]
    if new_members:
        tables["panel_members"] = new_members
    failed = False
    for name, data in tables.items():
        try:
            print(f"[적재 완료] {name}: {loader.load(name, data)}행")
        except Exception as e:  # noqa: BLE001
            print(f"[적재 실패] {name}: {str(e)[:120]}")
            save_pending(name, data, collected_at)
            failed = True
    return 1 if failed or not rows else 0


if __name__ == "__main__":
    sys.exit(main())
