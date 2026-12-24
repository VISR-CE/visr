"""Run the production internet listing parser and browser metadata binding.

A missing stamp read or compatibility gate admits unsupported games. Literal
records follow the permitted format description, independent of listing_make.
"""
from pathlib import Path
import subprocess
from probekit import cc, source
from test_network_discovery import function

ROOT = Path(__file__).resolve().parents[1]


def test_internet_kind_and_malformed_listings(tmp_path):
    source = (ROOT / "port/linux/src/p2p_lobby.c").read_text()
    declarations = "\n".join(function(source, "struct " + name + "\n") + ";"
                             for name in ("listing", "game", "tombstone", "queued"))
    stamp = function((ROOT / "port/linux/src/p2p_internal.h").read_text(), "static inline unsigned long p2p_stamp(")
    production = stamp + "\n" + "\n".join(function(source, signature) for signature in (
        "static unsigned long get_long(", "static int get_text(",
        "static int listing_read(", "static void listing_show(", "static void listing_take("))
    fixture = (ROOT / "port/ios/tests/network_internet_kind_probe.c").read_text()
    program = fixture.replace("/* DECLARATIONS */", declarations).replace("/* PRODUCTION */", production)
    probe, binary = tmp_path / "internet.c", tmp_path / "internet"
    probe.write_text(program)
    cc.build([ROOT / "port/linux/src/delta_legacy_runtime.c", probe], output=binary, std="c11",
             options=["-pthread", "-iquote", ROOT / "port/linux/src", "-iquote", ROOT / "port/linux/include"],
             port_stubs=True)
    result = subprocess.run([str(binary)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_internet_browser_names_a_kind_by_the_one_kind_table(tmp_path):
    """Bug class: the internet list named a kind in a copy of its own (a ticker reason, a row label) that drifted from
    the kind table. The row's and the panel's type text and the join reason read `halo_network_kind_title` and
    `halo_network_kind_reason` alone; the legacy table's row text (LAN) lives in its own function."""
    source = (ROOT / "port/linux/game/menu_functions.c").read_text()
    assert "halo_network_kind_title(game->kind)" in function(
        source, "static void browser_listing_type_text(struct p2p_listing const *game, wchar_t *text, short size)\n{")
    assert "halo_network_kind_reason(game->kind)" in function(source, "static short browser_join_block(")
    update = function(source, "static void lobby_browser_tick(struct widget_instance *list)\n{") + function(
        source, "static void lobby_browser_status(wchar_t *text, short size)\n{")
    assert "halo_network_kind_reason" not in update and "game_kind_type_text" not in update


def test_enemy_vehicle_entry_label_and_join_state_have_one_source():
    """Bug class: text and state a join depends on copied beside their owner. The listed-game label comes from the
    shared table (no literal in the menu), and the refusal statics reset when a join starts and when the client is
    disposed, so a refusal never reads the previous host's flags."""
    menu = ROOT / "port/linux/game/menu_functions.c"
    source.assert_reaches(menu, "direct_link_step", "HALO_NETWORK_ENEMY_VEHICLE_ENTRY_LABEL")
    assert not source.reach_contains(menu, "direct_link_step", "Needs Enemy Vehicle Entry")
    client_path = ROOT / "source/networking/network_client_manager.c"
    client = client_path.read_text()
    initiate = function(client, "boolean network_game_client_initiate_join_game(")
    assert source.calls_in_order(initiate, "network_game_join_features_reset();",
                                 "network_game_client_join_advertised = advertised;")
    for name in ("network_game_client_dispose", "network_game_client_initiate_join_game"):
        source.assert_reaches(client_path, name, "network_game_join_features_reset(", depth=1)
    reset = function(client, "static void network_game_join_features_reset(")
    assert source.calls_in_order(reset, "network_game_client_join_advertised = FALSE;", "network_game_client_join_flags = 0;")
