"""One recipe for the Metal/ASTC probes: `astc_alpha_audit.py`, `astc_worker_test.py` and `texture_repair_sweep.py`
build the same core sources with the same includes, define, per-suffix options, frameworks and `-lz`."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from probekit import cc  # noqa: E402

INCLUDES = ("port/linux/src", "port/ios/host", "port/runtime", "port/third_party/astcenc", "port/runtime/include")
CORE_SOURCES = ("port/linux/src/astc_rewrite.c", "port/runtime/astc_store.c", "port/ios/host/host_map_identity.m",
                "port/linux/src/astc_encode.cpp", "port/ios/host/host_astc_texture.c",
                # the GPU-family gate answers host_astc_store.m's BC and ASTC questions
                "port/ios/host/metal_gate.m")
FRAMEWORKS = ("Foundation", "Metal", "AppKit")


def build_metal_astc_probe(tree, build_dir, probe, extra_sources=(), sanitize=False, name="probe") -> Path:
    """Compile the core sources, the vendored astcenc sources, `probe` and `extra_sources` (paths under `tree`, or
    absolute) to objects in `build_dir`, link them into `build_dir/name` and return that path.

    Only `port/third_party` sources and generated ones (those inside `build_dir`) build with `-w`: the vendored
    encoder is not warning-clean. Our own sources build with the defaults (`-Wall -Werror`).

    The host stubs link from this checkout's `tools/host_stubs.py` even when `tree` is another checkout. They are weak
    and name-only, so that is harmless at link."""
    tree, build_dir = Path(tree), Path(build_dir)
    build_dir.mkdir(parents=True, exist_ok=True)
    includes = [tree / p for p in INCLUDES]
    sources = [tree / p for p in CORE_SOURCES] + [tree / probe] + [tree / p for p in extra_sources]
    sources += sorted((tree / "port/third_party/astcenc").glob("*.cpp"))
    objects = []
    for index, source in enumerate(sources):
        cxx = source.suffix == ".cpp"
        objective_c = source.suffix == ".m"
        obj = build_dir / f"{index}.o"
        vendored_or_generated = "third_party" in str(source.relative_to(tree) if source.is_relative_to(tree) else source) \
            or build_dir in source.parents
        cc.build([source], output=obj, apple=True, product="object", quiet=vendored_or_generated, cxx=cxx,
                 std="c++14" if cxx else None, sanitize=sanitize,
                 defines=["ASTCENC_BLOCK_MAX_TEXELS=16", *(["METAL_GATE_NO_METALFX"] if objective_c else [])],
                 includes=includes + [build_dir], options=["-O2", "-g", *(["-fobjc-arc", "-fblocks"] if objective_c else [])])
        objects.append(obj)
    executable = build_dir / name
    cc.build(objects, output=executable, apple=True, cxx=True, sanitize=sanitize, host_stubs=True,
             libs=["z"], options=[arg for f in FRAMEWORKS for arg in ("-framework", f)])
    return executable
