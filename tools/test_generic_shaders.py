"""The generic pixel library (`display.shader_library`) must see every key field the translator sees.

Bug class: a pixel key field that `nv2a_psh.c` reads to translate a shader but that the generic library's
specialization (`port/ios/host/generic_constants.h`) ignores. Two keys that differ only in that field would get
the same generic pipeline and one of them would draw wrong, with nothing failing until someone sees it. These
tests read the sources: every base-key field the translator reads is either read by `generic_pixel_constants_fill`
or listed in IGNORED with the reason it cannot matter on Metal, and every field past the base key is refused by
`generic_pixel_covers`'s size check. The CI job has no GPU; `tools/generic_compare` is the pixel comparison.

The mark that carries a key to the backend (`port/runtime/generic_key_mark.h`) is compiled and round-tripped too.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
PSH = ROOT / "port/linux/src/nv2a_psh.c"
CONSTANTS = ROOT / "port/ios/host/generic_constants.h"
RECORD = ROOT / "port/runtime/shader_record.h"
PDB = ROOT / "port/include/xdk/xdk_pdb.h"
MARK = ROOT / "port/runtime/generic_key_mark.h"

BASE_SIZE = 252

# base-key fields the translator reads that the generic library may ignore, with the reason
IGNORED = {
    "count_samples": "read only for the GL ES dialect's atomic occlusion counter; d3d8_device.c sets it only for "
    "GPU_OCCLUSION_SHADER_COUNTER, which the Metal backend never uses",
}

# D3DRS_PS* words the generic library leaves out: the constants are uniforms, and word 54 has no name
UNREAD_STATES = set(range(10, 26)) | {43, 44, 54}


def key_fields():
    text = RECORD.read_text()
    block = text[text.index("#define SHADER_RECORD_PS_FIELDS(X)"):]
    block = block[:block.index("\n\n")]
    return {
        name: (int(offset), int(size) * int(count))
        for name, offset, size, count in re.findall(r"X\((\w+), (\d+), (\d+), (\d+),", block)
    }


def states_enum():
    return {name: int(value) for name, value in re.findall(r"(D3DRS_PS\w+) = (\d+),", PDB.read_text())}


def generic_states():
    text = CONSTANTS.read_text()
    match = re.search(r"static const uint8_t states\[\] = \{([^}]*)\}", text)
    assert match, "generic_pixel_constants_fill's states table moved"
    return {int(value) for value in match.group(1).replace("\n", " ").split(",")}


def generic_read_bytes():
    """Key bytes generic_pixel_constants_fill reads outside the combiner words."""
    text = CONSTANTS.read_text()
    body = text[text.index("static inline void generic_pixel_constants_fill"):]
    read = set()
    for offset in re.findall(r"generic_key_word\(key, (\d+)\)", body):
        read |= set(range(int(offset), int(offset) + 4))
    for offset in re.findall(r"key\[(\d+) \+ stage\]", body):
        read |= set(range(int(offset), int(offset) + 4))
    read |= {int(offset) for offset in re.findall(r"key\[(\d+)\]", body)}
    return read


def test_translator_fields_are_known():
    fields = key_fields()
    used = set(re.findall(r"key->(\w+)", PSH.read_text()))
    assert used, "nv2a_psh.c no longer reads key fields by name"
    assert used <= set(fields), f"nv2a_psh.c reads fields shader_record.h does not list: {used - set(fields)}"


def test_base_fields_reach_the_generic_library():
    fields = key_fields()
    read = generic_read_bytes()
    used = set(re.findall(r"key->(\w+)", PSH.read_text())) - {"combiner_state"}
    missing = []
    for name in sorted(used):
        offset, size = fields[name]
        if offset >= BASE_SIZE or name in IGNORED:
            continue
        if not set(range(offset, offset + size)) <= read:
            missing.append(name)
    assert not missing, f"generic_pixel_constants_fill ignores base-key fields the translator reads: {missing}"


def test_ignored_fields_are_still_read():
    used = set(re.findall(r"key->(\w+)", PSH.read_text()))
    assert set(IGNORED) <= used, f"IGNORED lists fields the translator no longer reads: {set(IGNORED) - used}"


def test_combiner_words_reach_the_generic_library():
    enum = states_enum()
    states = generic_states()
    used = set(re.findall(r"state\[(D3DRS_PS\w+)", PSH.read_text()))
    assert used, "nv2a_psh.c no longer reads combiner words by name"
    needed = set()
    for name in used:
        needed.add(enum[name])
        if name.endswith("0") and name[:-1] + "1" in enum:
            needed |= {enum[name] + stage for stage in range(8)}
    assert needed <= states, f"generic_fragment ignores combiner words the translator reads: {needed - states}"
    assert set(range(enum["D3DRS_PS_MAX"])) - states == UNREAD_STATES


def test_extended_keys_are_refused():
    fields = key_fields()
    assert min(offset for offset, _ in fields.values() if offset >= BASE_SIZE) == BASE_SIZE
    assert max(offset + size for offset, size in fields.values() if offset < BASE_SIZE) == BASE_SIZE
    text = CONSTANTS.read_text()
    assert re.search(r"#define GENERIC_PIXEL_KEY_SIZE 252\b", text)
    covers = text[text.index("static inline int generic_pixel_covers"):]
    assert re.search(r"if \(key_size != GENERIC_PIXEL_KEY_SIZE\)\s*return 0;", covers[:600])


MARK_TEST = r"""
#include <stdio.h>
#define SHADER_RECORD_KEY_BASE_SIZE 252
#include "generic_key_mark.h"

int main(void)
{
	unsigned char key[252], back[252];
	char source[GENERIC_KEY_MARK_SIZE + 32];
	size_t index;

	for (index = 0; index < sizeof(key); index++)
		key[index] = (unsigned char)(index * 37 + 11);
	generic_key_mark_write(source, key);
	strcpy(source + GENERIC_KEY_MARK_SIZE, "fragment body");
	if (!generic_key_mark_read(source, back) || memcmp(key, back, sizeof(key)))
		return 1;
	source[sizeof(GENERIC_KEY_MARK) + 9] = 'G';
	if (generic_key_mark_read(source, back))
		return 2;
	generic_key_mark_write(source, key);
	source[GENERIC_KEY_MARK_SIZE - 2] = 'x';
	if (generic_key_mark_read(source, back))
		return 3;
	if (generic_key_mark_read("/* generic-key 00ab", back) || generic_key_mark_read("plain source", back))
		return 4;
	puts("ok");
	return 0;
}
"""


@pytest.mark.skipif(shutil.which("cc") is None, reason="no C compiler")
def test_key_mark_round_trips(tmp_path):
    (tmp_path / "mark.c").write_text(MARK_TEST)
    program = tmp_path / "mark"
    subprocess.run(
        ["cc", "-std=c99", "-Wall", "-Werror", "-I", str(MARK.parent), "-o", str(program), str(tmp_path / "mark.c")],
        check=True,
    )
    result = subprocess.run([str(program)], capture_output=True, text=True)
    assert result.returncode == 0 and result.stdout == "ok\n"
