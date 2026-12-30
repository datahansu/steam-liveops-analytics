"""
임시 보관함(Actions 아티팩트 pending-*)을 BigQuery에 한꺼번에 적재

    python -m collector.load_pending

- BigQuery 저장이 실패했을 때 남긴 파일(<테이블>__<시각>.jsonl)을 모아서 테이블별로 적재
- 적재에 성공한 아티팩트만 삭제 (두 번 적재 방지). 실패한 건 남겨서 다음에 다시 시도
- 필요 권한: GITHUB_TOKEN (actions: write), GCP 로봇 계정
"""

from __future__ import annotations

import io
import json
import os
import sys
import zipfile
from collections import defaultdict

import requests

API = "https://api.github.com"


def list_pending(session: requests.Session, repo: str) -> list[dict]:
    arts, page = [], 1
    while True:
        r = session.get(f"{API}/repos/{repo}/actions/artifacts", params={"per_page": 100, "page": page})
        r.raise_for_status()
        batch = r.json()["artifacts"]
        arts += [a for a in batch if a["name"].startswith("pending-") and not a["expired"]]
        if len(batch) < 100:
            return arts
        page += 1


def read_artifact(session: requests.Session, art: dict) -> dict[str, list[dict]]:
    """아티팩트 zip → {테이블: 행 목록}"""
    r = session.get(art["archive_download_url"])
    r.raise_for_status()
    rows: dict[str, list[dict]] = defaultdict(list)
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        for name in z.namelist():
            if not name.endswith(".jsonl"):
                continue
            table = os.path.basename(name).split("__")[0]
            for line in z.read(name).decode("utf-8").splitlines():
                if line.strip():
                    rows[table].append(json.loads(line))
    return rows


def main() -> int:
    from collector.bigquery_loader import BigQueryLoader

    repo = os.environ["GITHUB_REPOSITORY"]
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}", "Accept": "application/vnd.github+json"})
    loader = BigQueryLoader(os.environ["GCP_PROJECT"])

    arts = list_pending(s, repo)
    print(f"임시 보관함 {len(arts)}개\n")
    totals: dict[str, int] = defaultdict(int)
    failed = 0
    for a in sorted(arts, key=lambda x: x["created_at"]):
        try:
            data = read_artifact(s, a)
            for table, rows in data.items():
                totals[table] += loader.load(table, rows)
            s.delete(f"{API}/repos/{repo}/actions/artifacts/{a['id']}").raise_for_status()
            print(f"[적재] {a['name']}: " + ", ".join(f"{t} {len(r)}행" for t, r in data.items()) if data else f"[빈 파일] {a['name']}")
        except Exception as e:  # noqa: BLE001  하나가 실패해도 나머지는 계속, 실패한 건 남겨 둠
            failed += 1
            print(f"[실패] {a['name']}: {str(e)[:150]}")

    print("\n합계: " + ", ".join(f"{t} {n:,}행" for t, n in sorted(totals.items())))
    print(f"실패 {failed}개 (남겨 둠)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
