"""
받은 데이터를 BigQuery에 넣는 코드 (창고에 넣기)

- 인증: GitHub Actions가 GitHub Secrets의 GCP_SA_KEY로 로봇 계정(github-collector) 로그인을 해 둬요.
        이 코드는 그 로그인 정보를 자동으로 가져다 써요. 키를 코드에 직접 적지 않아요.
- 적재 방식: "배치 적재(load job)". 무료이고, 데이터를 덮어쓰지 않고 뒤에 '추가(APPEND)'만 해요.
- 테이블이 없으면 아래 TABLE_SCHEMAS 설계대로 자동으로 만들어요.
- 모든 테이블은 수집 날짜(collected_at)로 '파티션'을 나눠요.
  → 쿼리할 때 날짜 조건을 걸면 그 날짜 데이터만 읽어서 무료 한도를 아낄 수 있어요.
"""

from __future__ import annotations

import os

from google.cloud import bigquery

DATASET = os.environ.get("BQ_DATASET", "steam_raw")
LOCATION = "asia-northeast3"  # 서울. 데이터세트 위치와 같아야 해요.

F = bigquery.SchemaField
_COMMON = [
    F("collected_at", "TIMESTAMP", mode="REQUIRED", description="수집 시각 (UTC)"),
    F("app_id", "INT64", mode="REQUIRED", description="스팀 앱 ID"),
    F("game_name", "STRING", description="게임 이름 (config/games.yaml 기준)"),
]

TABLE_SCHEMAS: dict[str, list[bigquery.SchemaField]] = {
    # 1시간마다: 동시 접속자 수
    "ccu_snapshots": _COMMON
    + [F("player_count", "INT64", description="현재 접속자 수 (조회 실패 시 NULL)")],
    # 하루 1번: 한국 상점 가격과 할인율
    "prices": _COMMON
    + [
        F("is_free", "BOOL"),
        F("currency", "STRING"),
        F("initial_price", "INT64", description="정가 x100 (예: 39,500원 → 3950000)"),
        F("final_price", "INT64", description="판매가 x100"),
        F("discount_percent", "INT64"),
    ],
    # 하루 1번: 업적별 전체 유저 달성률 (허들 분석용)
    "achievement_rates": _COMMON
    + [
        F("achievement_api_name", "STRING"),
        F("display_name", "STRING"),
        F("description", "STRING"),
        F("hidden", "BOOL"),
        F("percent", "FLOAT64", description="전체 유저 중 달성 비율(%)"),
    ],
    # 하루 1번: 공지·패치노트 (같은 글이 매일 다시 들어올 수 있음 → 정제 단계에서 gid로 중복 제거)
    "news": _COMMON
    + [
        F("gid", "STRING", description="뉴스 글 고유 ID"),
        F("title", "STRING"),
        F("url", "STRING"),
        F("author", "STRING"),
        F("feed_label", "STRING"),
        F("feed_name", "STRING"),
        F("published_at", "TIMESTAMP"),
        F("tags", "STRING", mode="REPEATED", description="예: patchnotes"),
        F("contents", "STRING"),
    ],
}


class BigQueryLoader:
    def __init__(self, project: str):
        self.project = project
        self.client = bigquery.Client(project=project, location=LOCATION)

    def load(self, table: str, rows: list[dict]) -> int:
        if not rows:
            return 0
        table_id = f"{self.project}.{DATASET}.{table}"
        job_config = bigquery.LoadJobConfig(
            schema=TABLE_SCHEMAS[table],
            write_disposition=bigquery.WriteDisposition.WRITE_APPEND,
            create_disposition=bigquery.CreateDisposition.CREATE_IF_NEEDED,
            time_partitioning=bigquery.TimePartitioning(
                type_=bigquery.TimePartitioningType.DAY, field="collected_at"
            ),
            clustering_fields=["app_id"],
        )
        job = self.client.load_table_from_json(rows, table_id, job_config=job_config)
        job.result()  # 적재가 끝날 때까지 기다리고, 실패하면 여기서 오류가 나요.
        return len(rows)
