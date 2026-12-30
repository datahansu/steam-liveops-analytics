-- 정제 데이터세트 (원본 steam_raw는 고치지 않고, 정리본은 steam_clean에 뷰로 둠)
CREATE SCHEMA IF NOT EXISTS `sincere-strata-315411.steam_clean`
OPTIONS (location = 'asia-northeast3');
