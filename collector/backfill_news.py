"""
공지·패치노트 백필 (과거 공지를 한 번에 채워 넣기)

    python -m collector.backfill_news

- 기간: 2026-03-01 00:00 UTC ~ 실행 시각 (리뷰 백필과 같은 기간)
- 게임마다 최신 글부터 100개씩 받고, 가장 옛날 글 시각을 enddate로 넣어 더 과거로 거슬러 올라가요.
  3월 1일보다 옛날 글이 나오면 멈춰요.
- 저장: steam_raw.news (매일 수집과 같은 테이블). 같은 글이 겹쳐 들어갈 수 있어요 → 정제 단계에서 gid로 중복 제거.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timezone

from collector import steam_api as sa
from collector.main import load_games

WINDOW_START = datetime(2026, 3, 1, tzinfo=timezone.utc)
PAGE_SIZE = 100
MAX_PAGES = 30   # 안전장치: 한 게임에 3,000개 넘게 받지 않기


def backfill_game(client, game: dict, start: datetime, collected_at: str) -> list[dict]:
    """한 게임의 start 이후 공지를 전부 모아서 돌려줘요."""
    s = int(start.timestamp())
    rows: dict[str, dict] = {}
    enddate = None
    for _ in range(MAX_PAGES):
        raw = client.fetch_news(game["app_id"], count=PAGE_SIZE, enddate=enddate)
        items = raw.get("appnews", {}).get("newsitems", [])
        if not items:
            break
        for r in sa.parse_news(raw, game, collected_at):
            if r["published_at"] >= start.isoformat():
                rows.setdefault(r["gid"], r)
        oldest = min(int(i.get("date", 0)) for i in items)
        if oldest < s or len(items) < PAGE_SIZE or oldest == enddate:
            break
        enddate = oldest   # 같은 시각 글이 잘리지 않게 그 시각부터 다시 받고, gid로 중복 제거
    return list(rows.values())


def main() -> int:
    from collector.bigquery_loader import BigQueryLoader

    games = load_games()
    client = sa.SteamClient()
    loader = BigQueryLoader(os.environ["GCP_PROJECT"])
    collected_at = datetime.now(timezone.utc).isoformat()

    total, failed = 0, []
    print(f"공지 백필: {WINDOW_START:%Y-%m-%d} ~ {collected_at[:16]} UTC\n")
    print(f"{'게임':<24}{'공지':>6}{'패치노트':>8}  가장 옛날")
    for g in games:
        try:
            rows = backfill_game(client, g, WINDOW_START, collected_at)
            if rows:
                loader.load("news", rows)
            patch = sum("patchnotes" in r["tags"] for r in rows)
            first = min((r["published_at"][:10] for r in rows), default="-")
            print(f"{g['name']:<24}{len(rows):>6}{patch:>8}  {first}", flush=True)
            total += len(rows)
        except Exception as e:  # 한 게임이 실패해도 나머지는 계속
            failed.append(g["name"])
            print(f"{g['name']:<24}  오류: {e}", flush=True)

    print(f"\n완료: 공지 {total:,}개 저장 · 실패 {len(failed)}개 {failed if failed else ''}")
    return 1 if failed or total == 0 else 0


if __name__ == "__main__":
    sys.exit(main())
