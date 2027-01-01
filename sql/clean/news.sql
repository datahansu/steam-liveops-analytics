-- 정제: 공지를 공식 공지만, gid마다 1행으로
-- - 원본에는 외부 언론 기사(PlayGround.ru, PC Gamer 등)가 섞여 있음 → feed_name으로 공식 공지만 남김
--   (2027-01-01 탐색: 원본 3,490행 중 공식 1,984행, 나머지 11개 외부 출처)
-- - 매일 수집이 최근 공지를 다시 받아 같은 글이 여러 번 들어옴 → gid마다 최근 수집 1행
-- - is_patch: 패치 "후보" 표시. 태그 patchnotes 또는 제목 키워드(patch·hotfix·update·season)
--   태그를 붙이지 않는 게임사가 있어 제목도 봄. "Dev Update"처럼 잘못 잡히는 글이 있어 큰 업데이트는 눈으로 재확인
-- 확인(2027-01-01): 공식 공지 836건, 패치 후보 467건 (게임별 8~112건)

CREATE OR REPLACE VIEW `sincere-strata-315411.steam_clean.news` AS
WITH ranked AS (
  SELECT
    *,
    ROW_NUMBER() OVER (
      PARTITION BY gid
      ORDER BY collected_at DESC
    ) AS rn
  FROM `sincere-strata-315411.steam_raw.news`
  WHERE feed_name = 'steam_community_announcements'
)
SELECT
  * EXCEPT (rn),
  DATE(published_at, 'Asia/Seoul') AS published_date_kst,
  ('patchnotes' IN UNNEST(tags)
    OR REGEXP_CONTAINS(LOWER(title), r'patch|hotfix|update|season')) AS is_patch
FROM ranked
WHERE rn = 1
