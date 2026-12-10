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

from probekit import cc, source

ROOT = Path(__file__).parents[1]
PSH = ROOT / "port/linux/src/nv2a_psh.c"
CONSTANTS = ROOT / "port/ios/host/generic_constants.h"
RECORD = ROOT / "port/runtime/shader_record.h"
PDB = ROOT / "port/include/xdk/xdk_pdb.h"
MARK = ROOT / "port/runtime/generic_key_mark.h"
DEVICE = ROOT / "port/linux/src/d3d8_device.c"

BASE_SIZE = 252

# base-key fields the translator reads that the generic library may ignore, with the reason
IGNORED = {
    "count_samples": "read only for the GL ES dialect's atomic occlusion counter; d3d8_device.c sets it only for "
    "GPU_OCCLUSION_SHADER_COUNTER, which the Metal backend never uses",
}

# D3DRS_PS* words the generic library leaves out: the constants are uniforms, and word 54 has no name
UNREAD_STATES = set(range(10, 26)) | {43, 44, 54}


def key_fields():
    block = source.macro(RECORD, "SHADER_RECORD_PS_FIELDS")
    return {
        name: (int(offset), int(size) * int(count))
        for name, offset, size, count in re.findall(r"X\((\w+), (\d+), (\d+), (\d+),", block)
    }


def states_enum():
    return {name: int(value) for name, value in re.findall(r"(D3DRS_PS\w+) = (\d+),", PDB.read_text())}


def generic_states():
    text = source.body(CONSTANTS, "generic_pixel_constants_fill")
    table = text.partition("states[]")[2].partition("{")[2].partition("}")[0]
    assert table.strip(), "generic_pixel_constants_fill's states table moved"
    return {int(value) for value in table.replace("\n", " ").split(",") if value.strip()}


def generic_read_bytes():
    """Key bytes generic_pixel_constants_fill reads outside the combiner words."""
    body = source.body(CONSTANTS, "generic_pixel_constants_fill")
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
    assert source.constant(CONSTANTS, "GENERIC_PIXEL_KEY_SIZE") == "252"
    covers = source.body(CONSTANTS, "generic_pixel_covers")
    assert re.search(r"if \(key_size != GENERIC_PIXEL_KEY_SIZE\)\s*return 0;", covers)



def test_only_unlisted_keys_reach_the_library():
    """Bug class: a shader a list warms goes to the generic library. Listed shaders compile from their source while
    the lists warm (no frame waits on them), so the library takes only the draw-time compiles no list held; the choice
    is made in one place, `shader_library_wanted`, and nothing else marks a source for the backend."""
    text = source.read(DEVICE)
    wanted = source.body(DEVICE, "shader_library_wanted")
    assert re.search(r"return wanted && !shader_list_warming &&", wanted)
    masked = source.mask(text)
    assert len(re.findall(r"\bshader_library_wanted\(", masked)) == 2  # the definition and its one caller
    assert len(re.findall(r"\bshader_library_mark\(", masked)) == 2
    getter = source.body(DEVICE, "fragment_entry_get")
    assert re.search(r"\bshader_library_wanted\(key\) \? shader_library_mark\(", getter)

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
    cc.build([tmp_path / "mark.c"], output=program, std="c99", includes=[MARK.parent])
    result = subprocess.run([str(program)], capture_output=True, text=True)
    assert result.returncode == 0 and result.stdout == "ok\n"


# Bug class: a copy of the uniform buffer's layout kept by hand. The backend fills one buffer from gpu_uniforms.h's
# table; a struct that lists the rows itself reads the wrong slot for every row after one added to the table (a
# copy without hdr_gain made texture_lod_bias read hdr_gain's 1.0, so every library shader sampled a mip too low).
UNIFORMS = ROOT / "port/linux/src/gpu_uniforms.h"
UNIFORM_STRUCTS = [
    ROOT / "port/ios/shaders/generic_fragment.metal",
    ROOT / "tools/generic_compare/generic_vertex.metal",
    ROOT / "tools/generic_compare/compare.m",
]
UNIFORM_READERS = [
    ROOT / "port/ios/shaders/generic_fragment_body.h",
    ROOT / "tools/generic_compare/generic_vertex_body.h",
]


def uniform_rows():
    rows = re.findall(r"X\((\w+), \w+, \d+, \w+\)", source.macro(UNIFORMS, "GPU_UNIFORMS"))
    assert len(rows) > 10, "GPU_UNIFORMS moved"
    return rows


def uniforms_struct(path):
    """The file's uniform buffer struct (Uniforms in Metal, uniforms in the harness), or None."""
    for name in ("Uniforms", "uniforms"):
        try:
            return source.structure(path, name)
        except LookupError:
            continue
    return None


@pytest.mark.parametrize("path", UNIFORM_STRUCTS, ids=lambda path: path.name)
def test_uniform_structs_come_from_the_table(path):
    struct = uniforms_struct(path)
    assert struct, f"{path.name}: no uniforms struct"
    # one table expansion and the struct's own closing semicolon: any row written by hand adds a semicolon
    assert len(re.findall(r"\bGPU_UNIFORMS\(\w+\)", struct)) == 1 and len(struct.split(";")) == 2, (
        f"{path.name}: the uniforms struct must be GPU_UNIFORMS(...) alone, never rows written by hand: {struct}"
    )


@pytest.mark.parametrize("path", UNIFORM_READERS, ids=lambda path: path.name)
def test_generic_bodies_read_only_table_rows(path):
    read = set(re.findall(r"\bu\.(\w+)", path.read_text()))
    assert read, f"{path.name}: no uniform reads found"
    assert read <= set(uniform_rows()), f"not rows of GPU_UNIFORMS: {sorted(read - set(uniform_rows()))}"


def test_no_other_uniform_struct_in_shaders():
    """Any other Metal source declaring the buffer's struct has to join UNIFORM_STRUCTS."""
    known = {path.resolve() for path in UNIFORM_STRUCTS}
    for folder in (ROOT / "port/ios/shaders", ROOT / "tools/generic_compare"):
        for path in folder.iterdir():
            if path.suffix in (".metal", ".h", ".m") and uniforms_struct(path):
                assert path.resolve() in known, f"{path}: a uniforms struct outside the checked list"


def test_translator_shim_copies_every_header_it_compiles():
    """`translator_shim.sh` builds copies of the translators outside the tree, so a header one of them starts to
    include has to join its copy list; a missing one stopped `tools/generic_compare` from building at all."""
    shim = (ROOT / "tools/generic_compare/translator_shim.sh").read_text()
    copied = set(re.search(r"for name in (.*?); do\n\s*cp ", shim, re.S).group(1).replace("\\", " ").split())
    src = ROOT / "port/linux/src"
    pending = [name for name in copied if name.endswith(".c")]
    seen = set()
    missing = set()
    while pending:
        name = pending.pop()
        if name in seen:
            continue
        seen.add(name)
        for header in re.findall(r'^\s*#\s*include\s+"([^"/]+)"', (src / name).read_text(), re.M):
            if header == "platform.h":
                continue  # the shim writes its own
            if header not in copied:
                missing.add(f"{name} includes {header}")
            elif header not in seen:
                pending.append(header)
    assert not missing, sorted(missing)


def test_compare_cases_take_every_fixture_key_size(tmp_path):
    """The key-size class: the fixture set holds base keys and full-size keys with extended fields. The comparison's
    case list has to build from all of them: base bytes for a key without extended fields, and no case for a key
    with one, which the game never sends to the library. A size the list refused stopped the comparison before it
    drew anything."""
    import subprocess
    import sys

    sys.path.insert(0, str(ROOT / "tools"))
    sys.path.insert(0, str(ROOT / "tools/generic_compare"))
    import cases
    import shader_fixture_keys

    fixtures = shader_fixture_keys.keys()
    covered = {cases.base_key(data).hex() for data in fixtures.values() if cases.base_key(data) is not None}
    assert covered and all(len(key) == 2 * cases.KEY_SIZE for key in covered)
    assert cases.base_key(bytes(cases.KEY_SIZE) + b"\x01" + bytes(23)) is None
    assert cases.base_key(bytes(cases.KEY_SIZE + 24)) == bytes(cases.KEY_SIZE)
    out = tmp_path / "cases.txt"
    subprocess.run([sys.executable, str(ROOT / "tools/generic_compare/cases.py"), str(ROOT), str(out), "--fuzz", "0"],
                   check=True)
    listed = {line.split()[1] for line in out.read_text().splitlines() if "fixture" in line.split()[3]}
    assert listed == covered


def test_compare_tool_key_sizes_match_the_fixture_module():
    """The same class: `compare.m` restates the key's base and full sizes, and refuses to run when the full size is
    not the translator's. Both have to equal the sizes `shader_fixture_keys` holds, which its own tests tie to
    `struct nv2a_pixel_shader_key`."""
    import sys

    sys.path.insert(0, str(ROOT / "tools"))
    import shader_fixture_keys

    compare = ROOT / "tools/generic_compare/compare.m"
    sizes = {name: int(source.macro(compare, name).split()[-1]) for name in ("KEY_SIZE", "KEY_FULL_SIZE")}
    assert sizes == {"KEY_SIZE": shader_fixture_keys.KEY_SIZE, "KEY_FULL_SIZE": shader_fixture_keys.FULL_SIZE}


def _case(name, sets, status="exact", levels=0, changed=0, depth=0):
    return {"name": name, "sets": sets, "status": status, "largest_8bit_levels": levels, "pixels_differing_8bit": changed,
            "pixels_differing_depth": depth, "pixels": 16384, "largest_ulp": 65024 if status == "differs" else 0}


def test_generic_compare_verdict():
    """Bug class: the generic library draws a key differently from its translated source and the comparison still
    passes. The library makes only unlisted keys (community maps, no reference picture), so a fixture key must match
    bit for bit and any other key, in an 8-bit target, may move a channel by at most `LEVEL_BOUND` levels on at most
    `CHANGED_SHARE_BOUND` of its pixels with depth unchanged; a discard mismatch (255 levels) or a failed case always
    breaks the rule, and a large ulp distance alone does not. This checks the rule itself on made-up reports, since
    the CI job has no GPU."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("generic_compare_report", ROOT / "tools/generic_compare/report.py")
    report = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(report)
    assert (report.LEVEL_BOUND, report.CHANGED_SHARE_BOUND) == (1, 0.01)
    holds = {"cases": [_case("a", ["fixture"]), _case("b", ["list:a10"], "differs", 1, 10), _case("c", ["fuzz"], "differs")]}
    assert report.verdict(holds) == []
    broken = {"cases": [
        _case("fixture-off", ["fixture", "list:a10"], "differs"),
        _case("two-levels", ["list:a10"], "differs", 2, 1),
        _case("area", ["corpus"], "differs", 1, 200),
        _case("depth", ["corpus"], "differs", 0, 0, 1),
        _case("discard", ["corpus"], "differs", 255, 1),
        _case("failed", ["fuzz"], "translator_failed"),
        {"name": "old", "sets": ["list:b30"], "status": "differs", "largest_ulp": 1},
    ]}
    assert [name for name, _ in report.verdict(broken)] == ["fixture-off", "two-levels", "area", "depth", "discard",
                                                           "failed", "old"]
