"""
리뷰 증분 수집 (매일 밤, 새로 올라온 리뷰만 이어 받기)

    python -m collector.incremental_reviews

- 책갈피: 창고(steam_raw.reviews)에서 게임별 '마지막으로 저장된 리뷰 시각'을 물어봐요.
- 그 시각보다 OVERLAP 만큼 앞에서부터 지금까지 받아요.
  스팀이 리뷰를 목록에 늦게 반영하는 경우가 있어서, 빠지지 않게 일부러 조금 겹쳐 받아요.
- 겹친 리뷰·수정된 리뷰는 정제 단계에서 recommendation_id별 최신(updated_at) 1개만 남겨요.
- 책갈피를 못 읽으면(권한·오류) 최근 FALLBACK 기간을 받아요.
- 하루가 실패해도 다음 날 책갈피부터 다시 받으니까 빈칸이 생기지 않아요.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone

from collector import steam_api as sa
from collector.backfill_reviews import WINDOW_START, run_backfill
from collector.main import load_games

OVERLAP = timedelta(hours=6)
FALLBACK = timedelta(days=3)


def start_time(last_created, now: datetime) -> datetime:
    """책갈피 → 이번에 받을 시작 시각."""
    if last_created is None:
        return max(now - FALLBACK, WINDOW_START)
    if isinstance(last_created, str):
        last_created = datetime.fromisoformat(last_created)
    return max(last_created - OVERLAP, WINDOW_START)


def main() -> int:
    from collector.bigquery_loader import BigQueryLoader

    salt = os.environ.get("STEAMID_HASH_SALT")
    if not salt:
        print("STEAMID_HASH_SALT(가명 처리용 비밀값)가 없어요.")
        return 1

    loader = BigQueryLoader(os.environ["GCP_PROJECT"])
    client = sa.SteamClient(max_retries=6)
    now = datetime.now(timezone.utc)

    try:
        marks = loader.latest_review_times()
    except Exception as e:  # noqa: BLE001
        print(f"[주의] 책갈피를 못 읽어서 최근 {FALLBACK.days}일을 받아요: {e}")
        marks = {}

    failed = []
    print(f"리뷰 증분 수집 · 끝 시각 {now:%Y-%m-%d %H:%M} UTC\n")
    for g in load_games():
        start = start_time(marks.get(g["app_id"]), now)
        try:
            r = run_backfill(client, loader, g, start, now, salt)
            print(f"{g['name']:<24} {start:%m-%d %H:%M}부터 · 저장 {r['saved']:,}개", flush=True)
        except Exception as e:  # noqa: BLE001  한 게임이 실패해도 나머지는 계속
            failed.append(g["name"])
            print(f"{g['name']:<24} 오류: {e}", flush=True)

    print(f"\n완료 · 실패 {len(failed)}개 {failed if failed else ''}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
