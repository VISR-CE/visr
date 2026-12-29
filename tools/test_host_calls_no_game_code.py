"""Bug class: a host file (port/ios/host) calls a function of the game. The game is a separate 32-bit image there, so the
app does not link, and only a build for that device shows it (the Vision Pro build: `menu_in_network_game`). The game
tells the host instead, through a function of port/runtime/host_imports.list."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probekit import source  # noqa: E402

HOST = ROOT / "port/ios/host"


def defined_names(paths):
    return {name for path in paths for name, *_ in source.definitions(path.read_text(encoding="latin-1"))}


def game_functions_called(text, game, host):
    return sorted(set(source.called_names(text)) & game - host)


def test_no_host_file_calls_a_function_only_the_game_has():
    host = defined_names(path for path in HOST.iterdir() if path.suffix in {".c", ".m", ".mm", ".h"})
    host |= defined_names((ROOT / "port/linux/src").glob("*.[ch]"))  # (units the host compiles too)
    game = defined_names((ROOT / "port/linux/game").glob("*.c"))
    assert game_functions_called("hold = !menu_in_network_game();", game, host) == ["menu_in_network_game"]
    found = {path.name: names for path in sorted(HOST.iterdir()) if path.suffix in {".c", ".m", ".mm", ".h"}
             if (names := game_functions_called(path.read_text(encoding="latin-1"), game, host))}
    assert not found, "the game must tell the host (port/runtime/host_imports.list)"
