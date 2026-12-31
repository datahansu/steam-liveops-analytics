"""
받은 데이터를 BigQuery에 넣는 코드 (창고에 넣기)

- 인증: GitHub Actions가 GitHub Secrets의 GCP_SA_KEY로 로봇 계정(github-collector) 로그인.
        이 코드는 그 로그인 정보를 자동으로 사용. 키를 코드에 직접 적지 않음.
- 적재 방식: "배치 적재(load job)". 무료이고, 데이터를 덮어쓰지 않고 뒤에 '추가(APPEND)'만 함.
- 테이블이 없으면 아래 TABLE_SCHEMAS 설계대로 자동 생성.
- 모든 테이블은 수집 날짜(collected_at)로 '파티션'을 나눔 (리뷰는 작성 시각 created_at 기준).
  → 쿼리할 때 날짜 조건을 걸면 그 날짜 데이터만 읽어서 무료 한도를 아낄 수 있음.
"""

from __future__ import annotations

import os

from google.cloud import bigquery

DATASET = os.environ.get("BQ_DATASET", "steam_raw")
LOCATION = "asia-northeast3"  # 서울. 데이터세트 위치와 같아야 함.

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
    # 백필(버튼 실행): 리뷰. 같은 리뷰가 다시 들어올 수 있음 → 정제 단계에서 recommendation_id로 중복 제거
    "reviews": _COMMON
    + [
        F("recommendation_id", "STRING", description="리뷰 고유 번호"),
        F("author_hash", "STRING", description="작성자 가명 값 (steamid + 비밀값 해시)"),
        F("author_num_reviews", "INT64", description="작성자가 쓴 리뷰 수"),
        F("playtime_forever_min", "INT64", description="수집 시점 총 플레이 시간(분)"),
        F("playtime_last_two_weeks_min", "INT64", description="수집 시점 최근 2주 플레이(분)"),
        F("playtime_at_review_min", "INT64", description="리뷰 쓸 때 플레이 시간(분) → H4 허들"),
        F("deck_playtime_at_review_min", "INT64"),
        F("last_played_at", "TIMESTAMP"),
        F("language", "STRING"),
        F("review_text", "STRING"),
        F("created_at", "TIMESTAMP", description="리뷰 작성 시각 (파티션 기준)"),
        F("updated_at", "TIMESTAMP"),
        F("voted_up", "BOOL", description="추천(true) / 비추천(false)"),
        F("votes_up", "INT64"),
        F("votes_funny", "INT64", description="웃겨요 수 → 밈 리뷰 필터"),
        F("weighted_vote_score", "FLOAT64"),
        F("comment_count", "INT64"),
        F("steam_purchase", "BOOL"),
        F("received_for_free", "BOOL"),
        F("refunded", "BOOL"),
        F("written_during_early_access", "BOOL"),
        F("primarily_steam_deck", "BOOL"),
        F("dev_response_text", "STRING", description="개발자 답변 (없으면 NULL)"),
        F("dev_responded_at", "TIMESTAMP"),
        F("hw_os", "STRING"),
        F("hw_cpu", "STRING"),
        F("hw_gpu", "STRING"),
        F("hw_ram_mb", "INT64"),
        F("hw_vram_mb", "INT64"),
    ],
    # 백필: 가명 값 ↔ 실제 steamid 연결표. 분석·대시보드에는 쓰지 않고, 유저 패널 구성에만 사용.
    "review_authors": _COMMON
    + [
        F("author_hash", "STRING"),
        F("steamid", "STRING", description="개인 식별 정보: 외부 공개 금지"),
    ],
    # 패널 명단: 게임별로 뽑은 리뷰어 (steamid 없이 가명 값만)
    "panel_members": [
        F("selected_at", "TIMESTAMP", mode="REQUIRED", description="명단을 만든 시각"),
        F("author_hash", "STRING", mode="REQUIRED"),
        F("cohort_app_id", "INT64", mode="REQUIRED", description="이 사람을 뽑은 기준 게임"),
        F("sample_rank", "INT64", description="무작위 순번 (작을수록 먼저 뽑힘)"),
        F("asof", "TIMESTAMP", description="뽑기 기준일 (이 날 전 90일 리뷰어)"),
    ],
    # 패널 하루 기록: 1명 x 게임 1행
    "panel_snapshots": [
        F("collected_at", "TIMESTAMP", mode="REQUIRED"),
        F("author_hash", "STRING", mode="REQUIRED"),
        F("cohort_app_id", "INT64", mode="REQUIRED"),
        F("app_id", "INT64", mode="REQUIRED"),
        F("visible", "BOOL", description="프로필 공개 여부 (False면 플레이 기록 없음)"),
        F("owns", "BOOL", description="그 게임 보유 여부"),
        F("playtime_forever_min", "INT64", description="누적 플레이(분)"),
        F("playtime_2weeks_min", "INT64", description="최근 2주 플레이(분)"),
        F("last_played_at", "TIMESTAMP", description="마지막 플레이 시각"),
    ],
}

# 파티션 기준 세로줄. 리뷰는 '언제 썼나'로 조회하니까 작성 시각으로 나눔. 나머지는 수집 시각.
PARTITION_FIELD = {"reviews": "created_at", "panel_members": "selected_at"}
CLUSTER_FIELD = {"panel_members": "cohort_app_id"}   # app_id 칸이 없는 테이블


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
                type_=bigquery.TimePartitioningType.DAY, field=PARTITION_FIELD.get(table, "collected_at")
            ),
            clustering_fields=[CLUSTER_FIELD.get(table, "app_id")],
        )
        job = self.client.load_table_from_json(rows, table_id, job_config=job_config)
        job.result()  # 적재가 끝날 때까지 기다리고, 실패하면 여기서 예외 발생.
        return len(rows)

    def latest_review_times(self) -> dict[int, str]:
        """게임별 '가장 최근에 저장된 리뷰 작성 시각' (증분 수집의 책갈피).

        app_id·created_at 두 세로줄만 읽어서 수십 MB 정도만 사용.
        """
        sql = f"""
            SELECT app_id, MAX(created_at) AS last_created
            FROM `{self.project}.{DATASET}.reviews`
            GROUP BY app_id
        """
        return {int(r.app_id): r.last_created for r in self.client.query(sql).result()}

    def panel_candidates(self, asof: str, seed: str, max_n: int) -> list[dict]:
        """게임별 최근 90일 리뷰어를 무작위 순서(고정 seed)로 max_n명까지.

        - 같은 asof·seed면 매번 같은 명단 → 명단 테이블이 없어도 재현 가능
        - steamid는 API 호출에만 쓰고 저장하지 않음
        """
        from google.cloud.bigquery import QueryJobConfig, ScalarQueryParameter

        sql = f"""
            WITH recent AS (
              SELECT app_id, author_hash
              FROM `{self.project}.{DATASET}.reviews`
              WHERE created_at >= TIMESTAMP_SUB(@asof, INTERVAL 90 DAY) AND created_at < @asof
              GROUP BY app_id, author_hash
            ),
            authors AS (
              SELECT author_hash, ANY_VALUE(steamid) AS steamid
              FROM `{self.project}.{DATASET}.review_authors`
              GROUP BY author_hash
            )
            SELECT r.app_id, r.author_hash, a.steamid,
                   ROW_NUMBER() OVER (
                     PARTITION BY r.app_id ORDER BY FARM_FINGERPRINT(CONCAT(r.author_hash, @seed))
                   ) AS sample_rank
            FROM recent r JOIN authors a USING (author_hash)
            QUALIFY sample_rank <= @max_n
        """
        cfg = QueryJobConfig(
            query_parameters=[
                ScalarQueryParameter("asof", "TIMESTAMP", asof),
                ScalarQueryParameter("seed", "STRING", seed),
                ScalarQueryParameter("max_n", "INT64", max_n),
            ]
        )
        return [dict(r) for r in self.client.query(sql, job_config=cfg).result()]

