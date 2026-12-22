-- 수집이 잘 되고 있는지 확인하는 쿼리 모음
-- BigQuery 콘솔 → "SQL 쿼리"에 하나씩 붙여넣고 실행하세요.
-- 날짜 조건(WHERE collected_at >= ...)을 꼭 넣는 습관: 파티션 덕분에 필요한 날짜만 읽어서 무료 한도를 아껴요.

-- ① 게임별 최근 동접 (오늘 수집분)
SELECT game_name, collected_at, player_count
FROM `sincere-strata-315411.steam_raw.ccu_snapshots`
WHERE collected_at >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 1 DAY)
ORDER BY game_name, collected_at DESC;

-- ② 빠진 시간대 점검: 게임별로 최근 24시간 동안 몇 번 수집됐나 (정상이면 24 근처)
SELECT game_name, COUNT(*) AS snapshots, COUNTIF(player_count IS NULL) AS failed
FROM `sincere-strata-315411.steam_raw.ccu_snapshots`
WHERE collected_at >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 1 DAY)
GROUP BY game_name
ORDER BY snapshots;

-- ③ 테이블별 수집 현황 (날짜별 행 수)
SELECT 'prices' AS tbl, DATE(collected_at, 'Asia/Seoul') AS kst_date, COUNT(*) AS n_rows
FROM `sincere-strata-315411.steam_raw.prices`
WHERE collected_at >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 7 DAY) GROUP BY 1, 2
UNION ALL
SELECT 'achievement_rates', DATE(collected_at, 'Asia/Seoul'), COUNT(*)
FROM `sincere-strata-315411.steam_raw.achievement_rates`
WHERE collected_at >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 7 DAY) GROUP BY 1, 2
UNION ALL
SELECT 'news', DATE(collected_at, 'Asia/Seoul'), COUNT(*)
FROM `sincere-strata-315411.steam_raw.news`
WHERE collected_at >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 7 DAY) GROUP BY 1, 2
ORDER BY tbl, kst_date;
