"""The shader record contract (port/runtime/shader_record.h) and its tool (shader-record)

Bug classes this covers: two definitions of one layout drift apart (the struct against the table); the tool step
validates less than the gate after it (merge against check); a diagnosis from a mislabeled byte (explain); records
that depend on state outside the file (close); a reader refuses what a writer produced (round trip, reduce, a
pipeline line at each of its lengths, a feed written for the builds before ROLES); a ROLES bit that changes
meaning (the bit table pinned).
"""
import json
import random
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import pytest

import data_pack
from tools import shader_lists

sys.path.insert(0, str(Path(__file__).resolve().parent))
from probekit import cc, source as probe_source  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tools/fixtures/shader-records"
TOOL = str(data_pack.shader_record_tool())


def fnv(data):
    value = 0xcbf29ce484222325
    for byte in data:
        value = ((value ^ byte) * 0x100000001b3) & 0xffffffffffffffff
    return f"{value:016x}"


def key(count=0, **fields):
    """a 252-byte canonical key; `fields` set bytes by name (sampler_type=[...], fog_enable=1, ...)"""
    words = [0] * 57
    words[53] = count
    for base in (0, 26, 34, 45):
        for stage in range(count):
            words[base + stage] = 0x11 + stage
    body = bytearray(struct.pack("<57I", *words) + bytes(24))
    for name, value in fields.items():
        offset, size, element = ROWS[name]
        values = value if isinstance(value, list) else [value]
        for index, one in enumerate(values):
            body[offset + (index * size): offset + (index * size) + size] = one.to_bytes(size, "little")
    return bytes(body)


def ps(body):
    return f"ps {fnv(body)} {body.hex()}"


def run(*arguments, check=False):
    return subprocess.run([TOOL, *arguments], capture_output=True, text=True, check=check)


def table():
    """the key's rows as the tool prints them: {name: (offset, size, count, rule, minimum, maximum)}"""
    rows = {}
    for line in run("fields", check=True).stdout.splitlines():
        parts = line.split("\t")
        if parts[0] not in ("pipeline", "role"):
            offset, size, count, rule, minimum, maximum, name = parts
            rows[name] = (int(offset), int(size), int(count), rule, int(minimum), int(maximum))
    return rows


TABLE = table()
ROWS = {name: (row[0], row[1], row[2]) for name, row in TABLE.items()}
VS = "vs 00000000000000aa 0 0"


def pipeline(pixel, vertex="00000000000000aa.0.0", fields="0 0 0 0 15 0 1", kinds="00" * 16, alpha="0 0", roles=""):
    return f"pipeline {vertex} {pixel} {fields} {kinds} {alpha} {roles}".rstrip()


def folder_with(tmp_path, text, name="a10.txt", sub="in"):
    folder = tmp_path / sub
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text)
    return folder


# ---- the app's admission did not change ----

@pytest.fixture(scope="module")
def probes(tmp_path_factory):
    """the validator as the app had it before the contract, and as it is now, both as `probe FOLDER` commands"""
    build = tmp_path_factory.mktemp("probes")
    legacy = build / "legacy"
    cc.build([ROOT / "port/ios/tests/shader_pack_probe.c", FIXTURES / "legacy/host_shader_pack_legacy.c"], output=legacy,
             std="c11", defines=["_POSIX_C_SOURCE=200809L", "_DARWIN_C_SOURCE=1"], includes=[ROOT / "port/ios/host"],
             options=["-O1"], port_stubs=True, quiet=True)   # the fixture is frozen app code, built -w as it was
    return legacy, data_pack.shader_pack_probe()


def corpus():
    """records that set each field of each kind to its minimum, its maximum and one past each, and malformed forms.
    Every line here is a shader-lists-2 line or a malformed one of at most 13 fields; a pipeline line of 14 fields
    is shader-lists-3's (roles_corpus)."""
    cases = []
    base = key(2, fog_enable=1)

    def mutate(**fields):
        return key(2, **{"fog_enable": 1, **fields})

    for name, (offset, size, count, rule, minimum, maximum) in TABLE.items():
        for index in range(count if size == 1 else 1):
            if rule == "range":
                values = [minimum, maximum, maximum + 1, 255]
            elif rule == "compare":
                values = [0, 1, 0x1ff, 0x200, 0x207, 0x208]
            elif rule in ("free", "texmodes"):
                values = [0xffffffff] if size == 4 else [0]
            else:
                continue
            for value in values:
                if name == "combiner_state":
                    body = bytearray(base)
                    body[0:4] = value.to_bytes(4, "little")
                    cases.append((f"{name}={value}", ps(bytes(body))))
                elif size == 1 and count > 1:
                    cases.append((f"{name}[{index}]={value}", ps(mutate(**{name: [0] * index + [value] + [0] * (count - index - 1)}))))
                else:
                    cases.append((f"{name}={value}", ps(mutate(**{name: value}))))
    for size in (251, 253, 256, 264):
        cases.append((f"size {size}", ps((base + bytes(20))[:size] if size > 252 else base[:size])))
    good = ps(base).split()
    cases += [("wrong hash", f"ps {'1' * 16} {good[2]}"), ("upper hash", f"ps {good[1].upper()} {good[2]}"),
              ("upper key", f"ps {good[1]} {good[2].upper()}"), ("odd key", f"ps {good[1]} {good[2][:-1]}"),
              ("short hash", f"ps {good[1][:15]} {good[2]}"), ("extra field", f"{ps(base)} x"), ("tabs", ps(base).replace(" ", "\t")),
              ("ps alone", "ps")]
    for variant in ("0", "1", "2", "3", "01", "+1", "", "-1", "1x", "4294967296", "99999999999"):
        for mask in ("0", "e", "ffff", "10000", "FFFF", "0x1", "", "00e", "fffff", "ffffffffff"):
            cases.append((f"vs {variant} {mask}", f"vs 00000000000000aa {variant} {mask}".rstrip()))
    cases += [("vs bad hash", "vs 00000000000000a 0 0"), ("vs extra", "vs 00000000000000aa 0 0 0"), ("vs upper", "vs 00000000000000AA 0 0")]
    maxima = {"blend": 1, "source": 14, "destination": 14, "operation": 4, "write_mask": 15, "exact_borders": 15, "depth": 1}
    names = list(maxima)
    for index, name in enumerate(names):
        for value in (0, maxima[name], maxima[name] + 1, -1):
            fields = [0, 0, 0, 0, 15, 0, 1]
            fields[index] = value
            cases.append((f"pipeline {name}={value}", pipeline("{ps}", fields=" ".join(map(str, fields)))))
    for alpha in ("0 0", "14 14", "15 0", "0 15", "x 0"):
        cases.append((f"pipeline alpha {alpha}", pipeline("{ps}", alpha=alpha)))
    cases.append(("pipeline 11 fields", pipeline("{ps}", alpha="")))
    cases.append(("pipeline 12 fields", pipeline("{ps}", alpha="0")))
    for position in range(16):
        for value in ("13", "14", "00"):
            kinds = ["00"] * 16
            kinds[position] = value
            cases.append((f"pipeline kind {position}={value}", pipeline("{ps}", kinds="".join(kinds))))
    cases.append(("pipeline short kinds", pipeline("{ps}", kinds="00" * 15)))
    for vertex in ("00000000000000aa.0.0", "00000000000000aa.1.0", "00000000000000aa.1.e", "00000000000000aa.2.0",
                   "00000000000000aa.00.0", "00000000000000aa..0", "00000000000000aa.0.", "00000000000000aa.0.0.0",
                   "00000000000000a.0.0", "00000000000000aa.0.FF", "00000000000000aa.0.10000"):
        cases.append((f"pipeline vertex {vertex}", pipeline("{ps}", vertex=vertex)))
    return cases


def wrap(line, pixel_line):
    """the file holding a case: a pipeline gets the vs and ps it names, whose own validity is not under test"""
    if line.startswith("pipeline"):
        pixel_hash = pixel_line.split()[1]
        text = line.replace("{ps}", pixel_hash)
        vertex = text.split()[1].split(".")
        deps = [f"vs {vertex[0]} {vertex[1]} {vertex[2]}", pixel_line]
        return "\n".join(deps + [text]) + "\n"
    return line + "\n"


def test_the_contract_admits_and_refuses_exactly_what_the_legacy_validator_did(tmp_path, probes):
    legacy, current = probes
    pixel_line = ps(key(2, fog_enable=1))
    disagreements, refused, accepted = [], 0, 0
    for label, line in corpus():
        folder = folder_with(tmp_path, wrap(line, pixel_line), sub="case")
        verdicts = [subprocess.run([str(probe), str(folder)], capture_output=True).returncode == 0 for probe in (legacy, current)]
        if verdicts[0] != verdicts[1]:
            disagreements.append((label, verdicts))
        accepted += verdicts[0]
        refused += not verdicts[0]
        shutil.rmtree(folder)
    assert not disagreements
    assert accepted > 40 and refused > 150  # the corpus bites in both directions


ROLES_MAX = 0x1fff


def roles_corpus():
    """pipeline lines of 14 fields, and what the contract makes of each: (label, line, admitted)"""
    cases = [(f"roles {value}", pipeline("{ps}", roles=str(value)), admitted) for value, admitted in (
        (0, True), (1, True), (2, True), (3, False), (4, True), (ROLES_MAX - 1, True), (ROLES_MAX, False),
        (ROLES_MAX + 1, False), (ROLES_MAX + 2, False), (4294967295, False))]
    cases += [(f"roles bit {bit}", pipeline("{ps}", roles=str(1 << bit)), True) for bit in range(13)]
    cases += [(f"roles {text!r}", pipeline("{ps}", roles=text), False) for text in ("x", "-1", "0x4", "4294967296", "4.0")]
    cases.append(("roles with leading zeros", pipeline("{ps}", roles="004"), True))
    cases.append(("15 fields", pipeline("{ps}", roles="4 0"), False))
    return cases


def test_a_line_with_roles_is_refused_by_the_legacy_validator_and_judged_by_the_role_table(tmp_path, probes):
    """shader-lists-3 beside the pinned shader-lists-2 corpus: the builds before ROLES refuse every 14-field line,
    which is why their feeds are written without it"""
    legacy, current = probes
    pixel_line = ps(key(2, fog_enable=1))
    for label, line, admitted in roles_corpus():
        folder = folder_with(tmp_path, wrap(line, pixel_line), sub="case")
        verdicts = [subprocess.run([str(probe), str(folder)], capture_output=True).returncode == 0 for probe in (legacy, current)]
        assert verdicts == [False, admitted], label
        shutil.rmtree(folder)


def test_roles_out_of_range_name_the_field(tmp_path):
    body = key(2)
    for roles, message in ((ROLES_MAX + 1, f"roles={ROLES_MAX + 1}, allowed 0-{ROLES_MAX}"),
                           (7, "SHADER_RECORD_ROLE_TARGET=3, allowed 0-2")):
        folder = folder_with(tmp_path, "\n".join([VS, ps(body), pipeline(fnv(body), roles=str(roles)), ""]), sub=f"r{roles}")
        result = run("check", str(folder))
        assert result.returncode == 1 and f"a10.txt:3: {message}" in result.stderr


# name, first bit, width, largest value. A row here changes only with a new SHADER_RECORD_FORMAT: lists and feeds
# hold these bits as numbers.
PINNED_ROLES = [
    ("SHADER_RECORD_ROLE_TARGET", 0, 2, 2),
    ("SHADER_RECORD_ROLE_HUD", 2, 1, 1),
    ("SHADER_RECORD_ROLE_DYNAMIC_LIGHT", 3, 1, 1),
    ("SHADER_RECORD_ROLE_OBJECT_SHADOW", 4, 1, 1),
    ("SHADER_RECORD_ROLE_HDR", 5, 1, 1),
    ("SHADER_RECORD_ROLE_SCREEN_EFFECT_FIRST", 6, 1, 1),
    ("SHADER_RECORD_ROLE_SCREEN_EFFECT_LAST", 7, 1, 1),
    ("SHADER_RECORD_ROLE_LIGHTMAP_SELF_ILLUMINATION", 8, 1, 1),
    ("SHADER_RECORD_ROLE_SAMPLES_SCENE", 9, 4, 15),
]
PINNED_FORMAT = "shader-lists-3"
PINNED_MEANINGS = {
    "SHADER_RECORD_ROLE_TARGET": "the target's kind: 0 not known, 1 a plain BGRA8 target, 2 the scene's color (the back buffer in any layer, or the scene's copy); 3 is refused",
    "SHADER_RECORD_ROLE_HUD": "a HUD or UI draw",
    "SHADER_RECORD_ROLE_DYNAMIC_LIGHT": "a dynamic light's draw",
    "SHADER_RECORD_ROLE_OBJECT_SHADOW": "an object shadow's apply draw, traced or not",
    "SHADER_RECORD_ROLE_HDR": "a draw between the level's fog boundary and the HUD (the HDR phase), recorded whether HDR is on or not",
    "SHADER_RECORD_ROLE_SCREEN_EFFECT_FIRST": "the first pass of a HUD screen effect whose passes keep the scene's range (no light enhancement)",
    "SHADER_RECORD_ROLE_SCREEN_EFFECT_LAST": "the last pass of a HUD screen effect whose passes keep the scene's range (no light enhancement)",
    "SHADER_RECORD_ROLE_LIGHTMAP_SELF_ILLUMINATION": "the environment lightmap pass with self-illumination",
    "SHADER_RECORD_ROLE_SAMPLES_SCENE": "stages 0-3 sample the scene's own targets, one bit per stage from stage 0",
}


def test_the_role_bits_are_pinned_against_the_header(tmp_path):
    assert header_format("SHADER_RECORD_FORMAT") == PINNED_FORMAT
    # (the table as it compiles, which the tool prints row by row)
    printed = [line.split("\t")[1:] for line in run("fields", check=True).stdout.splitlines() if line.startswith("role\t")]
    assert [(name, int(shift), int(width), int(maximum)) for name, shift, width, maximum in printed] == PINNED_ROLES
    markdown = run("fields", "--markdown", check=True).stdout
    for name, meaning in PINNED_MEANINGS.items():
        assert f"| `{name}` | {meaning} |" in markdown, name
    assert ["pipeline", "roles", str(ROLES_MAX)] in [line.split("\t") for line in run("fields", check=True).stdout.splitlines()]
    # the constants code uses are the table's masks; the target's kinds are 0 not known, 1 a plain BGRA8 target (what
    # a fourteenth field of 1 meant in lines recorded before the format) and 2 the scene's color
    source = tmp_path / "roles.c"
    source.write_text(f'#include <stdio.h>\n#include "{ROOT / "port/runtime/shader_record.h"}"\nint main(void)\n{{\n'
                      + "".join(f'\tprintf("%d\\n", {name});\n' for name, _, _, _ in PINNED_ROLES)
                      + '\tprintf("%d %d %d %d\\n", SHADER_RECORD_ROLES_MAX, SHADER_RECORD_TARGET_UNKNOWN, SHADER_RECORD_TARGET_SCENE, '
                        'SHADER_RECORD_TARGET_BGRA8);\n'
                      + '\tprintf("%d %d\\n", SHADER_RECORD_ROLE_SAMPLES_SCENE_STAGE(0), SHADER_RECORD_ROLE_SAMPLES_SCENE_STAGE(3));\n'
                      + "\treturn 0;\n}\n")
    binary = tmp_path / "roles"
    cc.build([source], output=binary, std="c11")
    out = subprocess.run([str(binary)], capture_output=True, text=True, check=True).stdout.splitlines()
    assert out == [str(((1 << width) - 1) << shift) for _, shift, width, _ in PINNED_ROLES] + [f"{ROLES_MAX} 0 2 1", "512 4096"]


def real_files():
    files = sorted((ROOT / "port/shader-lists").glob("*.txt"))
    files += sorted(path for path in FIXTURES.rglob("*.txt"))
    return files


def has_roles(text):
    """whether any pipeline line of the text has ROLES, the fourteenth field of a line counted from its `pipeline`"""
    return any(len(line.split()) == 14 for line in text.splitlines() if line.startswith("pipeline "))


def test_the_contract_agrees_with_the_legacy_validator_on_every_real_file(tmp_path, probes):
    """a file without ROLES gets one verdict from both; a file with ROLES is one the builds before ROLES refuse as
    it stands and are asked about as their feed holds it"""
    legacy, current = probes
    with_roles = 0
    for path in real_files():
        folder = folder_with(tmp_path, path.read_text(), name="m.txt", sub="real")
        verdicts = [subprocess.run([str(probe), str(folder)], capture_output=True).returncode == 0 for probe in (legacy, current)]
        if has_roles(path.read_text()):
            with_roles += 1
            assert verdicts[0] is False, path
            feed = tmp_path / "real-feed"
            assert run("feed", "--format", "shader-lists-2", "--out", str(feed), str(folder)).returncode == (0 if verdicts[1] else 1), path
            if verdicts[1]:
                assert subprocess.run([str(legacy), str(feed)], capture_output=True).returncode == 0, path
            shutil.rmtree(feed, ignore_errors=True)
        else:
            assert verdicts[0] == verdicts[1], path
        shutil.rmtree(folder)
    assert with_roles    # the class is exercised: some bundled list holds a line with ROLES


def test_the_bundled_lists_pass_admission_and_lint():
    assert run("check", "--lint", str(ROOT / "port/shader-lists")).returncode == 0


SHARED_LIST_LINES_MAX = 200


def test_the_shared_lists_have_one_name_each_everywhere():
    """the game, the list tool and the feed writer name the same two lists: the C side has one definition
    (shader_record.h), which the game's macros and the tool's header table use, and the feed writer's names are those
    with the lists' extension"""
    header = ROOT / "port/runtime/shader_record.h"
    names = [probe_source.macro(header, name).split('"')[1]
             for name in ("SHADER_RECORD_SHARED_LIST", "SHADER_RECORD_SHARED_STEREO_LIST")]
    assert tuple(name + ".txt" for name in names) == data_pack.SHARED_SHADER_LISTS
    game = ROOT / "port/linux/src/d3d8_device.c"
    for macro, shared in (("SHADER_LIST_SHARED", "SHADER_RECORD_SHARED_LIST"),
                          ("SHADER_LIST_SHARED_STEREO", "SHADER_RECORD_SHARED_STEREO_LIST")):
        assert probe_source.macro(game, macro).split()[-1] == shared
    tool = (ROOT / "port/ios/tests/shader_record_tool.c").read_text()
    table = probe_source.block_in(tool, "shared_lists[] =")
    assert "SHADER_RECORD_SHARED_LIST" in table and "SHADER_RECORD_SHARED_STEREO_LIST" in table
    assert not [name for name in names if f'"{name}"' in probe_source.mask(tool, strings=False)]


def test_a_shared_list_holds_its_own_shaders_and_stays_small(tmp_path):
    """the lists every map's warm-up reads before its own (data_pack.SHARED_SHADER_LISTS): each is built with every
    map, so it stays short, and it is read without any map's list beside it, so it names no shader it does not
    hold. The bug class: a line moved into a shared list, leaving its shader behind in the map's"""
    found = [ROOT / "port/shader-lists" / name for name in data_pack.SHARED_SHADER_LISTS
             if (ROOT / "port/shader-lists" / name).exists()]
    assert found, "no shared list in the bundle"
    for path in found:
        entries = read_entries(path)
        assert 0 < len(entries) <= SHARED_LIST_LINES_MAX, (path.name, len(entries))
        assert any(line.startswith("pipeline ") for line in entries), path.name
        for index, line in enumerate(entries):
            if line.startswith("pipeline "):
                continue
            # (without one of its shaders the list is refused, whatever other list holds that shader)
            folder = folder_with(tmp_path, "\n".join(entries[:index] + entries[index + 1:]) + "\n", name=path.name, sub=f"{path.stem}{index}")
            result = run("check", str(folder))
            assert result.returncode == 1 and "missing dependency" in result.stderr, (path.name, line)
            shutil.rmtree(folder)


def test_the_shared_lists_are_in_the_feed_from_the_format_whose_builds_read_them(tmp_path):
    lists = {path.name: path.read_bytes() for path in (ROOT / "port/shader-lists").glob("*.txt")}
    shared = set(data_pack.SHARED_SHADER_LISTS) & set(lists)
    assert shared
    assert set(data_pack.shader_feed_files(lists, "shader-lists-2")) == set(lists) - shared
    assert set(data_pack.shader_feed_files(lists, "shader-lists-3")) == set(lists)
    assert len(lists) <= 32  # HOST_SHADER_PACK_MAX_MAPS


def test_the_bundled_lists_are_canonical_and_their_feed_for_the_builds_before_roles_is_admitted(tmp_path, probes):
    """the canonical form writes each list back byte for byte; the feed written for the builds before ROLES is one
    their validator admits, and it leaves a list without ROLES byte for byte as it was"""
    legacy, _ = probes
    lists = ROOT / "port/shader-lists"
    before = {path.name: path.read_bytes() for path in lists.glob("*.txt")}
    assert len(before) > 20
    assert run("canonical", "--out", str(tmp_path / "canonical"), str(lists)).returncode == 0
    assert run("feed", "--format", "shader-lists-2", "--out", str(tmp_path / "feed"), str(lists)).returncode == 0
    assert {path.name: path.read_bytes() for path in (tmp_path / "canonical").glob("*.txt")} == before
    assert subprocess.run([str(legacy), str(tmp_path / "feed")], capture_output=True).returncode == 0
    feed = {path.name: path.read_bytes() for path in (tmp_path / "feed").glob("*.txt")}
    assert set(feed) == set(before)
    for name, content in before.items():
        if has_roles(content.decode()):
            assert not has_roles(feed[name].decode()), name
        else:
            assert feed[name] == content, name


# ---- refusals name the field ----

def test_a_sampler_type_of_six_names_its_field_and_range(tmp_path):
    body = key(2, sampler_type=[6, 0, 0, 0])
    folder = folder_with(tmp_path, f"{ps(body)}\n")
    result = run("check", str(folder))
    assert result.returncode == 1
    assert "a10.txt:1: sampler_type[0]=6, allowed 0-5" in result.stderr


@pytest.mark.parametrize("name", [name for name, row in TABLE.items() if row[3] == "range"])
def test_every_range_row_passes_at_its_maximum_and_fails_one_past_it_by_name(tmp_path, name):
    offset, size, count, _, minimum, maximum = TABLE[name]
    for index in range(count):
        for value, passes in ((maximum, True), (maximum + 1, False)):
            body = bytearray(key(2))
            body[offset + index * size] = value
            folder = folder_with(tmp_path, f"{ps(bytes(body))}\n", sub=f"{name}{index}{value}")
            result = run("check", str(folder))
            label = f"{name}[{index}]" if count > 1 else name
            assert (result.returncode == 0) == passes, (label, value, result.stderr)
            if not passes:
                assert f"{label}={value}, allowed {minimum}-{maximum}" in result.stderr


def test_the_comparison_word_names_its_field(tmp_path):
    body = bytearray(key(2))
    body[244:248] = (1).to_bytes(4, "little")
    result = run("check", str(folder_with(tmp_path, ps(bytes(body)) + "\n")))
    assert "alpha_test_function=0x1, allowed 0 or 0x200-0x207" in result.stderr


def test_every_problem_is_reported_not_only_the_first(tmp_path):
    bad = key(2, sampler_type=[6, 0, 0, 0])
    text = "\n".join([ps(bad), "vs 00000000000000aa 2 0", pipeline("1" * 16), ""])
    result = run("check", str(folder_with(tmp_path, text)))
    assert "a10.txt:1: sampler_type[0]=6" in result.stderr
    assert "a10.txt:2: variant=2, allowed 0-1" in result.stderr
    assert "a10.txt:3: missing dependency ps 1111111111111111" in result.stderr


def test_a_lit_key_is_refused_with_the_way_out(tmp_path):
    lit = key(2) + struct.pack("<4B2I", 0, 0, 0, 0, 7, 9)
    result = run("check", str(folder_with(tmp_path, f"ps {fnv(lit)} {lit.hex()}\n")))
    assert "key_size=264, allowed 252; an extended or lit key: reduce it to its base" in result.stderr


def test_lint_refuses_what_only_tools_refuse(tmp_path):
    words = [0] * 57
    words[53] = 2
    words[5] = 99  # a stage past the combiner count holds a value: not canonical, though the app admits it
    body = struct.pack("<57I", *words) + bytes(24)
    folder = folder_with(tmp_path, ps(body) + "\n")
    assert run("check", str(folder)).returncode == 0
    refused = run("check", "--lint", str(folder))
    assert refused.returncode == 1 and "combiner_state: registers past the combiner count" in refused.stderr
    modes = bytearray(key(2))
    modes[228:232] = (19).to_bytes(4, "little")
    assert "texture_modes[0]=19, allowed 0-18" in run("check", "--lint", str(folder_with(tmp_path, ps(bytes(modes)) + "\n", sub="modes"))).stderr


# ---- explain decodes by the table's names ----

def test_explain_names_the_bytes_the_misreadings_confused(tmp_path):
    """the Apple TV report TKVZA9F8: byte 248 is fog_enable (read once as a comparison), 232-235 are sampler types
    (read once as texture modes), and the comparison word at 244 is 0"""
    out = run("explain", str(FIXTURES / "TKVZA9F8/intervals/TKVZA9F8-01/a50.txt"), "2350479156b6af5d", check=True).stdout
    assert re.search(r"alpha_test_function\s+=0 \(0x0\)\s+bytes 244-247", out)
    assert re.search(r"fog_enable\s+=1\s+byte 248", out)
    assert re.search(r"sampler_type\s+\[0\]=1 \[1\]=5 \[2\]=5 \[3\]=5\s+bytes 232-235", out)
    assert re.search(r"texture_modes\s+=33825 \(0x8421\)", out)
    assert "admitted" in out


def test_explain_a_line_decodes_each_kind():
    assert "variant=1" in run("explain", "vs 00000000000000aa 1 0", check=True).stdout
    out = run("explain", pipeline("1" * 16, fields="1 5 0 0 7 0 0"), check=True).stdout
    assert "blend=1 " in out and "source=5 " in out and "roles=0 " in out
    out = run("explain", pipeline("1" * 16, roles=str(2 | 4 | 1 << 10)), check=True).stdout
    assert "roles=1030 " in out and "SHADER_RECORD_ROLE_TARGET=2:" in out and "SHADER_RECORD_ROLE_HUD=1:" in out
    assert "SHADER_RECORD_ROLE_SAMPLES_SCENE=2:" in out and "SHADER_RECORD_ROLE_HDR" not in out


# ---- close ---------------------------------------------------------------

def read_entries(path):
    return [line for line in path.read_text().splitlines() if line and not line.startswith("#")]


def close(tmp_path, delta, bases=(), also=(), sub="out"):
    out = tmp_path / sub
    command = ["close", "--out", str(out), "--report", str(tmp_path / f"{sub}.json")]
    for base in bases:
        command += ["--base", str(base)]
    for extra in also:
        command += ["--also", str(extra)]
    result = run(*command, str(delta))
    assert result.returncode == 0, result.stderr
    return out, json.loads((tmp_path / f"{sub}.json").read_text())


def test_close_synthesizes_a_missing_vertex_shader_and_finds_a_pixel_shader_in_a_base(tmp_path):
    body = key(2, fog_enable=1)
    base = folder_with(tmp_path, f"{VS}\n{ps(body)}\n", sub="base")
    delta = folder_with(tmp_path, pipeline(fnv(body), vertex="1234567890abcdef.1.0") + "\n")
    out, report = close(tmp_path, delta, bases=[base])
    assert read_entries(out / "a10.txt") == ["vs 1234567890abcdef 1 0", ps(body),
                                              pipeline(fnv(body), vertex="1234567890abcdef.1.0")]
    assert report["unresolved_pipelines"] == 0
    assert run("check", "--lint", str(out)).returncode == 0


def test_close_finds_a_pixel_shader_in_another_maps_file_and_lists_what_it_cannot_find(tmp_path):
    body = key(3)
    other = folder_with(tmp_path, f"{ps(body)}\n", name="b30.txt", sub="cand")
    delta = folder_with(tmp_path, "\n".join([pipeline(fnv(body)), pipeline("f" * 16, vertex="00000000000000bb.0.0")]) + "\n")
    out, report = close(tmp_path, delta, also=[other])
    assert report["maps"]["a10"]["unresolved"] == [{"hash": "f" * 16, "pipelines": 1, "source": str(delta)}]
    assert [line.split()[0] for line in read_entries(out / "a10.txt")] == ["vs", "ps", "pipeline"]
    assert run("check", "--lint", str(out)).returncode == 0


def test_close_reduces_lit_records_to_their_base_and_a_pipeline_follows(tmp_path):
    base = key(2, fog_enable=1)
    lit = base + struct.pack("<4B2I", 0, 0, 3, 2, 0x1234, 0x5678)
    text = "\n".join([f"vs 00000000000000aa 2 e", f"ps {fnv(lit)} {lit.hex()}",
                      pipeline(fnv(lit), vertex="00000000000000aa.2.e"), ""])
    out, _ = close(tmp_path, folder_with(tmp_path, text))
    assert read_entries(out / "a10.txt") == ["vs 00000000000000aa 0 e", ps(base), pipeline(fnv(base), vertex="00000000000000aa.0.e")]
    assert run("check", "--lint", str(out)).returncode == 0


def test_close_looks_a_pixel_shader_up_by_its_recorded_hash_as_well_as_its_canonical_one(tmp_path):
    dirty = bytearray(key(2))
    dirty[4 * 5: 4 * 5 + 4] = (0xdead).to_bytes(4, "little")  # stage 5's register: past the count of 2
    clean = key(2)
    other = folder_with(tmp_path, f"{ps(bytes(dirty))}\n", name="b30.txt", sub="cand")
    delta = folder_with(tmp_path, pipeline(fnv(bytes(dirty))) + "\n")
    out, _ = close(tmp_path, delta, also=[other])
    assert pipeline(fnv(clean)) in read_entries(out / "a10.txt")


def test_close_of_a_closed_file_changes_nothing(tmp_path):
    for path in sorted((ROOT / "port/shader-lists").glob("*.txt"))[:3]:
        folder = folder_with(tmp_path, path.read_text(), name=path.name, sub=f"in-{path.stem}")
        out, report = close(tmp_path, folder, sub=f"out-{path.stem}")
        assert (out / path.name).read_text() == path.read_text()
        assert report["unresolved_pipelines"] == 0


REPORTS = ("5KWC86NS", "TKVZA9F8", "XYYABR5J", "Y5LF8AUP")


def intervals():
    return [path for code in REPORTS for path in sorted((FIXTURES / code / "intervals").iterdir())]


# pipelines read, distinct pipelines in the closed files (a canonical key folds recorded duplicates into one), and
# pipelines left out because their pixel shader is in no candidate file
PINNED_TOTALS = {"in": 84, "closed": 39, "unresolved": 13}


def test_close_pins_what_it_does_to_the_real_interval_files(tmp_path):
    """twenty intervals from four reports, closed against only the report's own dependency candidates; the
    totals are pinned so a change in how `close` resolves is a visible diff"""
    totals = {"in": 0, "closed": 0, "unresolved": 0}
    for index, interval in enumerate(intervals()):
        code = interval.parent.parent.name
        out, report = close(tmp_path, interval, also=[FIXTURES / code / "dependency-candidates"], sub=f"o{index}")
        for stats in report["maps"].values():
            totals["in"] += stats["pipelines_in"]
            totals["closed"] += stats["pipelines_closed"]
            totals["unresolved"] += sum(item["pipelines"] for item in stats["unresolved"])
        if out.exists():
            assert run("check", "--lint", str(out)).returncode == 0, interval
    assert len(intervals()) == 20
    assert totals == PINNED_TOTALS


# ---- merge and check give one verdict ----

MERGE_CASES = {
    "closed": (f"{VS}\n{ps(key(2))}\n{pipeline(fnv(key(2)))}\n", True),
    "bad hash": (f"ps {'1' * 16} {key(2).hex()}\n", False),
    "out of range": (f"{ps(key(2, sampler_type=[6, 0, 0, 0]))}\n", False),
    "missing dependency": (f"{VS}\n{pipeline(fnv(key(2)))}\n", False),
    "lit record": (f"ps {fnv(key(2) + bytes(12))} {(key(2) + bytes(12)).hex()}\n", False),
}


@pytest.mark.parametrize("name", MERGE_CASES)
def test_merge_and_check_agree_on_every_case(tmp_path, name):
    text, accepted = MERGE_CASES[name]
    incoming = folder_with(tmp_path, text, sub="incoming")
    checked = run("check", "--lint", str(incoming)).returncode == 0
    lists = tmp_path / "lists"
    lists.mkdir()
    try:
        shader_lists.merge([incoming], lists)
        merged = True
    except SystemExit:
        merged = False
    assert checked == accepted
    assert merged == accepted


# ---- the struct is the table ----

XGPU = (ROOT / "port/linux/src/xgpu.h").read_text()


RENDER_STATES = ["D3DRS_PS_MAX", "D3DRS_PSCOMBINERCOUNT", "D3DRS_PSALPHAINPUTS0", "D3DRS_PSALPHAOUTPUTS0",
                 "D3DRS_PSRGBINPUTS0", "D3DRS_PSRGBOUTPUTS0"]


def render_state_enum():
    """the render states the key's layout depends on, with their values from xdk_pdb.h"""
    pdb = (ROOT / "port/include/xdk/xdk_pdb.h").read_text()
    values = {name: int(re.search(r"\b" + name + r" = (\d+)", pdb)[1]) for name in RENDER_STATES}
    return "enum { " + ", ".join(f"{name} = {value}" for name, value in values.items()) + " };\n"


def struct_translation_unit(source):
    """xgpu.h's key struct and its assertions, with the render states' values from xdk_pdb.h, as a unit of its own"""
    start = source.index("struct nv2a_pixel_shader_key\n{")
    end = source.index("#define XGPU_COVERAGE_ALPHA 1")
    return (f'#include <stddef.h>\n#include <stdint.h>\n#include "gpu.h"\n#include "{ROOT / "port/runtime/shader_record.h"}"\n'
            + "typedef uint32_t DWORD; /* 4 bytes, as in the guest */\n" + render_state_enum()
            + source[start:end] + "int main(void) { return 0; }\n")


def check_compiles(tmp_path, source):
    """Raises cc.BuildError, carrying the compiler's output, when the translation unit does not compile."""
    path = tmp_path / "key.c"
    path.write_text(struct_translation_unit(source))
    cc.build([path], std="c11", includes=[ROOT / "port/linux/src"], product="syntax")


def test_the_key_struct_matches_the_table(tmp_path):
    check_compiles(tmp_path, XGPU)


@pytest.mark.parametrize("edit", [
    ("\tunsigned char coverage_alpha;\n", ""),  # a field the table lists is gone
    ("\tunsigned char fog_enable;\n", "\tunsigned char fog_enable;\n\tunsigned char spare;\n"),  # a field the table does not list
    ("\tuint32_t alpha_test_function;\n", "\tunsigned long long alpha_test_function;\n"),  # a field of another width
    ("\tDWORD texture_modes;\n", "\tDWORD texture_modes, texture_modes_too;\n"),
])
def test_a_struct_and_table_that_disagree_do_not_compile(tmp_path, edit):
    assert edit[0] in XGPU
    with pytest.raises(cc.BuildError) as failure:
        check_compiles(tmp_path, XGPU.replace(*edit, 1))
    assert "shader_record.h" in failure.value.output


def test_the_pipeline_ranges_are_asserted_against_the_gpu_enums(tmp_path):
    changed = XGPU.replace("GPU_BLEND_ONE_MINUS_CONSTANT_ALPHA == SHADER_RECORD_FACTOR_MAX", "GPU_BLEND_ONE == SHADER_RECORD_FACTOR_MAX", 1)
    assert changed != XGPU
    with pytest.raises(cc.BuildError) as failure:
        check_compiles(tmp_path, changed)
    assert "pipeline ranges" in failure.value.output


def test_xgpus_canonical_form_and_the_contracts_are_one_function(tmp_path):
    """xgpu.h writes the canonicalization out (its harnesses compile it alone); this holds it to shader_record.h's"""
    enum = render_state_enum()
    start = XGPU.index("static inline void nv2a_pixel_shader_key_canonicalize(")
    function = XGPU[start: XGPU.index("\n}\n", start) + 3]
    source = tmp_path / "canon.c"
    source.write_text(f'''#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
typedef uint32_t DWORD;
''' + f'#include "{ROOT / "port/runtime/shader_record.h"}"\n' + enum + '''
struct nv2a_pixel_shader_key { DWORD combiner_state[D3DRS_PS_MAX]; };
''' + function + '''
int main(void)
{
	srand(5);
	for (int round = 0; round < 20000; round++)
	{
		struct nv2a_pixel_shader_key a;
		uint32_t b[D3DRS_PS_MAX];
		for (int i = 0; i < D3DRS_PS_MAX; i++) a.combiner_state[i] = b[i] = (uint32_t)rand() * 2654435761u;
		if (round % 3) a.combiner_state[D3DRS_PSCOMBINERCOUNT] = b[D3DRS_PSCOMBINERCOUNT] = (uint32_t)(rand() % 12);
		nv2a_pixel_shader_key_canonicalize(&a);
		shader_record_canonicalize_combiners(b);
		if (memcmp(a.combiner_state, b, sizeof(b))) { printf("differ in round %d\\n", round); return 1; }
	}
	return 0;
}
''')
    binary = tmp_path / "canon"
    cc.build([source], output=binary, std="c11")
    assert subprocess.run([str(binary)]).returncode == 0


# ---- the generated table is in the docs ----

def test_the_docs_hold_the_generated_field_table():
    docs = (ROOT / "docs/data-packs.md").read_text()
    found = re.search(r"<!-- shader-record fields -->\n(.*?)<!-- /shader-record fields -->", docs, re.S)
    assert found, "docs/data-packs.md has no generated shader-record field table"
    assert found[1].strip() == run("fields", "--markdown", check=True).stdout.strip()


# ---- the shader feed's released-build gate ----

TAGGED = bool(data_pack.released_shader_validators())


@pytest.mark.skipif(not TAGGED, reason="no release tags in this checkout")
def test_the_gate_passes_the_bundled_lists_and_refuses_a_sampler_type_of_six_naming_the_release(tmp_path):
    """the bundled lists as the feed for those releases holds them, which is how the snapshot writer asks"""
    lists = {path.name: path.read_bytes() for path in (ROOT / "port/shader-lists").glob("*.txt")}
    feed = tmp_path / "feed"
    feed.mkdir()
    for name, content in data_pack.shader_feed_files(lists, "shader-lists-2").items():
        (feed / name).write_bytes(content)
    assert data_pack.validate_shaders_with_released_apps(feed, "shader-lists-2")[0] == "visr-v0.6.15"
    bad = folder_with(tmp_path, f"{ps(key(2, sampler_type=[6, 0, 0, 0]))}\n")
    with pytest.raises(ValueError, match="visr-v0.6.15 would refuse this shader snapshot"):
        data_pack.validate_shaders_with_released_apps(bad, "shader-lists-2")


@pytest.mark.skipif(not TAGGED, reason="no release tags in this checkout")
def test_builds_before_the_floor_refuse_a_sampler_type_of_five_and_those_from_it_on_admit_it(tmp_path, monkeypatch):
    """why the floor is 0.6.15: 0.6.12 to 0.6.14 bound the sampler type at 4 and refuse a whole snapshot"""
    five = folder_with(tmp_path, f"{ps(key(2, sampler_type=[5, 0, 0, 0]))}\n")
    assert data_pack.validate_shaders_with_released_apps(five, "shader-lists-2")[0] == "visr-v0.6.15"
    monkeypatch.setattr(data_pack, "SHADER_FEED_FLOOR_TAG", "visr-v0.6.12")
    with pytest.raises(ValueError, match=r"visr-v0\.6\.1[234] would refuse"):
        data_pack.validate_shaders_with_released_apps(five, "shader-lists-2")


# ---- which releases read which format: each release says so itself ----

def header_format(name):
    return re.search(r'"([^"]+)"', probe_source.macro("port/runtime/shader_record.h", name))[1]


def test_the_published_formats_are_the_headers():
    """a format bump that is not published, or a published format the header does not name, fails here"""
    assert data_pack.SHADER_INDEX_FORMATS == (header_format("SHADER_RECORD_FORMAT_BEFORE_ROLES"),
                                              header_format("SHADER_RECORD_FORMAT"))
    assert data_pack.SHADER_FEED_FLOOR_FORMAT == data_pack.SHADER_INDEX_FORMATS[0]
    assert data_pack.shader_feed_format("shader-lists-1") == data_pack.shader_feed_format("shader-lists-2") == "shader-lists-2"
    assert data_pack.shader_feed_format("shader-lists-3") == "shader-lists-3"
    with pytest.raises(ValueError, match="no release reads shader-lists-4"):
        data_pack.shader_feed_format("shader-lists-4")


def roles_snapshot(tmp_path):
    """a closed file with one pipeline in three roles, and the same file as the builds before ROLES take it"""
    body = key(2)
    lines = [VS, ps(body), pipeline(fnv(body)), pipeline(fnv(body), roles="4"), pipeline(fnv(body), roles="1026")]
    return folder_with(tmp_path, "\n".join(lines) + "\n", sub="roles"), [VS, ps(body), pipeline(fnv(body))]


def release_checkout(tmp_path, releases):
    """a repository whose tags are releases that each name their format the way the real ones do: the header a
    release from before port/runtime/shader_record.h has, or that one"""
    checkout = tmp_path / "releases"
    git = ["git", "-C", str(checkout), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run(["git", "init", "--quiet", str(checkout)], check=True)
    for tag, path, name, value in releases:
        subprocess.run([*git, "rm", "--quiet", "-r", "--ignore-unmatch", "port"], check=True)
        (checkout / path).parent.mkdir(parents=True, exist_ok=True)
        (checkout / path).write_text(f'#define {name} "{value}"\n')
        subprocess.run([*git, "add", "--all"], check=True)
        subprocess.run([*git, "commit", "--quiet", "--message", tag], check=True)
        subprocess.run([*git, "tag", tag], check=True)
    return checkout


def test_a_release_is_asked_for_the_format_its_own_source_names(tmp_path, monkeypatch):
    """the bug class: a table of release numbers said which format a release reads, so a release cut from an older
    line after the bump (a 0.6.x after 0.7.0) or a bump that shipped under another number was checked against the
    wrong feed"""
    old, new = ("port/ios/host/host_shader_pack.h", "HOST_SHADER_PACK_COMPATIBILITY"), ("port/runtime/shader_record.h", "SHADER_RECORD_FORMAT")
    checkout = release_checkout(tmp_path, [("visr-v0.6.15", *old, "shader-lists-2"), ("visr-v0.7.0", *new, "shader-lists-3"),
                                           ("visr-v0.6.30", *old, "shader-lists-2"), ("visr-v0.7.1", *new, "shader-lists-3")])
    monkeypatch.setattr(data_pack, "RELEASE_REPOSITORY", checkout)
    formats = {tag: data_pack.release_shader_format(tag) for tag in ("visr-v0.6.15", "visr-v0.6.30", "visr-v0.7.0", "visr-v0.7.1")}
    assert formats == {"visr-v0.6.15": "shader-lists-2", "visr-v0.6.30": "shader-lists-2",
                       "visr-v0.7.0": "shader-lists-3", "visr-v0.7.1": "shader-lists-3"}


@pytest.mark.skipif(not TAGGED, reason="no release tags in this checkout")
def test_the_releases_before_roles_refuse_them_and_admit_the_feed_written_for_them(tmp_path):
    snapshot, without = roles_snapshot(tmp_path)
    before = data_pack.released_shader_validators("shader-lists-2")
    assert before[0][0] == "visr-v0.6.15" and all(data_pack.release_shader_format(tag) == "shader-lists-2" for tag, _, _ in before)
    assert not {tag for tag, _, _ in before} & {tag for tag, _, _ in data_pack.released_shader_validators("shader-lists-3")}
    with pytest.raises(ValueError, match="visr-v0.6.15 would refuse this shader snapshot"):
        data_pack.validate_shaders_with_released_apps(snapshot, "shader-lists-2")
    files = data_pack.shader_feed_files({"a10.txt": (snapshot / "a10.txt").read_bytes()}, "shader-lists-2")
    assert read_entries(folder_with(tmp_path, files["a10.txt"].decode(), sub="written") / "a10.txt") == without
    assert data_pack.validate_shaders_with_released_apps(tmp_path / "written", "shader-lists-2")[-1] == before[-1][0]


@pytest.mark.skipif(not TAGGED, reason="no release tags in this checkout")
def test_a_format_no_tagged_release_reads_has_no_release_to_ask(tmp_path):
    snapshot, _ = roles_snapshot(tmp_path)
    if not data_pack.released_shader_validators("shader-lists-3"):
        assert data_pack.validate_shaders_with_released_apps(snapshot, "shader-lists-3") == []


def test_publishing_for_the_builds_before_roles_drops_them_and_the_current_format_keeps_them(tmp_path):
    import base64
    import data_pack_validation
    snapshot, without = roles_snapshot(tmp_path)
    seed = tmp_path / "seed"
    seed.write_bytes(bytes(range(32)))
    seed.chmod(0o600)
    published = {}
    for compatibility in ("shader-lists-2", "shader-lists-3"):
        output = tmp_path / compatibility / data_pack.shader_feed_name(compatibility)
        output.parent.mkdir()
        data_pack.main(["--kind", "shaders", "--channel", "tester", "--sequence", "1", "--compatibility", compatibility,
                        "--input", str(snapshot), "--output", str(output), "--signing-key", str(seed),
                        "--released-apps", "skip"])
        payload = base64.b64decode(json.loads(output.read_bytes())["payload"])
        assets = {path.name: path.read_bytes() for path in (output.parent / "shader-maps").iterdir()}
        files = data_pack_validation.validate_payload(payload, "shaders", compatibility, shader_assets=assets)
        published[compatibility] = [line for line in files["a10.txt"].decode().splitlines() if line and not line.startswith("#")]
    assert published["shader-lists-2"] == without
    assert published["shader-lists-3"] == read_entries(snapshot / "a10.txt")
    # a publish of one format into another format's place is refused before anything is written
    for compatibility, name in (("shader-lists-3", "shaders.json"), ("shader-lists-2", "shader-lists-3.json")):
        misplaced = tmp_path / "misplaced" / name
        misplaced.parent.mkdir(exist_ok=True)
        with pytest.raises(ValueError, match=f"a {compatibility} shader feed is published as"):
            data_pack.main(["--kind", "shaders", "--channel", "tester", "--sequence", "1", "--compatibility", compatibility,
                            "--input", str(snapshot), "--output", str(misplaced), "--signing-key", str(seed),
                            "--released-apps", "skip"])
        assert not misplaced.exists()


# ---- which feed a build fetches ----

# the URL every released build is given and reads, and the one builds get by default (tools/ios_build.py)
TODAYS_FEED = "https://feeds.visr.gg/tester/shaders.json"
GIVEN_URLS = [TODAYS_FEED, "https://feeds.visr.gg/stable/shaders.json", "https://example.com/packs/tester/shaders.json",
              "https://example.com/feed", "https://example.com/a.b/c.d.json"]
MALFORMED_URLS = ["https://example.com/", "https://example.com", "shaders.json", ""]


def client_feed_url(given, compatibility=None):
    """the app's rule (host_shader_feed_url), through the tool; None when the app would check no feed"""
    result = run("feed-url", given, *([compatibility] if compatibility else []))
    return result.stdout.strip() if result.returncode == 0 else None


def test_a_build_fetches_the_feed_of_its_own_format_and_the_tools_publish_it_there():
    """the class: a build of format N fetches a feed of format M. One rule in the client gives each format its
    URL, shader-lists-2's is today's byte for byte, no two formats share one, and the tools' rule is the same."""
    import ios_build
    assert ios_build.DATA_PACK_FEED.format(channel="tester", kind="shaders") == TODAYS_FEED
    formats = ["shader-lists-1", *data_pack.SHADER_INDEX_FORMATS]
    for given in GIVEN_URLS:
        urls = {name: client_feed_url(given, name) for name in formats}
        assert urls["shader-lists-2"] == given and urls["shader-lists-1"] == given
        assert urls["shader-lists-3"] == given.rsplit("/", 1)[0] + "/shader-lists-3.json"
        assert len({urls[name] for name in data_pack.SHADER_INDEX_FORMATS}) == len(data_pack.SHADER_INDEX_FORMATS)
        assert urls == {name: data_pack.shader_feed_url(given, name) for name in formats}
        # a build of this source asks for its own format's feed
        assert client_feed_url(given) == urls[header_format("SHADER_RECORD_FORMAT")]
    assert client_feed_url(TODAYS_FEED, "shader-lists-3") == "https://feeds.visr.gg/tester/shader-lists-3.json"
    assert [data_pack.shader_feed_name(name) for name in formats] == ["shaders.json", "shaders.json", "shader-lists-3.json"]


def test_a_url_without_a_file_or_a_name_that_is_not_plain_gives_no_feed_in_client_and_tools():
    for given in MALFORMED_URLS:
        for name in data_pack.SHADER_INDEX_FORMATS:
            assert client_feed_url(given, name) is None
            with pytest.raises(ValueError):
                data_pack.shader_feed_url(given, name)
    # one rule for a format's name in both: any plain name has a URL, and nothing else does
    for name in ("shader-lists-4", "x" * 63):
        assert client_feed_url(TODAYS_FEED, name) == data_pack.shader_feed_url(TODAYS_FEED, name) == \
            f"https://feeds.visr.gg/tester/{name}.json"
    for name in ("Shader-Lists-3", "../x", "a/b", "x" * 64):
        assert client_feed_url(TODAYS_FEED, name) is None
        with pytest.raises(ValueError):
            data_pack.shader_feed_url(TODAYS_FEED, name)
    # which formats are published is asked before a feed is written
    with pytest.raises(ValueError, match="no release reads shader-lists-4"):
        data_pack.shader_feed_format("shader-lists-4")


# ---- the tool's round trip ----

def random_key(rng):
    count = rng.randint(0, 8)
    words = [0] * 57
    words[53] = count | (rng.getrandbits(24) << 8)
    for base in (0, 26, 34, 45):
        for stage in range(count):
            words[base + stage] = rng.getrandbits(32)
    modes = sum(rng.randint(0, 18) << (5 * i) for i in range(4))
    tail = bytes(rng.randint(0, hi) for hi in (5, 5, 5, 5, 1, 1, 1, 1, 15, 15, 15, 15))
    compare = rng.choice([0, 0x200, 0x204, 0x207]).to_bytes(4, "little")
    rest = bytes([rng.randint(0, 1), rng.randint(0, 3), rng.randint(0, 1), rng.randint(0, 3)])
    return struct.pack("<57I", *words) + struct.pack("<I", modes) + tail + compare + rest


def random_roles(rng):
    """a legal ROLES value: any bits with a target kind of 0-2; 0 is written as no field"""
    return (rng.getrandbits(11) << 2) | rng.randint(0, 2)


def random_pipeline(rng, body, roles=None):
    """a pipeline line of 13 fields, or 14 when it has ROLES"""
    roles = random_roles(rng) if roles is None else roles
    return pipeline(fnv(body), fields=" ".join(str(rng.randint(0, hi)) for hi in (1, 14, 14, 4, 15, 15, 1)),
                    kinds="".join(f"{rng.randint(0, 19):02x}" for _ in range(16)),
                    alpha=f"{rng.randint(0, 14)} {rng.randint(0, 14)}", roles=str(roles) if roles else "")


def test_records_written_in_range_round_trip_through_check_canonical_and_close(tmp_path):
    rng = random.Random(7)
    keys = [random_key(rng) for _ in range(60)]
    lines = [VS] + [ps(body) for body in keys]
    lines += [random_pipeline(rng, body, roles=0) for body in keys[:20]] + [random_pipeline(rng, body) for body in keys[20:]]
    assert {len(line.split()) for line in lines if line.startswith("pipeline")} == {13, 14}
    folder = folder_with(tmp_path, "\n".join(lines) + "\n")
    assert run("check", "--lint", str(folder)).returncode == 0
    canonical = tmp_path / "canonical"
    assert run("canonical", "--out", str(canonical), str(folder)).returncode == 0
    out, report = close(tmp_path, canonical)
    assert report["unresolved_pipelines"] == 0
    assert run("check", "--lint", str(out)).returncode == 0
    assert sorted(read_entries(out / "a10.txt")) == sorted(read_entries(canonical / "a10.txt"))


def test_a_pipeline_line_of_each_length_is_read_and_written_back_in_one_form(tmp_path):
    """11 fields (before the alpha factors), 13, and 14 (ROLES): what the tool writes for each is what it reads
    back unchanged, a ROLES of 0 is never written, and every line written is one the app admits"""
    body = key(2)
    eleven = pipeline(fnv(body), fields="1 4 5 0 15 0 1", alpha="")
    cases = [(eleven, pipeline(fnv(body), fields="1 4 5 0 15 0 1", alpha="4 5")),
             (pipeline(fnv(body), alpha="2 3"), pipeline(fnv(body), alpha="2 3")),
             (pipeline(fnv(body), alpha="6 7", roles="0"), pipeline(fnv(body), alpha="6 7")),
             (pipeline(fnv(body), alpha="8 9", roles="0042"), pipeline(fnv(body), alpha="8 9", roles="42")),
             (pipeline(fnv(body), alpha="8 9", roles=str(ROLES_MAX - 1)), pipeline(fnv(body), alpha="8 9", roles=str(ROLES_MAX - 1)))]
    assert [len(read.split()) for read, _ in cases] == [11, 13, 14, 14, 14]
    folder = folder_with(tmp_path, "\n".join([VS, ps(body)] + [read for read, _ in cases]) + "\n")
    first, second = tmp_path / "first", tmp_path / "second"
    assert run("canonical", "--out", str(first), str(folder)).returncode == 0
    written = [line for line in read_entries(first / "a10.txt") if line.startswith("pipeline")]
    assert sorted(written) == sorted(expected for _, expected in cases)
    assert run("canonical", "--out", str(second), str(first)).returncode == 0
    assert (second / "a10.txt").read_bytes() == (first / "a10.txt").read_bytes()
    assert run("check", "--lint", str(first)).returncode == 0
    assert subprocess.run([str(data_pack.shader_pack_probe()), str(first)], capture_output=True).returncode == 0


def test_pipelines_that_differ_only_in_roles_are_all_kept(tmp_path):
    """one pipeline drawn in two roles is two records, through canonical, close and merge, in one order"""
    body = key(2)
    three = [pipeline(fnv(body)), pipeline(fnv(body), roles="1030"), pipeline(fnv(body), roles="4")]
    folder = folder_with(tmp_path, "\n".join([VS, ps(body), three[1], three[2], three[0], three[1]]) + "\n")
    assert run("canonical", "--out", str(tmp_path / "canonical"), str(folder)).returncode == 0
    out, report = close(tmp_path, folder)
    lists = tmp_path / "lists"
    lists.mkdir()
    shader_lists.merge([folder], lists)
    for written in (tmp_path / "canonical", out, lists):
        assert read_entries(written / "a10.txt") == [VS, ps(body), *three]
    assert report["maps"]["a10"]["pipelines_closed"] == 3


def test_the_feed_for_the_builds_before_roles_is_one_their_validator_admits(tmp_path, probes):
    """the old-feed writer: ROLES dropped from every pipeline, then sorted and deduplicated; the validator from
    before the contract holds the shader-lists-2 rules"""
    legacy, current = probes
    rng = random.Random(13)
    keys = [random_key(rng) for _ in range(30)]
    pipelines = [random_pipeline(rng, body) for body in keys]
    pipelines += [" ".join(line.split()[:13] + [str(random_roles(rng) or 4)]) for line in pipelines]  # the same, in another role
    folder = folder_with(tmp_path, "\n".join([VS] + [ps(body) for body in keys] + pipelines) + "\n")
    canonical = tmp_path / "canonical"
    assert run("canonical", "--out", str(canonical), str(folder)).returncode == 0
    assert subprocess.run([str(current), str(canonical)], capture_output=True).returncode == 0
    assert subprocess.run([str(legacy), str(canonical)], capture_output=True).returncode != 0
    feed = tmp_path / "feed"
    assert run("feed", "--format", "shader-lists-2", "--out", str(feed), str(canonical)).returncode == 0
    assert subprocess.run([str(legacy), str(feed)], capture_output=True).returncode == 0
    written = read_entries(feed / "a10.txt")
    expected = sorted({" ".join(line.split()[:13]) for line in pipelines})
    assert [line for line in written if line.startswith("pipeline")] == expected and len(expected) == 30
    assert [line for line in written if not line.startswith("pipeline")] == \
        [line for line in read_entries(canonical / "a10.txt") if not line.startswith("pipeline")]
    # the same snapshot in its own format is the same bytes
    same = tmp_path / "same"
    assert run("feed", "--format", "shader-lists-3", "--out", str(same), str(canonical)).returncode == 0
    assert (same / "a10.txt").read_bytes() == (canonical / "a10.txt").read_bytes()


def test_a_feed_file_without_roles_keeps_its_bytes_and_a_refused_one_writes_nothing(tmp_path):
    body = key(2)
    text = f"# a note\n\n{VS}\n{ps(body)}\n{pipeline(fnv(body), alpha='')}\n"
    folder = folder_with(tmp_path, text)
    assert run("feed", "--format", "shader-lists-2", "--out", str(tmp_path / "out"), str(folder)).returncode == 0
    assert (tmp_path / "out/a10.txt").read_text() == text
    unknown = run("feed", "--format", "shader-lists-4", "--out", str(tmp_path / "unknown"), str(folder))
    assert unknown.returncode == 1 and "not shader-lists-4" in unknown.stderr and not (tmp_path / "unknown").exists()
    (folder / "b30.txt").write_text(pipeline(fnv(body), roles="3") + "\n")
    refused = run("feed", "--format", "shader-lists-2", "--out", str(tmp_path / "refused"), str(folder))
    assert refused.returncode == 1 and "SHADER_RECORD_ROLE_TARGET=3" in refused.stderr and not (tmp_path / "refused").exists()


def test_whatever_close_reduces_a_lit_key_to_passes_the_validator(tmp_path):
    rng = random.Random(11)
    lits = []
    for _ in range(30):
        base = random_key(rng)
        lits.append(base + bytes([rng.randint(0, 1), rng.randint(0, 5), rng.randint(0, 3), rng.randint(0, 8)])
                    + struct.pack("<2I", rng.getrandbits(32) | 1, rng.getrandbits(32)))
    text = "\n".join([f"vs 00000000000000aa {variant} {'e' if variant % 2 == 0 else '0'}" for variant in (0, 1, 2, 3)]
                     + [f"ps {fnv(lit)} {lit.hex()}" for lit in lits]
                     + [pipeline(fnv(lit), vertex=f"00000000000000aa.{index % 4}.{'e' if index % 2 == 0 else '0'}")
                        for index, lit in enumerate(lits)]) + "\n"
    out, report = close(tmp_path, folder_with(tmp_path, text))
    assert report["unresolved_pipelines"] == 0
    assert run("check", "--lint", str(out)).returncode == 0
    assert all(len(line.split()[2]) == 504 for line in read_entries(out / "a10.txt") if line.startswith("ps "))


def test_ps_records_that_fold_to_one_key_keep_every_pipeline_closed(tmp_path):
    """two non-canonical keys with one canonical form: both recorded hashes must reach the one shader"""
    words = [0] * 57
    words[53] = 2
    one, two = bytearray(struct.pack("<57I", *words) + bytes(24)), bytearray(struct.pack("<57I", *words) + bytes(24))
    one[4 * 5:4 * 5 + 4] = (1).to_bytes(4, "little")
    two[4 * 5:4 * 5 + 4] = (2).to_bytes(4, "little")
    text = "\n".join([VS, ps(bytes(one)), ps(bytes(two)), pipeline(fnv(bytes(one))),
                      pipeline(fnv(bytes(two)), fields="1 4 5 0 15 0 1")]) + "\n"
    delta = folder_with(tmp_path, text)
    out, report = close(tmp_path, delta)
    assert report["unresolved_pipelines"] == 0
    assert len([line for line in read_entries(out / "a10.txt") if line.startswith("pipeline")]) == 2
    assert run("canonical", "--out", str(tmp_path / "canon"), str(delta)).returncode == 0


def test_close_refuses_a_ps_whose_key_does_not_hash_to_its_name(tmp_path):
    delta = folder_with(tmp_path, f"ps {'0' * 8}deadbeef {key(2).hex()}\n{pipeline('0' * 8 + 'deadbeef')}\n")
    result = run("close", "--out", str(tmp_path / "o"), str(delta))
    assert result.returncode == 1 and "the key hashes to another value" in result.stderr


def test_a_new_field_is_a_change_to_the_table_alone():
    """No code outside the field tables names a key or pipeline field, or its offset: lint, parse, format,
    admit, canonicalize and explain all walk the tables, so a field added to them needs no other edit."""
    header = (ROOT / "port/runtime/shader_record.h").read_text()
    names = set(re.findall(r"^\tX\((\w+),", header, re.M))
    assert {"blend", "alpha_destination", "combiner_state", "texture_modes", "sampler_type"} <= names
    offsets = set(re.findall(r"^\tX\(\w+, (\d{3}),", header, re.M))
    for path in ("port/runtime/shader_record.c", "port/runtime/shader_record_close.c",
                 "port/ios/tests/shader_record_tool.c"):
        text = re.sub(r'/\*.*?\*/|//[^\n]*', "", (ROOT / path).read_text(), flags=re.S)
        text = re.sub(r"#define ROW.*?\n(?:\t[^\n]*\n)*", "", text)
        for name in names:
            assert not re.search(rf'"{name}"|\br->{name}\b', text), f"{path} names the field {name}"
        for offset in offsets:
            assert not re.search(rf"\[{offset}\]|key\W[^;\n]*\b{offset}\b", text), f"{path} hard-codes the offset {offset}"


def test_pipeline_table_layout_the_parser_relies_on():
    """required fields first; the line is 4 + required (+ the optional ones) fields wide"""
    fields = run("fields", check=True).stdout.splitlines()
    pipeline = [line.split("\t") for line in fields if line.startswith("pipeline\t")]
    assert [row[1] for row in pipeline][:7] == ["blend", "source", "destination", "operation", "write_mask",
                                               "exact_borders", "depth"]
    assert [row[1] for row in pipeline].index("attribute_kinds") == 7


@pytest.mark.skipif(not TAGGED, reason="no release tags in this checkout")
def test_every_release_before_the_shared_lists_admits_a_feed_that_carries_one(tmp_path):
    """a feed for those releases leaves the shared lists out; if one ever carried them, every such release would
    still admit it, since each judges a file by itself and never asks for the name"""
    lists = ROOT / "port/shader-lists"
    feed = tmp_path / "feed"
    assert run("feed", "--format", "shader-lists-2", "--out", str(feed), str(lists)).returncode == 0
    assert set(data_pack.SHARED_SHADER_LISTS) & {path.name for path in feed.glob("*.txt")}
    admitted = data_pack.validate_shaders_with_released_apps(feed, "shader-lists-2")
    assert admitted and admitted[0] == "visr-v0.6.15"
