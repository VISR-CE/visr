"""How two builds of the game see each other's hosted games before anyone joins: the Internet directory listing
(directory.c) and the LAN advertisement (advertise.c). Each program is built from one source tree with that tree's
own code, so a host of one build can be shown to a player on another."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from probekit import cc, source  # noqa: E402

HERE = pathlib.Path(__file__).resolve().parent
MENUS = "port/linux/game/menu_functions.c"
CLIENT = "source/networking/network_client_manager.c"
SERVER = "source/networking/network_server_message_handler.c"
# visr-v0.6.25 and older have no browser_listing_can_join: choosing a listing fails on this condition.
OLD_CONDITION = '!game->open || !game->joinable || !config_boolean("network.online")'


def browser_rule(menus):
    """The server browser's own rule for a listing a player may choose, as listing_can_join."""
    if "browser_listing_can_join" in menus:
        body = "\n".join([source.enumeration_in(menus, "_browser_join_ok"),
                          source.function_in(menus, "browser_join_block"),
                          source.function_in(menus, "browser_listing_can_join")])
        condition = "browser_listing_can_join(game)"
    elif menus.count(f"if ({OLD_CONDITION})") == 1:
        body, condition = "", f"!({OLD_CONDITION})"
    else:
        raise LookupError("the server browser's rule for a listing a player may choose was not found")
    return f"{body}\nstatic boolean listing_can_join(struct p2p_listing const *game)\n{{\n\treturn {condition};\n}}\n"


def include_options(tree, *folders):
    # -iquote: the tree's posix header replacements must not stand in for the system's <stdio.h>.
    return [option for folder in folders for option in ("-iquote", str(tree / folder))] + ["-pthread"]


def build_directory(directory, tree):
    """The Internet directory program of one tree."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "browser.inc").write_text(browser_rule((tree / MENUS).read_text()))
    # The lobby is compiled apart from the check it is driven by, with platform.h's Xbox headers left out.
    lobby = directory / "lobby.c"
    lobby.write_text('#define __HALO_LINUX_PLATFORM_H\n#include <time.h>\n#include <unistd.h>\n'
                     'void platform_log(const char *format, ...);\n#include "p2p_lobby.c"\n')
    port, crypto = tree / "port/linux/src", tree / "port/third_party/monocypher"
    return cc.build([HERE / "directory.c", lobby, port / "p2p_crypto.c", port / "delta_legacy_runtime.c",
                     port / "delta_platform.c", crypto / "monocypher.c", crypto / "monocypher-ed25519.c"],
                    output=directory / "directory", includes=[], relaxed=["error"],
                    options=["-iquote", str(directory)] + include_options(
                        tree, "tools", "port/linux/src", "port/linux/include", "port/third_party/monocypher"))


def build_advertise(directory, tree):
    """The LAN advertisement program of one tree."""
    directory.mkdir(parents=True, exist_ok=True)
    client, server = (tree / CLIENT).read_text(), (tree / SERVER).read_text()
    [versions] = [body for name, _, _, body in source.static_variables_in(client)
                  if name == "network_game_client_advertised_versions" and body]
    (directory / "declarations.inc").write_text("\n".join(
        [source.structure_in(client, name) for name in ("transport_key_id", "transport_key", "transport_xnaddr",
                                                        "network_advertised_game", "message_server_game_advertise")]
        + [f"static struct {versions} network_game_client_advertised_versions[MAXIMUM_NETWORK_ADVERTISED_GAMES];"]) + "\n")
    receiver, texts = ["add_advertised_game", "network_game_client_advertised_game_compatible"], []
    if "static void show_join_refusal(" in client:  # a tree from before the catalog's refusals names the box itself
        receiver.insert(0, "show_join_refusal")
        texts = [tree / "port/linux/src/player_text.c"]
    (directory / "receiver.inc").write_text(
        ('#include "halo_code_text.h"\n#include "halo_player_text.h"\n' if texts else "")
        + "\n".join(source.function_in(client, name) for name in receiver) + "\n")
    first, last = "unsigned version = delta_legacy_announce_version();", "|= HALO_PORT_ADVERTISED_IN_PROGRESS_FLAG;"
    if server.count(first) != 1 or server.count(last) != 1:
        raise LookupError("the host's advertisement no longer fills its reserved bytes in one place")
    (directory / "sender.inc").write_text(
        "{\n" + server[server.index(first):server.index(last) + len(last)] + "\n}\n")
    return cc.build([HERE / "advertise.c", tree / "port/linux/src/delta_legacy_runtime.c"] + texts,
                    output=directory / "advertise", includes=[], relaxed=["error"],
                    options=["-iquote", str(directory)] + include_options(tree, "port/linux/src", "port/linux/include"))
