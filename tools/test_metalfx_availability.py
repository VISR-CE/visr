"""Every use of MetalFX sits under an availability clause that names the release the SDK introduces it in.

Bug class: an availability guard older than the SDK's, or none. The tvOS SDK introduces every MetalFX class in
tvOS 27.1, so a guard of tvOS 16.0 (or no guard) lets the code message a class that is missing on an older Apple TV,
and the tvOS build warns (`-Wunguarded-availability-new`). Every Objective-C file of the Apple apps is read: each line
that names a MetalFX class must be inside a guarded block, an annotated function or an annotated declaration, and
each of those clauses must name tvOS 27.1 or later. Below that release the request for MetalFX is dropped out loud.
"""
from itertools import accumulate
from pathlib import Path
import re

from probekit import source

ROOT = Path(__file__).resolve().parents[1]
FOLDERS = ("port/ios/host", "port/macos")

# the first tvOS release with MetalFX (MetalFX.framework's headers: API_AVAILABLE(..., tvos(27.1)))
TVOS_MINIMUM = (27, 1)
# a MetalFX class or constant (the compiler makes every use of an annotated variable or function need a guard, so
# the names of ours need no list here)
METALFX = re.compile(r"\bMTLFX\w+")
CLAUSE = re.compile(r"API_AVAILABLE\(([^;{]*)\)|@available\(([^)]*)\)")
TVOS = re.compile(r"tvos\((\d+)(?:\.(\d+))?|tvOS (\d+)(?:\.(\d+))?")


def sources():
    files = [path for folder in FOLDERS for path in sorted((ROOT / folder).rglob("*"))
        if path.suffix in (".m", ".mm", ".h", ".c") and METALFX.search(path.read_text(errors="replace"))]
    return files


def tvos_version(clause):
    match = TVOS.search(clause)
    if not match:
        return None
    major, minor = (match.group(1), match.group(2)) if match.group(1) else (match.group(3), match.group(4))
    return (int(major), int(minor or 0))


def clauses(masked):
    """Each availability clause in text without comments: (line number, clause text, the 0-based lines it covers)."""
    lines = masked.split("\n")
    starts = [0, *accumulate(len(line) + 1 for line in lines)]
    found = []
    for index, line in enumerate(lines):
        match = CLAUSE.search(line)
        if not match:
            continue
        annotation = match.group(1) is not None
        following = next((at for at in range(index + 1, len(lines)) if lines[at].strip()), index)
        # an annotated function may start its signature on the line before
        first = index - 1 if annotation and not line.rstrip().endswith(";") else index
        if annotation and line.rstrip().endswith(";"):
            last = index                    # an annotated declaration
        elif lines[following].strip().startswith("{"):
            opening = masked.index("{", starts[following])
            last = masked.count("\n", 0, source.block_end(masked, opening + 1))
        else:
            last = following                # a guard over one statement
        found.append((index + 1, match.group(0), range(first, last + 1)))
    return found


def faults(text):
    """What is wrong in one file: a MetalFX clause that is too old, and a MetalFX line under no clause at all."""
    masked = source.mask(text)
    uses = {index for index, line in enumerate(masked.split("\n"))
        if METALFX.search(line) and not line.lstrip().startswith("#")}
    wrong = []
    covered_lines = set()
    for number, clause, covered in clauses(masked):
        if uses.isdisjoint(covered):
            continue
        version = tvos_version(clause)
        if version is None or version < TVOS_MINIMUM:
            wrong.append((number, "older than tvOS 27.1, or names no tvOS: " + clause))
        covered_lines.update(covered)
    return wrong + [(index + 1, "MetalFX used under no availability clause") for index in sorted(uses - covered_lines)]


def test_metalfx_is_used_somewhere_this_check_reads():
    names = {path.name for path in sources()}
    assert {"gpu_metal.m"} <= names, names


def test_every_metalfx_use_is_under_a_clause_of_tvos_27_1_or_later():
    wrong = {str(path.relative_to(ROOT)): faults(path.read_text(errors="replace")) for path in sources()}
    assert {name: found for name, found in wrong.items() if found} == {}


def test_the_check_refuses_an_older_tvos_guard():
    for path in sources():
        text = path.read_text(errors="replace")
        old = text.replace("tvos(27.1)", "tvos(16.0)").replace("tvOS 27.1", "tvOS 16.0")
        assert old != text, path
        assert faults(old), path


def test_the_check_refuses_a_use_with_no_guard_and_an_annotated_body():
    guard = "\tif (@available(iOS 16.0, tvOS 27.1, visionOS 1.0, macOS 13.0, *))\n"
    gate = "static void ask(id<MTLDevice> device)\n{\n" + guard + "\t\t[MTLFXSpatialScalerDescriptor supportsDevice:device];\n}\n"
    assert faults(gate) == []
    assert any("under no availability clause" in what for _, what in faults(source.mutated(gate, guard, "")))
    # a clause covers its own block and nothing after it
    after = "static void other(void)\n{\n\t[MTLFXSpatialScalerDescriptor new];\n}\n"
    assert len(faults(gate + after)) == 1
    # a function annotated too old whose signature names no MetalFX class and whose body does
    body = ("static void temporal_scaler_encode(id<MTLTexture> color) API_AVAILABLE(ios(16.0), tvos(16.0))\n"
        "{\n\tMTLFXTemporalScalerDescriptor *descriptor = nil;\n\t(void)descriptor;\n}\n")
    assert any("older than tvOS 27.1" in what for _, what in faults(body))
    assert faults(body.replace("tvos(16.0)", "tvos(27.1)")) == []


def test_below_tvos_27_1_the_request_is_dropped_out_loud():
    """Without this the fallback was silent and `metalfx_wanted` stayed on, which keeps anti-aliasing from folding
    into the bilinear scale (an extra pass every frame)."""
    reached = source.reach("port/ios/host/gpu_metal.m", "upscale_into", depth=1)
    dropped = ("@available(", "else if (metalfx_wanted)", "metalfx_unavailable();")
    assert source.calls_in_order(reached["upscale_into"], *dropped)
    older = reached["upscale_into"].rpartition("else if (metalfx_wanted)")[0]
    assert not source.calls_in_order(older, *dropped)
    assert source.calls_in_order(reached["metalfx_unavailable"], "platform_log(",
        "GPU_VALIDATION_UPSCALER_UNAVAILABLE", "metalfx_wanted = NO;")
