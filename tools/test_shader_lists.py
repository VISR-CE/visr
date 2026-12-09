"""tools/shader_lists.py: merging recorded shader lists into port/shader-lists"""
import struct

import pytest

from tools import shader_lists


def fnv(data):
    value = 0xcbf29ce484222325
    for byte in data:
        value = ((value ^ byte) * 0x100000001b3) & 0xffffffffffffffff
    return f"{value:016x}"


def key_hex(count=0, junk=0, fog=0):
    """a 252-byte pixel key: `count` combiner stages, `junk` in every register of the stages from `count` on, and the
    fog_enable byte"""
    words = [0] * 57
    words[53] = count
    for base in (0, 26, 34, 45):
        for stage in range(8):
            words[base + stage] = 0x11 + stage if stage < count else junk
    body = struct.pack("<57I", *words) + bytes(24)
    return (body[:248] + bytes([fog]) + body[249:]).hex()


def ps_line(key=None):
    key = key or key_hex()
    return f"ps {fnv(bytes.fromhex(key))} {key}"


PS_HASH = ps_line().split()[1]
VS = "vs 00000000000000aa 0 0"
PS = ps_line()
PIPELINE = f"pipeline 00000000000000aa.0.0 {PS_HASH} 0 0 0 0 15 0 1 " + "00" * 16 + " 0 0"
# the same pipeline before lines carried the separate alpha factors
OLD_PIPELINE = f"pipeline 00000000000000aa.0.0 {PS_HASH} 0 0 0 0 15 0 1 " + "00" * 16
# a blended pipeline's line without alpha factors, and the same one with them (alpha as color)
OLD_BLENDED = f"pipeline 00000000000000aa.0.0 {PS_HASH} 1 4 5 0 15 0 1 " + "00" * 16
BLENDED = OLD_BLENDED + " 4 5"
# the stereo HUD layer's twin of it: color as before, alpha by ZERO and the destination's factor
HUD_LAYER = OLD_BLENDED + " 0 5"
CLOSED = [VS, PS, PIPELINE]


def entries(path):
    return [line for line in path.read_text().splitlines() if line and not line.startswith("#")]


def test_a_run_folder_adds_its_lines_in_kind_order(tmp_path):
    lists = tmp_path / "lists"
    recorded = tmp_path / "run/runner/shader-lists"
    recorded.mkdir(parents=True)
    (recorded / "a10.txt").write_text(f"{PIPELINE}\n{PS}\n{VS}\n")
    shader_lists.merge([tmp_path / "run"], lists)
    assert entries(lists / "a10.txt") == [VS, PS, PIPELINE]
    assert (lists / "a10.txt").read_text().startswith("# a10: ")


def test_a_folder_of_map_files_merges_as_it_is(tmp_path):
    """the app's shader-lists-missed folder, pulled from a device or a runner"""
    lists = tmp_path / "lists"
    missed = tmp_path / "shader-lists-missed"
    missed.mkdir()
    (missed / "b30.txt").write_text(f"{VS}\n")
    shader_lists.merge([missed], lists)
    assert entries(lists / "b30.txt") == [VS]


def test_lines_already_listed_or_repeated_are_not_added_again(tmp_path):
    lists = tmp_path / "lists"
    lists.mkdir()
    (lists / "a10.txt").write_text(f"# header\n{VS}\n")
    first, second = tmp_path / "one", tmp_path / "two"
    for folder in (first, second):
        folder.mkdir()
        (folder / "a10.txt").write_text(f"{VS}\n{PS}\n{PS}\n")
    added = shader_lists.merge([first, second], lists)
    assert entries(lists / "a10.txt") == [VS, PS]
    assert added == {"a10": 1}


def test_comments_and_blanks_are_dropped_but_an_unknown_kind_is_refused(tmp_path):
    lists = tmp_path / "lists"
    missed = tmp_path / "missed"
    missed.mkdir()
    (missed / "c40.txt").write_text(f"# comment\n\n  \n{PS}  \n")
    shader_lists.merge([missed], lists)
    assert entries(lists / "c40.txt") == [PS]
    (missed / "c40.txt").write_text(f"bogus 1 2 3\n{PS}\n")
    with pytest.raises(SystemExit) as refused:
        shader_lists.merge([missed], lists)
    assert "kind: not vs, ps or pipeline" in str(refused.value)


def test_a_folder_with_no_lists_is_an_error(tmp_path):
    try:
        shader_lists.merge([tmp_path], tmp_path / "lists")
    except SystemExit as error:
        assert "no recorded lists" in str(error)
    else:
        raise AssertionError("merge accepted a folder with no lists")


def test_an_old_pipeline_line_reads_as_blending_alpha_as_color(tmp_path):
    """lines from before the alpha factors stay valid and merge with their new form"""
    lists = tmp_path / "lists"
    lists.mkdir()
    (lists / "a10.txt").write_text(f"# header\n{VS}\n{PS}\n{OLD_PIPELINE}\n{OLD_BLENDED}\n")
    recorded = tmp_path / "missed"
    recorded.mkdir()
    (recorded / "a10.txt").write_text(f"{PIPELINE}\n{BLENDED}\n{HUD_LAYER}\n")
    added = shader_lists.merge([recorded], lists)
    assert added == {"a10": 1}
    assert sorted(entries(lists / "a10.txt")) == sorted([VS, PS, PIPELINE, BLENDED, HUD_LAYER])


def test_the_hud_layer_pipeline_is_not_its_mono_twin(tmp_path):
    lists = tmp_path / "lists"
    missed = tmp_path / "missed"
    missed.mkdir()
    (missed / "b30.txt").write_text(f"{VS}\n{PS}\n{BLENDED}\n{HUD_LAYER}\n")
    shader_lists.merge([missed], lists)
    assert len([line for line in entries(lists / "b30.txt") if line.startswith("pipeline")]) == 2


def test_a_ps_key_is_canonical_and_its_pipelines_follow_its_hash(tmp_path):
    clean, dirty = key_hex(2, 0), key_hex(2, 0xdead)
    pipeline = "pipeline 00000000000000aa.0.0 {} 0 0 0 0 15 0 1 " + "00" * 16 + " 0 0"
    missed = tmp_path / "missed"
    missed.mkdir()
    (missed / "a10.txt").write_text("\n".join([VS, ps_line(dirty), pipeline.format(fnv(bytes.fromhex(dirty)))]) + "\n")
    shader_lists.merge([missed], tmp_path / "lists")
    assert entries(tmp_path / "lists/a10.txt") == [VS, ps_line(clean), pipeline.format(fnv(bytes.fromhex(clean)))]


def test_two_keys_that_differ_only_past_the_combiner_count_are_one_shader(tmp_path):
    missed = tmp_path / "missed"
    missed.mkdir()
    (missed / "a10.txt").write_text(f"{ps_line(key_hex(2, 0xdead))}\n{ps_line(key_hex(2, 0xbeef))}\n")
    shader_lists.merge([missed], tmp_path / "lists")
    assert len(entries(tmp_path / "lists/a10.txt")) == 1


def test_stages_below_the_combiner_count_are_kept(tmp_path):
    missed = tmp_path / "missed"
    missed.mkdir()
    full = ps_line(key_hex(8, 0xdead))
    (missed / "a10.txt").write_text(full + "\n")
    shader_lists.merge([missed], tmp_path / "lists")
    assert entries(tmp_path / "lists/a10.txt") == [full]


REFUSED = {
    "a bad hash": (f"ps 1111111111111111 {key_hex()}\n", "hash"),
    "an out-of-range field": (ps_line(key_hex()[:464] + "06" + key_hex()[466:]) + "\n", "sampler_type[0]=6, allowed 0-5"),
    "a pipeline with no pixel shader anywhere": (f"{VS}\n{PIPELINE}\n", "unresolved pipeline"),
}


@pytest.mark.parametrize("name", REFUSED)
def test_a_bad_file_exits_nonzero_and_leaves_the_lists_as_they_were(tmp_path, name):
    lists = tmp_path / "lists"
    lists.mkdir()
    (lists / "a10.txt").write_text("# header\n" + "\n".join(CLOSED) + "\n")
    (lists / "b30.txt").write_text(f"# header\n{VS}\n")
    before = {path.name: path.read_bytes() for path in lists.iterdir()}
    missed = tmp_path / "missed"
    missed.mkdir()
    (missed / "b30.txt").write_text(REFUSED[name][0])
    (missed / "c20.txt").write_text(f"{PS}\n")
    with pytest.raises(SystemExit) as refused:
        shader_lists.merge([missed], lists)
    assert REFUSED[name][1] in str(refused.value)
    assert {path.name: path.read_bytes() for path in lists.iterdir()} == before


def test_a_pipeline_is_closed_by_the_list_it_joins(tmp_path):
    lists = tmp_path / "lists"
    lists.mkdir()
    (lists / "a10.txt").write_text("# header\n" + f"{PS}\n")
    missed = tmp_path / "missed"
    missed.mkdir()
    (missed / "a10.txt").write_text(f"{PIPELINE}\n")
    shader_lists.merge([missed], lists)
    assert entries(lists / "a10.txt") == CLOSED


def test_canonicalize_rewrites_a_noncanonical_list_and_is_a_no_op_after(tmp_path):
    lists = tmp_path / "lists"
    lists.mkdir()
    (lists / "a10.txt").write_text("# header\n" + f"{ps_line(key_hex(2, 0xdead))}\n")
    assert shader_lists.canonicalize(lists) == {"a10": (1, 1)}
    first = (lists / "a10.txt").read_bytes()
    assert entries(lists / "a10.txt") == [ps_line(key_hex(2, 0))]
    shader_lists.canonicalize(lists)
    assert (lists / "a10.txt").read_bytes() == first


def test_the_bundled_lists_are_a_canonical_no_op():
    before = {path.name: path.read_bytes() for path in shader_lists.LISTS.glob("*.txt")}
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as temporary:
        staged = Path(temporary) / "out"
        shader_lists.run_tool(["canonical", "--out", str(staged), str(shader_lists.LISTS)], shader_lists.LISTS)
        assert {path.name: path.read_bytes() for path in staged.glob("*.txt")} == before


# ---- the shared lists: merged only from a recording in every graphics mode, in mono and in stereo ----

def shared_proof(folder, cases, text=None):
    """a compile proof folder: a case folder for each (scene, mode, variant), each with a recorded shared.txt"""
    for scene, mode, variant in cases:
        recorded = folder / f"{scene}-{mode}-{variant}" / "runner/shader-lists"
        recorded.mkdir(parents=True)
        (recorded / "shared.txt").write_text(text or f"{PIPELINE}\n{PS}\n{VS}\n")
    return folder


EVERY_MODE = [("menu", mode, variant) for mode in ("hardcore", "classic", "enhanced") for variant in ("base", "stereo")]


def test_the_shared_lists_merge_from_a_recording_of_every_mode_in_mono_and_stereo(tmp_path):
    lists = tmp_path / "lists"
    gained = shader_lists.merge_shared([shared_proof(tmp_path / "proof", EVERY_MODE)], lists)
    assert gained == {"shared": 3}
    assert entries(lists / "shared.txt") == [VS, PS, PIPELINE]
    assert (lists / "shared.txt").read_text().startswith("# shared: ")


@pytest.mark.parametrize("left_out", EVERY_MODE)
def test_a_recording_without_one_mode_or_one_of_mono_and_stereo_is_refused_by_name(tmp_path, left_out):
    """the bug class: a shared list recorded in one mode. Its first recording was Enhanced in stereo, and Hardcore
    then compiled a draw before any map that the list lacked"""
    lists = tmp_path / "lists"
    proof = shared_proof(tmp_path / "proof", [case for case in EVERY_MODE if case != left_out])
    kind = "mono" if left_out[2] == "base" else "stereo"
    with pytest.raises(SystemExit) as refused:
        shader_lists.merge_shared([proof], lists)
    assert f"{left_out[1]} {kind}" in str(refused.value) and "left unchanged" in str(refused.value)
    assert not lists.exists()


def test_a_recording_set_may_span_proof_folders_and_a_headset_run_is_stereo(tmp_path):
    lists = tmp_path / "lists"
    mono = shared_proof(tmp_path / "mac", [case for case in EVERY_MODE if case[2] == "base"])
    head = shared_proof(tmp_path / "headset", [("a10", mode, "head") for mode in ("hardcore", "classic", "enhanced")])
    assert shader_lists.merge_shared([mono, head], lists) == {"shared": 3}
    # (and the folders of a level's scene with a name of its own parts are read: a30-idle)
    assert [(mode, kind) for mode, kind, _case in
            shader_lists.proof_cases(shared_proof(tmp_path / "idle", [("a30-idle", "classic", "head-late")]))] == [("classic", "stereo")]


def test_a_variant_says_what_it_draws_in_and_the_merge_reads_that(tmp_path):
    """the class: coverage guessed from a setting's name. The headset's shipped path has no display.stereo setting
    (VR is entered in play), and was counted as mono alone. Each variant says what its frames are drawn in"""
    from tools import compile_proof
    for name, variant in compile_proof.VARIANTS.items():
        assert variant.draws in (compile_proof.MONO, compile_proof.STEREO, compile_proof.BOTH), name
    # (a variant with a display.stereo setting draws in stereo, whatever else it says)
    for name, variant in compile_proof.VARIANTS.items():
        if any(setting.startswith("display.stereo=") for setting in variant.settings):
            assert variant.draws == compile_proof.STEREO, name
    entered = shared_proof(tmp_path / "entered", [("a10", mode, "head-entered") for mode in compile_proof.MODES])
    cases = shader_lists.proof_cases(entered)
    assert sorted({(mode, kind) for mode, kind, _case in cases}) == sorted(
        (mode, kind) for mode in compile_proof.MODES for kind in ("mono", "stereo"))
    # so a run of it in every mode is a whole recording set, and each case's lists are read once
    assert shader_lists.shared_coverage_missing(cases) == []
    assert shader_lists.merge_shared([entered], tmp_path / "lists") == {"shared": 3}


def test_head_left_is_not_measured_unless_vr_opens_before_the_maps_list():
    from tools import compile_proof
    late = "shader list shared: x\nshader list a10: x\nstereo: entered VR: y\n"
    early = "shader list shared: x\nstereo: entered VR: y\nshader list a10: x\n"
    assert compile_proof.ordering_problem("head-left", late).startswith("NOT MEASURED")
    assert compile_proof.ordering_problem("head-left", "") is not None
    assert compile_proof.ordering_problem("head-left", early) is None
    assert compile_proof.ordering_problem("head-entered", late) is None


def test_the_plain_merge_leaves_a_shared_lists_new_lines_out_and_merges_the_maps(tmp_path, capsys):
    """the way around the check: a run's folder merged by hand. The maps' lists are merged, the shared list's new
    lines are not, and the merge says so; a shared list already holding the lines is no change"""
    lists = tmp_path / "lists"
    recorded = tmp_path / "run/runner/shader-lists"
    recorded.mkdir(parents=True)
    (recorded / "shared.txt").write_text(f"{PIPELINE}\n{PS}\n{VS}\n")
    (recorded / "a10.txt").write_text(f"{PIPELINE}\n{PS}\n{VS}\n")
    assert shader_lists.merge([tmp_path / "run"], lists) == {"a10": 3}
    assert "shared.txt not merged here" in capsys.readouterr().out
    assert entries(lists / "a10.txt") == [VS, PS, PIPELINE] and not (lists / "shared.txt").exists()
    # (a folder that holds a shared list alone merges nothing, and is not an error)
    alone = tmp_path / "alone"
    alone.mkdir()
    (alone / "shared.txt").write_text(f"{PIPELINE}\n{PS}\n{VS}\n")
    assert shader_lists.merge([alone], lists) == {}
    shader_lists.merge_shared([shared_proof(tmp_path / "proof", EVERY_MODE)], lists)
    capsys.readouterr()
    assert shader_lists.merge([tmp_path / "run"], lists).get("shared", 0) == 0
    assert "not merged here" not in capsys.readouterr().out


def test_a_harvest_folder_adds_to_a_shared_list_only_beside_a_full_recording(tmp_path):
    """a device's harvest (a folder of MAP.txt files) is no proof folder: its shared lines are merged once the
    proof folders given with it hold every mode in mono and in stereo, and never by themselves"""
    lists = tmp_path / "lists"
    harvest = tmp_path / "harvest"
    harvest.mkdir()
    (harvest / "shared.txt").write_text(f"{PIPELINE}\n{PS}\n{VS}\n")
    with pytest.raises(SystemExit) as refused:
        shader_lists.merge_shared([harvest], lists)
    assert "hardcore mono" in str(refused.value) and not lists.exists()
    proof = shared_proof(tmp_path / "proof", EVERY_MODE, text="# nothing recorded\n")
    assert shader_lists.merge_shared([proof, harvest], lists) == {"shared": 3}
    assert entries(lists / "shared.txt") == [VS, PS, PIPELINE]


def test_the_proofs_shared_recording_set_covers_what_the_merge_asks_for(tmp_path):
    """tools/compile_proof.py --shared runs every mode in these variants: the set the merge accepts, on a Mac alone"""
    from tools import compile_proof
    cases = shader_lists.proof_cases(shared_proof(tmp_path / "proof", [("menu", mode, variant) for mode in compile_proof.MODES
                                                                         for variant in compile_proof.SHARED_VARIANTS]))
    assert shader_lists.shared_coverage_missing(cases) == []
