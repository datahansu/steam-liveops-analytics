"""
리뷰 백필 (과거 리뷰를 한 번에 채워 넣기)

    python -m collector.backfill_reviews count     # 1단계: 게임별 리뷰가 몇 개인지만 세기 (저장 안 함)

기간: 2026-03-01 00:00 UTC ~ 지금
- 붉은사막 출시(2026-03-19) 전부터 시작해서, 모든 게임을 같은 기간으로 맞춰요 (DiD는 기간이 같아야 비교 가능).
- 실제로 받아서 저장하는 run 단계는 개수를 보고 기간을 확정한 다음에 추가해요.
"""

from __future__ import annotations

import argparse
import math
import sys
from datetime import datetime, timezone

from collector import steam_api as sa
from collector.main import load_games

WINDOW_START = datetime(2026, 3, 1, tzinfo=timezone.utc)
PAGE_SIZE = 100          # 한 번에 받을 수 있는 최대 리뷰 수
SEC_PER_REQUEST = 1.5    # 쉬는 시간 포함 예상 (실제로 돌려보고 고칠 값)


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="리뷰 백필")
    parser.add_argument("mode", choices=["count"])
    args = parser.parse_args(argv)

    client = sa.SteamClient()
    end = datetime.now(timezone.utc)
    if args.mode == "count":
        rows = count_reviews(client, load_games(), WINDOW_START, end)
        return print_count_report(rows, WINDOW_START, end)
    return 1


if __name__ == "__main__":
    sys.exit(main())
