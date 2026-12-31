# ERD (테이블 관계도)

원본 데이터세트 `steam_raw`의 테이블 관계입니다. 정제본은 `steam_clean` 데이터세트에 뷰로 둡니다 (예: `ccu_hourly`). 키는 **정제 후 기준**입니다 (원본에는 중복 수집된 행이 있을 수 있습니다).

- 모든 수집 테이블은 `app_id`로 게임 목록(games)과 1:N으로 연결됩니다.
- 리뷰는 가명 값 `author_hash`로 작성자 테이블과 1:N으로 연결됩니다.
- 고유 ID가 없는 테이블(동접·가격·업적)은 여러 컬럼을 합친 **복합 키**를 사용합니다.
- 유저 패널은 리뷰 작성자 중 무작위로 뽑은 명단(`panel_members`)과 하루 1회 플레이 기록(`panel_snapshots`)으로 구성됩니다.
- `review_authors.steamid`는 개인 식별 정보이므로 분석·대시보드에 사용하지 않습니다. 분석에는 `author_hash`만 사용합니다.

![ERD](erd.png)

<details>
<summary>Mermaid 원본</summary>

```mermaid
erDiagram
    direction LR
    games ||--o{ ccu_snapshots : "app_id"
    games ||--o{ prices : "app_id"
    games ||--o{ achievement_rates : "app_id"
    games ||--o{ news : "app_id"
    games ||--o{ reviews : "app_id"
    review_authors ||--o{ reviews : "author_hash"
    review_authors ||--o{ panel_members : "author_hash"
    panel_members ||--o{ panel_snapshots : "author_hash + cohort_app_id"
    games ||--o{ panel_snapshots : "app_id"

    games {
        INT64 app_id PK
        STRING name
        STRING role "대상 / 비교군 (config/games.yaml)"
    }
    ccu_snapshots {
        INT64 app_id PK, FK
        TIMESTAMP collected_at PK "정제: 게임·시간마다 1행"
        INT64 player_count
    }
    prices {
        INT64 app_id PK, FK
        TIMESTAMP collected_at PK "정제: 게임·날짜마다 1행"
        INT64 final_price
        INT64 discount_percent
    }
    achievement_rates {
        INT64 app_id PK, FK
        STRING achievement_api_name PK
        TIMESTAMP collected_at PK
        FLOAT64 percent
    }
    news {
        STRING gid PK
        INT64 app_id FK
        TIMESTAMP published_at
        STRING title
        STRING feed_label
    }
    reviews {
        STRING recommendation_id PK "정제: 최신 updated_at 1행"
        INT64 app_id FK
        STRING author_hash FK
        TIMESTAMP created_at
        BOOL voted_up
        INT64 playtime_at_review_min
    }
    review_authors {
        STRING author_hash PK
        STRING steamid "개인 식별 정보: 외부 공개 금지"
    }
    panel_members {
        STRING author_hash PK, FK
        INT64 cohort_app_id PK "이 사람을 뽑은 기준 게임"
        INT64 sample_rank "고정 seed 무작위 순번"
        TIMESTAMP selected_at
    }
    panel_snapshots {
        STRING author_hash PK, FK
        INT64 cohort_app_id PK, FK
        INT64 app_id PK, FK
        TIMESTAMP collected_at PK "하루 1회"
        BOOL visible "프로필 공개 여부"
        BOOL owns
        INT64 playtime_forever_min
        INT64 playtime_2weeks_min "0이면 14일간 미플레이"
    }
```

</details>

## 테이블별 행 단위와 기본 키

| 테이블 | 행 단위 | 기본 키 | 고유 ID |
| --- | --- | --- | --- |
| games | 게임 1개 | app_id | ✅ |
| ccu_snapshots | 한 게임의 한 시각 동접 | app_id + collected_at | ❌ 복합 키 |
| prices | 한 게임의 하루 가격 | app_id + collected_at | ❌ 복합 키 |
| achievement_rates | 한 게임·한 업적의 하루 달성률 | app_id + achievement_api_name + collected_at | ❌ 복합 키 |
| news | 공지 글 1개 | gid | ✅ |
| reviews | 리뷰 1편 | recommendation_id | ✅ |
| review_authors | 작성자 1명 | author_hash | ✅ |
| panel_members | 패널 1명 × 기준 게임 | author_hash + cohort_app_id | ❌ 복합 키 |
| panel_snapshots | 패널 1명 × 게임 × 하루 | author_hash + cohort_app_id + app_id + collected_at | ❌ 복합 키 |

정제 뷰(리뷰·공지)는 생성 후 추가할 예정입니다.
