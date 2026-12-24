"""The layout a saved game must have for this build to load it does not change unnoticed.

The class of bug: a change to a structure or a pool quietly makes every player's saved game unusable. The game checks a
CRC of its allocations' sizes; the sizes are pinned in tools/saved_game_layout.txt and their CRC, worked out here by the
game's own crc.c, in halo_port_capacity.h. tools/saved_game_layout.py (the iOS workflow) compares the table with what
the compiler gives."""
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import saved_game_layout  # noqa: E402
from probekit import cc  # noqa: E402
from probekit import source as probe_source  # noqa: E402

# the checksum in the header of every saved game made since October 12, 2026: what players have
PLAYERS_SAVED_GAMES = 0x67EC7664


@pytest.fixture(scope="module")
def layout_checksum(tmp_path_factory):
    """game_state_malloc's checksum of the sizes, by source/memory/crc.c (the game's long is 32 bits)"""
    folder = tmp_path_factory.mktemp("saved-game-layout")
    crc = (ROOT / "source/memory/crc.c").read_text(encoding="latin-1")
    source = folder / "probe.c"
    source.write_text("\n".join([
        "#include <assert.h>\n#include <stdio.h>\n#include <stdlib.h>\n#define long int\ntypedef int boolean;",
        "typedef unsigned char byte;\n#define TRUE 1\n#define FALSE 0",
        "#define match_assert(file, line, condition) assert(condition)",
        probe_source.structure_in(crc, "crc_globals") + ";", "static struct crc_globals crc_globals;",
        *(probe_source.function_in(crc, name) for name in ("crc_new", "build_crc_table", "crc_checksum_buffer")),
        "int main(int argc, char **argv)\n{\n\tunsigned long checksum;\n\tint index;\n\n\tcrc_new(&checksum);",
        "\tfor (index = 1; index < argc; index++)\n\t{\n\t\tlong size = atoi(argv[index]);\n",
        "\t\tcrc_checksum_buffer(&checksum, &size, sizeof(size));\n\t}\n\tprintf(\"%u\", checksum);\n\treturn 0;\n}\n"]))
    assert cc.available(), "clang is required for the saved game layout test"
    probe = cc.build([source], output=folder / "probe", std="gnu11", relaxed=["unused-function"])
    return lambda sizes: int(subprocess.run([str(probe), *map(str, sizes)],
                                            capture_output=True, text=True, check=True).stdout)


def test_the_table_gives_the_checksum_of_the_saved_games_players_have(layout_checksum):
    sizes = [size for size, _, _ in saved_game_layout.rows()]
    assert layout_checksum(sizes) == PLAYERS_SAVED_GAMES, saved_game_layout.__doc__
    pinned = (ROOT / "port/linux/include/halo_port_capacity.h").read_text()
    assert f"#define HALO_PORT_SAVED_GAME_LAYOUT 0x{PLAYERS_SAVED_GAMES:08X}\n" in pinned
    assert layout_checksum([sizes[0] + 4, *sizes[1:]]) != PLAYERS_SAVED_GAMES


def test_every_source_that_allocates_is_in_the_table():
    listed = {file for _, file, _ in saved_game_layout.rows()} - {"run"}
    allocating = {path.relative_to(ROOT).as_posix() for path in (ROOT / "source").rglob("*.c")
                  if saved_game_layout.ALLOCATORS.search(path.read_text(encoding="latin-1"))} - {saved_game_layout.OWN}
    assert allocating == listed


@pytest.mark.parametrize("change, expected", [
    (lambda sizes: None, 0),
    (lambda sizes: sizes["source/game/game.c"].add(280), 1),
    (lambda sizes: sizes["source/ai/encounters.c"].discard(4096), 1),
    (lambda sizes: sizes.update({"source/ai/new.c": {12}}), 1),
])
def test_a_size_that_is_not_the_tables_is_reported(change, expected):
    table = saved_game_layout.rows()
    found = {}
    for size, file, _ in table:
        if file != "run":
            found.setdefault(file, set()).add(size)
    change(found)
    assert len(saved_game_layout.compare(found, table)) == expected
