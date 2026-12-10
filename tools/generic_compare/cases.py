#!/usr/bin/env python3
"""Write the cases generic_compare runs: one line a case, `NAME KEYHEX EXACT SETS`.

A case is a base pixel shader key (252 bytes, struct nv2a_pixel_shader_key, xgpu.h) and an exact border mask.
SETS names where the key comes from, comma separated: `list:MAP` for each bundled list that has it
(port/shader-lists), `corpus` for a key file in a folder given with --corpus (a run's dump), `fixture` for
tools/shader_fixture_keys.py's synthetic keys (every texture mode, fog mode and alpha test), and `fuzz` for
random keys made here from a fixed seed. Every key gets a case with mask 0; a key a list's pipeline line draws
with exact borders also gets a case with that mask.

cases.py REPO OUT [--corpus FOLDER]... [--fuzz COUNT]
"""
import argparse
import hashlib
import random
import struct
import sys
from pathlib import Path

KEY_SIZE = 252
# modes that sample, with the sampler kinds the fuzz gives them (1 2D, 2 3D, 3 cube, 5 a pooled target)
FUZZ_MODES = {
    0: [(0x00, 0), (0x01, 1), (0x01, 5), (0x02, 2), (0x03, 3), (0x04, 0), (0x05, 0), (0x01, 0)],
    1: [(0x00, 0), (0x01, 1), (0x02, 2), (0x03, 3), (0x04, 0), (0x05, 0), (0x06, 1), (0x07, 1), (0x0f, 1), (0x10, 1),
        (0x11, 0), (0x09, 1)],
    2: [(0x00, 0), (0x01, 1), (0x03, 3), (0x04, 0), (0x06, 1), (0x07, 1), (0x0f, 1), (0x10, 1), (0x11, 0), (0x09, 1),
        (0x0b, 3), (0x0a, 0)],
    3: [(0x00, 0), (0x01, 1), (0x03, 3), (0x04, 0), (0x06, 1), (0x07, 1), (0x0f, 1), (0x10, 1), (0x11, 0), (0x09, 1),
        (0x0a, 0), (0x0c, 3), (0x12, 3), (0x0d, 2), (0x0e, 3)],
}
READABLE = [0, 1, 2, 3, 4, 5, 8, 9, 10, 11, 12, 13]
WRITABLE = [0, 4, 5, 8, 9, 10, 11, 12, 13]


def fuzz_key(rng):
    state = [0] * 57
    count = rng.choice([1, 1, 2, 2, 3, 4, 8])
    state[53] = count | (rng.getrandbits(1) << 8) | (rng.getrandbits(1) << 12) | (rng.getrandbits(1) << 16)

    def inputs():
        word = 0
        for _ in range(4):
            word = (word << 8) | rng.choice(READABLE) | (rng.getrandbits(1) << 4) | (rng.randrange(8) << 5)
        return word

    def outputs(rgb):
        flags = rng.choice([0, 0, 0, 0x08, 0x10, 0x18, 0x20, 0x30]) | (rng.choice([0, 0, 0, 4]))
        if rgb:
            flags |= rng.choice([0, 0, 0, 1, 2, 3]) | rng.choice([0, 0, 0, 0x40, 0x80, 0xc0])
            if flags & 4:
                flags &= ~3  # a mux of dot products is not a combination the hardware defines
        return (flags << 12) | (rng.choice(WRITABLE) << 8) | (rng.choice(WRITABLE) << 4) | rng.choice(WRITABLE)

    for stage in range(count):
        state[0 + stage] = inputs()
        state[26 + stage] = outputs(False)
        state[34 + stage] = inputs()
        state[45 + stage] = outputs(True)
    if rng.randrange(8):
        final = READABLE + [14, 15]
        abcd = 0
        for _ in range(4):
            abcd = (abcd << 8) | rng.choice(final) | (rng.getrandbits(1) << 4) | (rng.getrandbits(1) << 5)
        e, f, g = (rng.choice(READABLE) | (rng.getrandbits(1) << 4) | (rng.getrandbits(1) << 5) for _ in range(3))
        state[8] = abcd
        state[9] = (e << 24) | (f << 16) | (g << 8) | (rng.randrange(8) << 5)
    state[42] = rng.getrandbits(16)
    state[55] = rng.randrange(5) | (rng.randrange(5) << 4) | (rng.randrange(5) << 8)
    state[56] = (rng.getrandbits(1) << 16) | (rng.randrange(3) << 20)
    modes, kinds = [], []
    for stage in range(4):
        mode, kind = rng.choice(FUZZ_MODES[stage])
        modes.append(mode)
        kinds.append(kind)
    texture_modes = sum(mode << (5 * stage) for stage, mode in enumerate(modes))
    alpha_kill = [rng.choice([0, 0, 0, 1]) for _ in range(4)]
    color_sign = [rng.choice([0, 0, 0, rng.randrange(16)]) for _ in range(4)]
    alpha_test = rng.choice([0, 0, 0x200 + rng.randrange(8)])
    fog = rng.getrandbits(1)
    coverage = rng.choice([0, 0, 0, 0, 1, 3])
    return struct.pack("<57II4B4B4BIBBBB", *state, texture_modes, *kinds, *alpha_kill, *color_sign, alpha_test, fog,
                       rng.randrange(4), 0, coverage)


def base_key(data):
    """A key's base bytes, or None for a key with an extended field set: the game compiles those from source and
    never asks the library for them (`shader_library_wanted`), so there is nothing to compare. A base key may
    arrive at its full size with the extended fields zero."""
    if any(data[KEY_SIZE:]):
        return None
    return bytes(data[:KEY_SIZE])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("repo", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--corpus", type=Path, action="append", default=[])
    parser.add_argument("--fuzz", type=int, default=200)
    arguments = parser.parse_args()

    sets = {}   # key hex -> set labels, in first-seen order
    names = {}  # key hex -> name
    exact = {}  # key hex -> masks

    def add(key_hex, label, name=None):
        if len(key_hex) != 2 * KEY_SIZE:
            raise SystemExit(f"a key of {len(key_hex) // 2} bytes in {label}")
        sets.setdefault(key_hex, [])
        if label not in sets[key_hex]:
            sets[key_hex].append(label)
        names.setdefault(key_hex, name or hashlib.blake2b(bytes.fromhex(key_hex), digest_size=8).hexdigest())

    for path in sorted((arguments.repo / "port/shader-lists").glob("*.txt")):
        by_name = {}
        for line in path.read_text().splitlines():
            fields = line.split()
            if fields[:1] == ["ps"]:
                by_name[fields[1]] = fields[2]
                add(fields[2], f"list:{path.stem}", fields[1])
            elif fields[:1] == ["pipeline"] and int(fields[8]) and fields[2] in by_name:
                exact.setdefault(by_name[fields[2]], set()).add(int(fields[8]))
    for folder in arguments.corpus:
        for path in sorted(folder.glob("*.key")):
            add(path.read_bytes()[:KEY_SIZE].hex(), "corpus")
    sys.path.insert(0, str(arguments.repo / "tools"))
    import shader_fixture_keys
    extended = 0
    for name, data in shader_fixture_keys.keys().items():
        base = base_key(data)
        if base is None:
            extended += 1
        else:
            add(base.hex(), "fixture")
    rng = random.Random(20261203)
    for _ in range(arguments.fuzz):
        add(fuzz_key(rng).hex(), "fuzz")
    lines = []
    for key_hex, labels in sets.items():
        for mask in [0] + sorted(exact.get(key_hex, ())):
            lines.append(f"{names[key_hex]} {key_hex} {mask} {','.join(labels)}")
    arguments.out.write_text("\n".join(lines) + "\n")
    print(f"cases: {len(sets)} keys, {len(lines)} cases; {extended} fixture keys with extended fields left out")


if __name__ == "__main__":
    main()
