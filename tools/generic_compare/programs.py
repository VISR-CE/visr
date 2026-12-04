#!/usr/bin/env python3
"""Write the vertex programs generic_compare times: one line a program, `NAME PACKED_MASK WORDS`.

Reads a dump folder (debug.gpu_dump_shaders): NAME.vsh is a program's microcode (an 8-byte header, then 16 bytes an
instruction) and NAME.metal the translator's source for it, from which the packed attribute mask is read (the
attributes fetched with fetch_packed), so that the source the tool translates again is the one the run compiled.

programs.py FOLDER OUT
"""
import re
import sys
from pathlib import Path


def main():
    folder, out = Path(sys.argv[1]), Path(sys.argv[2])
    lines = []
    for path in sorted(folder.glob("*.vsh")):
        words = path.read_bytes()[8:]
        if not words or len(words) % 16:
            raise SystemExit(f"{path.name}: {len(words)} bytes of instructions")
        source = path.with_suffix(".metal")
        mask = 0
        if source.exists():
            for index in re.findall(r"uint v(\d+)_packed = fetch_packed", source.read_text()):
                mask |= 1 << int(index)
        lines.append(f"{path.stem} {mask:x} {words.hex()}")
    out.write_text("\n".join(lines) + "\n")
    print(f"programs: {len(lines)}")


if __name__ == "__main__":
    main()
