-- 정제: 동접을 게임·시간대마다 1행으로 (가장 먼저 찍힌 행)
-- - 동접은 30분마다 수집 (GitHub 예약 실행 지연·누락 대비) → 한 시간에 2행이 생길 수 있음
-- - 뷰라서 원본에 새 데이터가 들어오면 자동 반영
-- - 같은 SELECT 안에서는 별칭(hour)을 OVER 절에 쓸 수 없어 원래 식을 그대로 씀
-- 확인(2026-12-30): 원본 1,930행 → 정제 1,840행 (중복 90행 = 10개 게임 x 9시간)

CREATE OR REPLACE VIEW `sincere-strata-315411.steam_clean.ccu_hourly` AS
WITH ranked AS (
  SELECT
    app_id,
    game_name,
    TIMESTAMP_TRUNC(collected_at, HOUR) AS hour,
    collected_at,
    player_count,
    ROW_NUMBER() OVER (
      PARTITION BY game_name, TIMESTAMP_TRUNC(collected_at, HOUR)
      ORDER BY collected_at ASC
    ) AS rn
  FROM `sincere-strata-315411.steam_raw.ccu_snapshots`
)
SELECT app_id, game_name, hour, player_count
FROM ranked
WHERE rn = 1
