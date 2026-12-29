# ERD (테이블 관계도)

원본 창고 `steam_raw`의 테이블 관계예요. 키는 **정제 후 기준**이에요 (원본에는 겹쳐 받은 중복이 있을 수 있어요).

- 모든 수집 테이블은 `app_id`로 게임 목록(games)과 이어져요. → 게임 1 : 기록 N
- 리뷰는 `author_hash`(가명 값)로 작성자 연결표와 이어져요. → 작성자 1 : 리뷰 N
- 고유 번호가 없는 테이블(동접·가격·업적)은 여러 칸을 합친 **복합 키**를 써요.
- `review_authors.steamid`는 개인 식별 정보라 분석·대시보드에 쓰지 않아요. 분석은 `author_hash`만 써요.

![ERD](erd.png)

<details>
<summary>Mermaid 원본 (수정할 때 쓰는 코드)</summary>

```mermaid
erDiagram
    direction LR
    games ||--o{ ccu_snapshots : "app_id"
    games ||--o{ prices : "app_id"
    games ||--o{ achievement_rates : "app_id"
    games ||--o{ news : "app_id"
    games ||--o{ reviews : "app_id"
    review_authors ||--o{ reviews : "author_hash"

    games {
        INT64 app_id PK
        STRING name
        STRING role "대상 / 비교군 (config/games.yaml)"
    }
    ccu_snapshots {
        INT64 app_id PK, FK
        TIMESTAMP collected_at PK "정제: 게임·시간마다 1줄"
        INT64 player_count
    }
    prices {
        INT64 app_id PK, FK
        TIMESTAMP collected_at PK "정제: 게임·날짜마다 1줄"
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
        STRING recommendation_id PK "정제: 최신 updated_at 1줄"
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
```

</details>

## 테이블별 한 줄의 뜻과 기본 키

| 테이블 | 한 줄은 | 기본 키 | 고유 번호 |
| --- | --- | --- | --- |
| games | 게임 1개 | app_id | ✅ |
| ccu_snapshots | 한 게임의 한 시각 동접 | app_id + collected_at | ❌ 복합 키 |
| prices | 한 게임의 하루 가격 | app_id + collected_at | ❌ 복합 키 |
| achievement_rates | 한 게임·한 업적의 하루 달성률 | app_id + achievement_api_name + collected_at | ❌ 복합 키 |
| news | 공지 글 1개 | gid | ✅ |
| reviews | 리뷰 1편 | recommendation_id | ✅ |
| review_authors | 작성자 1명 | author_hash | ✅ |

예정: 유저 패널 테이블(30일)과 정제 테이블은 만들면 여기에 추가해요.
