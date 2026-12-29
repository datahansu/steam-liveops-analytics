# 스팀 라이브옵스 분석

> **질문: 업데이트는 유저를 붙잡는가? 유저는 어디서 막히고 떠나는가?**
>
> 스팀 게임의 동시 접속자·가격·업적 달성률·패치노트·리뷰를 자동으로 수집하여,
> 업데이트 효과를 비교군과 대조해 검증하고 이탈 지점을 찾는 프로젝트입니다.

*(분석 결과와 대시보드는 진행에 따라 추가됩니다.)*

## 분석 대상

| 역할 | 게임 | 검증할 가설 |
|---|---|---|
| 대상 | ARC Raiders | H2. 대형 업데이트 효과는 무료 주말·세일 효과를 빼도 남는가 |
| 대상 | THE FINALS | H3. 시즌 업데이트는 복귀율과 지속률 중 무엇을 움직이는가 |
| 대상 | Crimson Desert | H1. 평가 상승은 패치 효과인가, 리뷰 작성 시점 효과인가 / H4. 진입·중반 허들 |
| 비교군 | 같은 장르 6개 + 다른 장르 1개 | 이중차분법(DiD) 대조군, 유저 이동 효과 점검 |

게임 목록은 [`config/games.yaml`](config/games.yaml)에서 관리합니다.

## 데이터 파이프라인

```
[GitHub Actions 예약 실행]
   30분마다 → 동시 접속자 수 (예약 실행 지연·누락 대비, 정제 시 시간당 1행)
   매일     → 가격·할인 / 업적별 달성률 / 공지·패치노트 / 리뷰(증분)
   수동     → 과거 리뷰·공지 백필 (2026-03-01~)
        ↓  collector/ (Python)
[BigQuery: steam_raw]  원본 그대로 추가 적재 (날짜 파티션, 적재 실패 시 Actions 아티팩트에 임시 보관)
        ↓  sql/ (정제 → 분석용 테이블)
[분석 · 대시보드]
```

| 테이블 | 주기 | 내용 |
|---|---|---|
| `ccu_snapshots` | 30분 | 게임별 동시 접속자 수 |
| `prices` | 1일 | 한국 상점 정가·판매가·할인율 |
| `achievement_rates` | 1일 | 업적별 전체 유저 달성률 (허들 퍼널용) |
| `news` | 1일 + 백필 | 공지·패치노트 (`tags`·제목으로 업데이트 날짜 식별) |
| `reviews` | 1일(증분) + 백필 | 리뷰 본문·추천 여부·플레이 시간·개발자 답변 (작성자는 가명 값) |
| `review_authors` | 리뷰와 함께 | 가명 값 ↔ steamid 연결표 (개인 식별 정보, 외부 비공개) |

테이블 관계는 [ERD](docs/ERD.md)에 정리했습니다.

## 폴더 구조

```
config/games.yaml          수집할 게임 목록
collector/steam_api.py     스팀 API 호출 + 응답 정리
collector/bigquery_loader.py  BigQuery 적재 (테이블 설계 포함)
collector/main.py          파이프라인 실행 (hourly / daily)
collector/backfill_reviews.py  과거 리뷰 백필
collector/backfill_news.py     과거 공지 백필
collector/incremental_reviews.py  리뷰 증분 수집 (마지막 저장 시각부터)
.github/workflows/         자동 실행 예약 (hourly, daily) + 백필 (backfill, backfill-news)
docs/ERD.md                테이블 관계도
sql/check_collection.sql   수집 상태 점검 쿼리
tests/                     정리 단계 테스트
```

## 로컬에서 시험 실행

```bash
pip install -r requirements.txt
python -m collector.main hourly --dry-run   # BigQuery에 넣지 않고 결과만 출력
python -m pytest tests
```

인증 키(구글 클라우드 서비스 계정, 스팀 API 키)는 저장소에 두지 않고 GitHub Secrets로만 관리합니다.

| Secret 이름 | 용도 |
| --- | --- |
| `GCP_SA_KEY` | BigQuery에 적재하는 로봇 계정(서비스 계정) 키 |
| `STEAM_API_KEY` | 스팀 Web API 키 (업적 이름 조회용) |
| `STEAMID_HASH_SALT` | 리뷰 작성자 steamid를 가명 값(`author_hash`)으로 바꿀 때 섞는 비밀 문자열. 바꾸면 같은 사람의 가명 값이 달라지므로 **변경 금지** |
