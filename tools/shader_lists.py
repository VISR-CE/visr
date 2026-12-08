"""Merge recorded shader lists into the repository's (port/shader-lists).

The app appends the shaders and pipelines its draws made that a map's list did not have to MAP.txt in its
`debug.shader_list_record` folder (`shader-lists-missed` in its data folder; d3d8_device.c, "shader lists"), and
a run with `mac_run.py run --record-shader-lists` leaves them in runner/shader-lists in its --out folder. This adds
their lines to port/shader-lists/MAP.txt, keeping the lines already there, without duplicates, vertex shaders
first, then pixel shaders, then pipelines, each sorted. Each FOLDER is a run's --out folder or a folder of
MAP.txt files (a `shader-lists-missed` folder pulled from a device or a runner).

    python3 tools/shader_lists.py merge FOLDER [FOLDER...]
    python3 tools/shader_lists.py merge-shared PROOF_FOLDER [PROOF_FOLDER...]
    python3 tools/shader_lists.py canonicalize
    python3 tools/shader_lists.py stats

The rules are the shader record contract's (port/runtime/shader_record.h), applied by the `shader-record` tool
(port/ios/tests/shader_record_tool.c): a recorded file is read with the app's own admission rules, pixel shader
keys are written canonical, the result must be closed (every pipeline's vertex and pixel shaders in the list)
and pass the tool-side lint, and the lists are changed only if every map passes: a bad hash, an out-of-range
field or a pipeline whose dependencies are in no list exits nonzero and leaves port/shader-lists as it was. A
file harvested from a device is a delta (it holds only what the device compiled outside the warm-up): close it
first with `shader-record close` (runbooks/benchmark-results.md, "Extract and harvest").

The shared lists (shared.txt and shared-stereo.txt: the draws that do not depend on the map, warmed at launch and
with every map) are merged by `merge-shared` alone, from compile proof folders (tools/compile_proof.py --shared),
and only when those hold a run in every graphics mode, in mono and in stereo: a shared list recorded in one mode
lacks what the others draw before a map is loaded (Hardcore rebuilds a border the others do not). Once the proof
folders cover that, other folders (a device's harvest) may be given with them and their shared lines are merged too.
`merge` merges the maps' lists and leaves a shared list's new lines out, saying so.
"""
import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LISTS = ROOT / "port/shader-lists"
ORDER = {"vs": 0, "ps": 1, "pipeline": 2}


def tool():
    """the built shader-record tool (tools/data_pack.py builds it from the same sources the app admits with)"""
    try:
        import data_pack
    except ImportError:
        from tools import data_pack
    return str(data_pack.shader_record_tool())


def read_lines(path):
    """the list's entries (no comments or blanks)"""
    if not path.is_file():
        return set()
    return {" ".join(line.split()) for line in path.read_text().splitlines()
            if line.strip() and not line.startswith("#") and line.split()[0] in ORDER}


def recorded_lists(folder):
    """the MAP.txt files in a run's --out folder or in a folder of them"""
    folder = Path(folder)
    for candidate in (folder / "runner/shader-lists", folder):
        paths = sorted(candidate.glob("*.txt")) if candidate.is_dir() else []
        if paths:
            return paths
    sys.exit(f"{folder}: no recorded lists (neither runner/shader-lists/MAP.txt nor MAP.txt files)")


def run_tool(arguments, lists):
    """runs the tool into a private folder; returns it only if the tool passed every map"""
    result = subprocess.run([tool(), *arguments], capture_output=True, text=True)
    if result.returncode:
        sys.exit(f"shader_lists: {lists} left unchanged\n" + (result.stderr.strip() or result.stdout.strip()))
    return result


def install(staged, lists):
    """copies the staged maps over the lists; returns {map: (lines before, lines after)}"""
    lists.mkdir(parents=True, exist_ok=True)
    sizes = {}
    for path in sorted(staged.glob("*.txt")):
        before = read_lines(lists / path.name)
        sizes[path.stem] = (len(before), len(read_lines(path)))
        if not (lists / path.name).exists() or (lists / path.name).read_bytes() != path.read_bytes():
            shutil.copyfile(path, lists / path.name)
    return sizes


def shared_names():
    """the shared lists' file names (tools/data_pack.py, which holds them to shader_record.h's)"""
    try:
        import data_pack
    except ImportError:
        from tools import data_pack
    return data_pack.SHARED_SHADER_LISTS


def proof_cases(folder):
    """a compile proof folder's cases as (graphics mode, "mono" or "stereo", the case's folder), from the names
    tools/compile_proof.py gives them (SCENE-MODE-VARIANT) and what its variant table says the variant draws in
    (a case that draws both ways is listed once for each); a folder that is not a proof's has none"""
    try:
        import compile_proof
    except ImportError:
        from tools import compile_proof
    found = []
    for case in sorted(path for path in Path(folder).iterdir() if path.is_dir()):
        for mode in compile_proof.MODES:
            scene, separator, variant = case.name.partition(f"-{mode}-")
            if separator and scene in compile_proof.SCENES and variant in compile_proof.VARIANTS:
                found += [(mode, kind, case) for kind in compile_proof.VARIANTS[variant].draws]
    return found


def shared_coverage_missing(cases):
    """the (mode, mono or stereo) pairs no case of a recording set ran, every one of which a shared list needs"""
    try:
        import compile_proof
    except ImportError:
        from tools import compile_proof
    ran = {(mode, kind) for mode, kind, _case in cases}
    return [(mode, kind) for mode in compile_proof.MODES for kind in ("mono", "stereo") if (mode, kind) not in ran]


def merge_shared(folders, lists=LISTS):
    """adds what runs recorded under the shared lists' names, closed against the lists. The compile proof folders
    among `folders` must hold a run in every graphics mode, in mono and in stereo, or nothing is merged; any other
    folder (a device's harvest, a run's --out folder) then adds its shared lines too. Returns how many lines each
    shared list gained"""
    folders = [Path(folder) for folder in folders]
    cases = [case for folder in folders for case in proof_cases(folder)]
    missing = shared_coverage_missing(cases)
    if missing:
        sys.exit(f"shader_lists: {lists} left unchanged: the shared lists are merged from runs in every graphics "
                 f"mode, in mono and in stereo, and these have none of: "
                 + ", ".join(f"{mode} {kind}" for mode, kind in missing)
                 + " (record with tools/compile_proof.py --shared)")
    proofs = {case.parent for _mode, _kind, case in cases}
    sources = list(dict.fromkeys(case / "runner/shader-lists" for _mode, _kind, case in cases))
    sources += [recorded_lists(folder)[0].parent for folder in folders if folder not in proofs]
    with tempfile.TemporaryDirectory(prefix="visr-shader-lists-shared-") as temporary:
        deltas = []
        for index, source in enumerate(sources):
            recorded = [path for path in source.glob("*.txt") if path.name in shared_names()]
            if recorded:
                delta = Path(temporary) / f"delta{index}"
                delta.mkdir()
                for path in recorded:
                    shutil.copyfile(path, delta / path.name)
                deltas.append(delta)
        if not deltas:
            print("the shared lists: nothing recorded (no run compiled a draw the shared lists lack)")
            return {}
        closed = Path(temporary) / "closed"
        run_tool(["close", "--out", str(closed), "--base", str(lists), *map(str, deltas)], lists)
        return merge([closed], lists, shared=True)


def merge(folders, lists=LISTS, shared=False):
    """adds the folders' lines to the lists; returns how many each map gained. A shared list's new lines are left
    out, with a line saying so, unless the caller is merge_shared, which has checked the recording set: the maps'
    lists are merged either way"""
    folders = [recorded_lists(folder)[0].parent for folder in folders]
    gained = {}
    with tempfile.TemporaryDirectory(prefix="visr-shader-lists-") as temporary:
        if not shared:
            kept = []
            for index, folder in enumerate(folders):
                skipped = sorted(path.name for path in folder.glob("*.txt")
                                 if path.name in shared_names() and read_lines(path) - read_lines(lists / path.name))
                if not skipped:
                    kept.append(folder)
                    continue
                print(f"{folder}: {', '.join(skipped)} not merged here: a shared list is merged by merge-shared, with "
                      f"compile proof runs in every graphics mode, in mono and in stereo")
                maps = Path(temporary) / f"maps{index}"
                maps.mkdir()
                for path in folder.glob("*.txt"):
                    if path.name not in skipped:
                        shutil.copyfile(path, maps / path.name)
                if any(maps.iterdir()):
                    kept.append(maps)
            folders = kept
            if not folders:
                return gained
        staged = Path(temporary) / "out"
        run_tool(["merge", "--out", str(staged), str(lists), *map(str, folders)], lists)
        for name, (before, after) in install(staged, lists).items():
            gained[name] = after - before
            if name in {path.stem for folder in folders for path in folder.glob("*.txt")}:
                print(f"{name}: {after - before} lines added ({after} in all)")
    return gained


def canonicalize(lists=LISTS):
    """rewrites every list with canonical pixel shader keys; returns {map: (lines before, lines after)}"""
    with tempfile.TemporaryDirectory(prefix="visr-shader-lists-") as temporary:
        staged = Path(temporary) / "out"
        run_tool(["canonical", "--out", str(staged), str(lists)], lists)
        sizes = install(staged, lists)
    for name, (before, after) in sizes.items():
        print(f"{name}: {before} -> {after} lines")
    return sizes


def stats():
    for path in sorted(LISTS.glob("*.txt")):
        lines = read_lines(path)
        counts = {kind: sum(1 for line in lines if line.startswith(kind + " ")) for kind in ORDER}
        print(f"{path.stem}: {counts['vs']} vertex shaders, {counts['ps']} pixel shaders, "
              f"{counts['pipeline']} pipelines, {path.stat().st_size / 1024:.0f} KB")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("merge").add_argument("folders", nargs="+", type=Path)
    commands.add_parser("merge-shared").add_argument("folders", nargs="+", type=Path)
    commands.add_parser("canonicalize")
    commands.add_parser("stats")
    args = parser.parse_args()
    if args.command == "merge":
        merge(args.folders)
    elif args.command == "merge-shared":
        merge_shared(args.folders)
    elif args.command == "canonicalize":
        canonicalize()
    else:
        stats()


if __name__ == "__main__":
    main()
