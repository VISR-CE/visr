"""The frame log's level= names the map the game loaded, not the last queued solo map (a benchmark launch loads its
map another way, leaving main_get_map_name stale)."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def test_scene_level_prefers_the_loaded_map():
    scene = (ROOT / "port/linux/game/scene_class.c").read_text()
    body = scene[scene.index("static void scene_level("):scene.index("unsigned char pc_menu_split_players")]
    assert "game_loaded_map_name()" in body
    assert body.index("game_loaded_map_name()") < body.index("main_get_map_name()")


def test_loaded_map_name_comes_from_the_loaded_options():
    game = (ROOT / "source/game/game.c").read_text()
    body = game[game.index("char const *game_loaded_map_name("):]
    body = body[:body.index("}")]
    assert "map_loaded" in body and "options.map_name" in body
