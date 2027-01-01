-- 정제: 리뷰를 recommendation_id마다 최신 1행으로
-- - 증분 수집은 마지막 저장 시각 6시간 전부터 겹쳐 받음 → 같은 리뷰가 두 번 들어올 수 있음
-- - 유저가 리뷰를 수정하면 같은 번호로 새 버전이 들어옴 → 수정 시각(updated_at)이 가장 늦은 행을 남김
-- - 수정 시각이 같으면 나중에 수집한 행을 남김
-- - created_date_kst: 한국 날짜 기준 작성일 (분석 편의용)
-- 확인(2027-01-01): 원본 748,372행 → 정제 747,786행 (중복·옛 버전 586행 제거)

CREATE OR REPLACE VIEW `sincere-strata-315411.steam_clean.reviews` AS
WITH ranked AS (
  SELECT
    *,
    ROW_NUMBER() OVER (
      PARTITION BY recommendation_id
      ORDER BY updated_at DESC, collected_at DESC
    ) AS rn
  FROM `sincere-strata-315411.steam_raw.reviews`
)
SELECT
  * EXCEPT (rn),
  DATE(created_at, 'Asia/Seoul') AS created_date_kst
FROM ranked
WHERE rn = 1
