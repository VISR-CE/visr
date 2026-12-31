"""Exercise the real LAN compatibility gate against advertised kinds.

The kind bytes are literals from the permitted network-format description.
A missing kind check must let SWAT through and fail this probe.
"""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probekit import cc, source as probe_source  # noqa: E402


def function(source, signature):
    """The text from `signature` through its closing brace. Kept only for the tests that import it
    (rule 3a's legacy list); new code uses probekit.source."""
    start = source.index(signature)
    opening = source.index("{", start)
    depth, end = 1, opening + 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[start:end]


def test_advertised_unsupported_kind_is_refused_before_join(tmp_path):
    source = (ROOT / "source/networking/network_client_manager.c").read_text()
    production = "\n".join(probe_source.function("source/networking/network_client_manager.c", name) for name in (
        "show_join_refusal", "network_game_client_advertised_game_compatible"))
    fixture = (ROOT / "port/ios/tests/network_discovery_probe.c").read_text()
    program = fixture.replace("/* PRODUCTION */", production)
    for name in ("halo_network_version.h", "halo_network_content.h", "halo_network_join_wire.h", "halo_code_text.h",
                 "halo_player_text.h"):
        program = program.replace('"' + name + '"',
                                  '"' + str(ROOT / "port/linux/include" / name) + '"')
    probe, binary = tmp_path / "discovery.c", tmp_path / "discovery"
    probe.write_text(program)
    cc.build([ROOT / "port/linux/src/delta_legacy_runtime.c", ROOT / "port/linux/src/player_text.c", probe], output=binary, std="c11",
             options=["-pthread"], port_stubs=True)
    result = subprocess.run([str(binary)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_lan_kind_is_retained_and_older_reserved_bytes_are_ignored(tmp_path):
    source = (ROOT / "source/networking/network_client_manager.c").read_text()
    declarations = "\n".join(probe_source.structure_in(source, name) for name in (
        "transport_key_id", "transport_key", "transport_xnaddr", "network_advertised_game",
        "message_server_game_advertise"))
    end = source.index("} network_game_client_advertised_versions")
    start = source.rindex("static struct\n", 0, end)
    declarations += "\n" + source[start:source.index(";", end) + 1]
    production = probe_source.function_in(source, "add_advertised_game")
    fixture = (ROOT / "port/ios/tests/network_advertisement_probe.c").read_text()
    program = fixture.replace("/* DECLARATIONS */", declarations).replace("/* PRODUCTION */", production)
    program = program.replace('"halo_network_version.h"',
                              '"' + str(ROOT / "port/linux/include/halo_network_version.h") + '"')
    program = program.replace('"halo_delta.h"', '"' + str(ROOT / "port/linux/include/halo_delta.h") + '"')
    probe, binary = tmp_path / "advertisement.c", tmp_path / "advertisement"
    probe.write_text(program)
    cc.build([ROOT / "port/linux/src/delta_legacy_runtime.c", probe], output=binary, std="c11",
             options=["-pthread"], port_stubs=True)
    result = subprocess.run([str(binary)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_the_internet_browser_grays_rows_it_cannot_join(tmp_path):
    source = (ROOT / "port/linux/game/menu_functions.c").read_text()
    declarations = probe_source.structure_in(source, "list_detail_kind") + "\n"
    declarations += probe_source.function_in(source, "list_detail_row_index")
    # The probe reads only the row names; the browser's real kind needs the whole screen.
    declarations += ('\nstatic char const *const browser_row_names[] = { "server_item_1", "server_item_2" };\n'
                     'static boolean browser_row_blocked(short index);\n'
                     'static unsigned long browser_row_game(short index);\n'
                     'static struct list_detail_kind const browser_kind = { .list_name = "join_game_items_list", '
                     '.row_names = browser_row_names, .row_count = 2, .state = &browser_list, '
                     '.row_unavailable = browser_row_blocked, .row_entry = browser_row_game };\n'
                     'static struct list_detail_kind const *const list_detail_kinds[] = { &browser_kind };\n')
    join_enum = source[source.index("enum\n{\n\t_browser_join_ok"):]
    declarations += "\n" + join_enum[:join_enum.index("};") + 3]
    declarations += "\n" + probe_source.function_in(source, "browser_join_block")
    declarations += "\n" + probe_source.function_in(source, "browser_listing_blocked")
    declarations += "\n" + probe_source.function_in(source, "browser_row_blocked")
    declarations += "\n" + probe_source.function_in(source, "browser_row_game")
    declarations += "\n" + probe_source.function_in(source, "list_detail_entry_index")
    declarations += "\n" + probe_source.function_in(source, "list_detail_row_unavailable")
    declarations += "\n" + probe_source.function_in(source, "list_detail_row_entry")
    declarations += "\n"
    # fake: no row of the browser declares a disabled_when condition (tools/test_menu_row_conditions.py runs the real one)
    declarations += "static boolean menu_row_disabled(struct widget_instance const *widget) { (void)widget; return FALSE; }\n"
    declarations += "\n" + probe_source.function_in(source, "list_detail_kind_row")
    declarations += "\n" + probe_source.function_in(source, "ui_widget_port_row_unavailable")
    declarations += "\n" + probe_source.function_in(source, "ui_widget_port_selection_row")
    declarations += "\n" + probe_source.function_in(source, "ui_widget_port_selection_entry")
    renderer = (ROOT / "source/interface/ui_widget.c").read_text()
    start = renderer.index("\tif (ui_widget_port_row_unavailable(widget))")
    tint = renderer[start:renderer.index(";", start) + 1]
    fixture = (ROOT / "port/ios/tests/network_browser_probe.c").read_text()
    program = fixture.replace("/* DECLARATIONS */", declarations)
    program = program.replace("/* TINT */", tint)
    program = program.replace('"halo_network_content.h"',
                              '"' + str(ROOT / "port/linux/include/halo_network_content.h") + '"')
    probe, binary = tmp_path / "browser.c", tmp_path / "browser"
    probe.write_text(program)
    cc.build([ROOT / "port/linux/src/delta_legacy_runtime.c", probe], output=binary, std="c11",
             options=["-pthread", "-iquote", str(ROOT / "port/linux/src"), "-iquote", str(ROOT / "port/linux/include")],
             port_stubs=True)
    result = subprocess.run([str(binary)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
