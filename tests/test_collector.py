"""네트워크 없이 '정리하기' 단계와 파이프라인 흐름을 검사하는 테스트 (pytest로 실행)"""

from unittest.mock import MagicMock

from collector import main as m
from collector import steam_api as sa

NOW = "2026-12-22T10:00:00+00:00"
GAME = {"app_id": 1808500, "name": "ARC Raiders"}
FREE = {"app_id": 2073850, "name": "THE FINALS"}


def test_current_players_ok_and_fail():
    ok = sa.parse_current_players({"response": {"player_count": 51234, "result": 1}}, GAME, NOW)
    assert ok == [{"collected_at": NOW, "app_id": 1808500, "game_name": "ARC Raiders", "player_count": 51234}]
    fail = sa.parse_current_players({"response": {"result": 42}}, GAME, NOW)
    assert fail[0]["player_count"] is None


def test_prices_paid_free_and_failed():
    raw = {
        "1808500": {"success": True, "data": {"price_overview": {
            "currency": "KRW", "initial": 3950000, "final": 1975000, "discount_percent": 50}}},
        "2073850": {"success": True, "data": []},          # 무료 게임
        "999": {"success": False},
    }
    rows = sa.parse_prices(raw, [GAME, FREE, {"app_id": 999, "name": "X"}], NOW)
    assert len(rows) == 2
    assert rows[0]["discount_percent"] == 50 and rows[0]["is_free"] is False
    assert rows[1]["is_free"] is True and rows[1]["final_price"] == 0


def test_achievements_with_and_without_schema():
    pct = {"achievementpercentages": {"achievements": [
        {"name": "ACH_A", "percent": "83.3"}, {"name": "ACH_B", "percent": 12.5}]}}
    schema = {"game": {"availableGameStats": {"achievements": [
        {"name": "ACH_A", "displayName": "첫 작전 완료", "description": "오프닝", "hidden": 0}]}}}
    rows = sa.parse_achievements(pct, schema, GAME, NOW)
    assert rows[0]["percent"] == 83.3 and rows[0]["display_name"] == "첫 작전 완료"
    assert rows[1]["display_name"] is None
    assert sa.parse_achievements(pct, {}, GAME, NOW)[0]["hidden"] is None


def test_news():
    raw = {"appnews": {"newsitems": [{
        "gid": 123, "title": "Frozen Trail 2.0", "url": "u", "author": "Embark",
        "feedlabel": "Community Announcements", "feedname": "steam_community_announcements",
        "date": 1791504000, "tags": ["patchnotes"], "contents": "..."}]}}
    row = sa.parse_news(raw, GAME, NOW)[0]
    assert row["gid"] == "123" and row["tags"] == ["patchnotes"]
    assert row["published_at"].startswith("2026-10-")


def test_one_game_failure_does_not_stop_others():
    client = MagicMock()
    client.fetch_current_players.side_effect = [RuntimeError("timeout"),
                                                 {"response": {"player_count": 7, "result": 1}}]
    errors = []
    out = m.collect_hourly(client, [GAME, FREE], NOW, errors)
    assert len(out["ccu_snapshots"]) == 1 and len(errors) == 1


def test_config_loads_and_ids_unique():
    games = m.load_games()
    ids = [g["app_id"] for g in games]
    assert len(ids) == len(set(ids))
    assert {g["role"] for g in games} == {"target", "control"}


def _review(rid, steamid="76561198000000001", voted_up=False):
    return {
        "recommendationid": rid, "language": "koreana", "review": "프레임 드랍 심함",
        "timestamp_created": 1774000000, "timestamp_updated": 1774000000, "voted_up": voted_up,
        "votes_up": 3, "votes_funny": 0, "weighted_vote_score": 0.52, "comment_count": 0,
        "steam_purchase": True, "received_for_free": False, "refunded": False,
        "written_during_early_access": False, "primarily_steam_deck": False,
        "author": {"steamid": steamid, "num_reviews": 2, "playtime_forever": 95,
                   "playtime_last_two_weeks": 0, "playtime_at_review": 80, "last_played": 1774000500},
        "hardware": {"os": "Windows 11", "cpu_name": "i5", "adapter_description": "GTX 1660",
                     "system_ram": 16384, "vram_size": 6144},
    }


def test_parse_reviews_hashes_author_and_keeps_fields():
    rows, authors = sa.parse_reviews({"reviews": [_review("1")]}, GAME, NOW, salt="s")
    r = rows[0]
    assert "steamid" not in r and len(r["author_hash"]) == 32
    assert r["author_hash"] == sa.hash_steamid("76561198000000001", "s")
    assert r["author_hash"] != sa.hash_steamid("76561198000000001", "other-salt")
    assert r["playtime_at_review_min"] == 80 and r["hw_gpu"] == "GTX 1660"
    assert r["created_at"].startswith("2026-03-20") and r["dev_responded_at"] is None
    assert authors == [{**{k: r[k] for k in ("collected_at", "app_id", "game_name", "author_hash")},
                        "steamid": "76561198000000001"}]


def test_backfill_pages_until_cursor_repeats_and_flushes(monkeypatch):
    from datetime import datetime, timezone
    from collector import backfill_reviews as b

    monkeypatch.setattr(b, "FLUSH_EVERY", 2)
    pages = [
        {"reviews": [_review("1"), _review("2")], "cursor": "c1", "total_matching": 3},
        {"reviews": [_review("2"), _review("3")], "cursor": "c2"},   # "2"는 중복
        {"reviews": [], "cursor": "c2"},
    ]
    client = MagicMock()
    client.fetch_reviews.side_effect = pages
    loader = MagicMock()
    loader.load.side_effect = lambda table, rows: len(rows)
    start = datetime(2026, 3, 1, tzinfo=timezone.utc)
    out = b.run_backfill(client, loader, GAME, start, datetime(2026, 12, 28, tzinfo=timezone.utc), "s")
    assert out["saved"] == 3 and out["pages"] == 3
    review_loads = [c.args[1] for c in loader.load.call_args_list if c.args[0] == "reviews"]
    assert sorted(r["recommendation_id"] for batch in review_loads for r in batch) == ["1", "2", "3"]
    assert client.fetch_reviews.call_args_list[1].kwargs["cursor"] == "c1"


def test_news_backfill_walks_back_until_window_start():
    from datetime import datetime, timezone

    from collector import backfill_news as bn

    def item(gid, day):
        ts = int(datetime(2026, 3, day, tzinfo=timezone.utc).timestamp())
        return {"gid": gid, "title": "t", "date": ts, "tags": ["patchnotes"] if gid == "a" else []}

    pages = {
        None: [item(str(i), 28 - i % 20) for i in range(100)],          # 3/9~3/28, 100개
        int(datetime(2026, 3, 9, tzinfo=timezone.utc).timestamp()): [item("x", 9), item("old", 1)] + [item("p", 2)],
    }
    pages[int(datetime(2026, 3, 9, tzinfo=timezone.utc).timestamp())].insert(0, item("a", 5))
    client = MagicMock()
    client.fetch_news.side_effect = lambda app_id, count, enddate: {"appnews": {"newsitems": pages.get(enddate, [])}}
    rows = bn.backfill_game(client, GAME, datetime(2026, 3, 2, tzinfo=timezone.utc), "2026-12-29T00:00:00+00:00")
    gids = {r["gid"] for r in rows}
    assert "old" not in gids and {"a", "p", "x", "0"} <= gids
    assert client.fetch_news.call_count == 2   # 3/2보다 옛날 글이 나와서 멈춤


def test_incremental_start_time_overlaps_and_falls_back():
    from datetime import datetime, timedelta, timezone

    from collector import incremental_reviews as ir

    now = datetime(2026, 12, 29, 15, 0, tzinfo=timezone.utc)
    last = datetime(2026, 12, 28, 9, 38, tzinfo=timezone.utc)
    assert ir.start_time(last, now) == last - timedelta(hours=6)          # 6시간 겹쳐 받기
    assert ir.start_time(last.isoformat(), now) == last - timedelta(hours=6)
    assert ir.start_time(None, now) == now - timedelta(days=3)            # 책갈피 없음 → 최근 3일


def test_failed_load_is_kept_in_pending(tmp_path, monkeypatch):
    import json as _json

    monkeypatch.setattr(m, "PENDING_DIR", tmp_path)
    m.save_pending("ccu_snapshots", [{"app_id": 1, "player_count": 5}], NOW)
    files = list(tmp_path.glob("ccu_snapshots__*.jsonl"))
    assert len(files) == 1
    assert _json.loads(files[0].read_text(encoding="utf-8").strip())["player_count"] == 5


def test_parse_owned_games_private_and_public():
    games = [GAME, FREE]
    private = sa.parse_owned_games({}, "h1", GAME, games, NOW)
    assert private == [{"collected_at": NOW, "author_hash": "h1", "cohort_app_id": 1808500,
                        "app_id": 1808500, "visible": False, "owns": None}]
    resp = {"game_count": 1, "games": [{"appid": 1808500, "playtime_forever": 600, "playtime_2weeks": 30,
                                         "rtime_last_played": 1798500000}]}
    rows = sa.parse_owned_games(resp, "h1", GAME, games, NOW)
    assert len(rows) == 2 and all(r["visible"] for r in rows)
    arc = next(r for r in rows if r["app_id"] == 1808500)
    assert arc["owns"] and arc["playtime_forever_min"] == 600 and arc["last_played_at"].startswith("2026")
    assert next(r for r in rows if r["app_id"] == 2073850)["owns"] is False


def test_panel_roster_and_one_request_per_person():
    from collector import panel

    games = [GAME, FREE]
    cands = [{"app_id": 1808500, "author_hash": f"a{i}", "steamid": f"s{i}", "sample_rank": i} for i in range(1, 6)]
    cands += [{"app_id": 2073850, "author_hash": "a1", "steamid": "s1", "sample_rank": 1}]   # 두 게임 모두 리뷰
    roster = panel.build_roster(cands, games, lambda _id: 3)
    assert [m["author_hash"] for m in roster[1808500]] == ["a1", "a2", "a3"]
    client = MagicMock()
    client.fetch_owned_games.return_value = {}
    rows, errors = panel.snapshot(client, roster, games, NOW)
    assert client.fetch_owned_games.call_count == 3 and not errors   # s1은 한 번만
    assert len(rows) == 4
    assert "steamid" not in rows[0]
