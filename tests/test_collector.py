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
