#!/usr/bin/env python3
"""Every allocation of the game state, in order: the layout a saved game must have for a build to load it.

The game refuses a saved game whose layout checksum (a CRC of the allocations' sizes) is not its own, so changing one
size, by a field added to a structure or a pool made larger, makes every player's saved game unusable.
tools/saved_game_layout.txt has the sizes, and port/linux/include/halo_port_capacity.h the checksum they give
(HALO_PORT_SAVED_GAME_LAYOUT). test_saved_game_layout.py holds the two together; `--check` asks the compiler for the
sizes the sources give now, and fails on one that is not the table's.

    python3 tools/saved_game_layout.py --check

A checkout configured with `python3 configure.py --ios` is needed (as after any iOS build). Rows marked `run` have a size
only the running game works out: the game logs a checksum that is not HALO_PORT_SAVED_GAME_LAYOUT at a level's start.

To change the layout on purpose: update the table, then the checksum, and say in the change that saved games of earlier
builds no longer load."""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from implicit_declarations import guest_commands, syntax_command  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
TABLE = ROOT / "tools" / "saved_game_layout.txt"
ALLOCATORS = re.compile(r"\bgame_state_(?:malloc|gpu_malloc|data_new|memory_pool_new|lruv_cache_new)\s*\(")
# the allocators' own file, whose calls pass on what they are given
OWN = "source/saved games/game_state.c"
# Each call's size as an array's length, which the compiler names when it refuses the pointer. A data array is its
# elements after a header (data_allocation_size).
PRELUDE = """
#include "cseries.h"
#include "memory/data.h"
#include "saved games/game_state.h"
#define SAVED_GAME_LAYOUT(size) saved_game_layout_take((char (*)[size])0)
struct saved_game_layout_size;
void *saved_game_layout_take(struct saved_game_layout_size *);
#define game_state_malloc(name, type, size) SAVED_GAME_LAYOUT(size)
#define game_state_gpu_malloc(name, type, size) SAVED_GAME_LAYOUT(size)
#define game_state_data_new(name, count, size) SAVED_GAME_LAYOUT(sizeof(struct data_array) + (count) * (size))
"""
SIZE = re.compile(r"'char \(\*\)\[(\d+)\]' to parameter of type 'struct saved_game_layout_size \*'")


def rows(path: Path = TABLE) -> list[tuple[int, str, str]]:
    """(size, source file or `run`, name) of each allocation, in the order the game makes them"""
    found = []
    for line in path.read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            size, file, name = line.split("\t")
            found.append((int(size), file, name))
    return found


def sizes(command: list[str], prelude: Path, cwd: Path) -> tuple[set[int], str]:
    """the constant sizes a source's calls give, and the compiler's messages when it did not compile"""
    result = subprocess.run([*syntax_command(command), "-include", str(prelude), "-ferror-limit=0",
                             "-Wincompatible-pointer-types", "-Wno-error=incompatible-pointer-types"],
                            cwd=cwd, capture_output=True, text=True)
    return {int(size) for size in SIZE.findall(result.stderr)}, result.stderr if result.returncode else ""


def compare(found: dict[str, set[int]], table: list[tuple[int, str, str]]) -> list[str]:
    """what the sources and the table disagree on"""
    expected: dict[str, set[int]] = {}
    for size, file, _ in table:
        if file != "run":
            expected.setdefault(file, set()).add(size)
    problems = []
    for file in sorted(found.keys() | expected.keys()):
        here, there = found.get(file, set()), expected.get(file, set())
        if here != there:
            names = ", ".join(name for _, row, name in table if row == file) or "nothing"
            problems.append(f"{file} ({names}): the sources give {sorted(here - there)}, "
                            f"the table has {sorted(there - here)}")
    return problems


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="fail on a size that is not the table's")
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    commands = [(file, command) for file, command in guest_commands(ROOT)
                if file != OWN and (ROOT / file).exists() and
                ALLOCATORS.search((ROOT / file).read_text(encoding="latin-1"))]
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(args.jobs) as pool:
        prelude = Path(folder) / "saved_game_layout.h"
        prelude.write_text(PRELUDE)
        results = list(pool.map(lambda item: sizes(item[1], prelude, ROOT), commands))
    problems = [f"did not compile: {file}: {messages.strip().splitlines()[0]}"
                for (file, _), (_, messages) in zip(commands, results) if messages]
    found = {file: given for (file, _), (given, _) in zip(commands, results) if given}
    problems += compare(found, rows())
    for problem in problems:
        print(f"saved_game_layout: {problem}", file=sys.stderr)
    print(f"saved_game_layout: {sum(map(len, found.values()))} sizes from the sources, "
          f"{len(problems)} problems")
    if args.check and problems:
        print("saved_game_layout: a changed size makes every player's saved game unusable; if that is meant, see "
              "tools/saved_game_layout.py", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
