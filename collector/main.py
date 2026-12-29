"""
수집 파이프라인의 "지휘자"

    python -m collector.main hourly            # 동접 수집 (1시간마다)
    python -m collector.main daily             # 가격·업적 달성률·뉴스 수집 (하루 1번)
    python -m collector.main daily --dry-run   # BigQuery에 넣지 않고 결과만 출력 (시험용)

순서: 게임 목록 읽기 → 스팀에서 받기 → 정리 → BigQuery에 넣기
한 게임에서 오류가 나도 나머지 게임은 계속 수집해요. 마지막에 성공/실패를 요약해서 출력해요.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

from collector import steam_api as sa

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "games.yaml"


def load_games(path: Path = CONFIG_PATH) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)["games"]


def collect_hourly(client: sa.SteamClient, games: list[dict], now: str, errors: list) -> dict[str, list]:
    rows = []
    for g in games:
        try:
            rows += sa.parse_current_players(client.fetch_current_players(g["app_id"]), g, now)
        except Exception as e:  # noqa: BLE001
            errors.append(f"ccu {g['name']}: {e}")
    return {"ccu_snapshots": rows}


def collect_daily(client: sa.SteamClient, games: list[dict], now: str, errors: list) -> dict[str, list]:
    out: dict[str, list] = {"prices": [], "achievement_rates": [], "news": []}

    try:
        out["prices"] = sa.parse_prices(client.fetch_prices([g["app_id"] for g in games]), games, now)
    except Exception as e:  # noqa: BLE001
        errors.append(f"prices: {e}")

    for g in games:
        try:
            pct = client.fetch_achievement_percentages(g["app_id"])
            try:
                schema = client.fetch_achievement_schema(g["app_id"])
            except Exception as e:  # noqa: BLE001  업적 이름을 못 받아도 달성률은 저장해요
                schema = {}
                errors.append(f"achievement schema {g['name']} (달성률은 저장됨): {e}")
            out["achievement_rates"] += sa.parse_achievements(pct, schema, g, now)
        except Exception as e:  # noqa: BLE001
            errors.append(f"achievements {g['name']}: {e}")

        try:
            out["news"] += sa.parse_news(client.fetch_news(g["app_id"]), g, now)
        except Exception as e:  # noqa: BLE001
            errors.append(f"news {g['name']}: {e}")
    return out


PENDING_DIR = Path(__file__).resolve().parent.parent / "pending"


def save_pending(table: str, rows: list[dict], now: str) -> None:
    """BigQuery 저장이 실패하면 임시 보관함(pending/)에 파일로 남겨요.

    GitHub Actions가 이 폴더를 '아티팩트'로 90일 보관해요 → 나중에 한꺼번에 BigQuery에 넣을 수 있어요.
    동접·가격·업적처럼 과거를 다시 받을 수 없는 데이터를 잃지 않기 위한 안전장치예요.
    """
    if not rows:
        return
    PENDING_DIR.mkdir(exist_ok=True)
    stamp = now[:19].replace(":", "").replace("-", "")
    path = PENDING_DIR / f"{table}__{stamp}.jsonl"
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"[임시 보관] {table}: {len(rows)}행 → {path.name}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="스팀 데이터 수집")
    parser.add_argument("job", choices=["hourly", "daily"])
    parser.add_argument("--dry-run", action="store_true", help="BigQuery에 넣지 않고 출력만")
    args = parser.parse_args(argv)

    games = load_games()
    client = sa.SteamClient(api_key=os.environ.get("STEAM_API_KEY"))
    now = datetime.now(timezone.utc).isoformat()
    errors: list[str] = []

    collect = collect_hourly if args.job == "hourly" else collect_daily
    tables = collect(client, games, now, errors)

    if args.dry_run:
        for name, rows in tables.items():
            print(f"[dry-run] {name}: {len(rows)}행")
            for r in rows[:3]:
                print("   ", json.dumps(r, ensure_ascii=False)[:300])
    else:
        from collector.bigquery_loader import BigQueryLoader

        project = os.environ["GCP_PROJECT"]
        loader = BigQueryLoader(project)
        for name, rows in tables.items():
            try:
                n = loader.load(name, rows)
                print(f"[적재 완료] {name}: {n}행")
            except Exception as e:  # noqa: BLE001
                errors.append(f"BigQuery 적재 {name}: {e}")
                save_pending(name, rows, now)

    total = sum(len(r) for r in tables.values())
    print(f"\n수집 시각(UTC) {now} | 총 {total}행 | 오류 {len(errors)}건")
    for err in errors:
        print("  [오류]", err)

    # 하나도 못 받았거나 적재가 실패하면 GitHub Actions에 '실패'로 표시되게 해요 (메일 알림이 와요).
    load_failed = any(e.startswith("BigQuery") for e in errors)
    return 1 if total == 0 or load_failed else 0


if __name__ == "__main__":
    sys.exit(main())
