#!/usr/bin/env python3
"""Check the device generator's compression gates and cache record publication."""
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from probekit import cc  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build/ios/probe/texture-upscale-encode"


def main():
    BUILD.mkdir(parents=True, exist_ok=True)
    apple = os.uname().sysname == "Darwin"
    cxx = ["xcrun", "clang++"] if os.uname().sysname == "Darwin" else ["c++"]
    flags = ["-O2", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=undefined"]
    directories = ("port/linux/src", "port/runtime", "port/ios/host", "port/third_party/bc7enc", "port/third_party/bc7enc16",
                   "port/third_party/astcenc")
    includes = [f"--include-directory={ROOT / path}" for path in directories]
    common = dict(link=False, apple=apple, sanitize=True, options=["-O2", "-g"], includes=[ROOT / path for path in directories])
    objects = []
    for source in ("port/linux/src/astc_rewrite.c", "port/runtime/texture_cache.c", "port/linux/src/texture_override_cache.c",
                   "port/ios/tests/texture_upscale_reader_probe.c",
                   "port/third_party/bc7enc16/bc7decomp.c"):
        output = BUILD / (Path(source).stem + ".o")
        cc.build([source], output=output, **common)
        objects.append(str(output))
    output = BUILD / "texture_upscale_generate_probe.o"
    cc.build(["port/ios/tests/texture_upscale_generate_probe.c"], output=output, defines=["main=texture_upscale_generate_probe_main"], **common)
    objects.append(str(output))
    # `-x c` on a lone source: build() ends the inputs with `-x none`, which clang rejects as unused (-Werror)
    output = BUILD / "texture_upscale_generate.o"
    subprocess.run([*(["xcrun", "clang"] if apple else ["cc"]), *flags, *includes, "-x", "c", "-c",
                    "port/ios/host/texture_upscale_generate.m", "--output", str(output)], cwd=ROOT, check=True)
    objects.append(str(output))
    vendor = ROOT / "port/third_party/astcenc"
    subprocess.run([*cxx, *flags, "-std=c++14", "-pthread", "-DASTCENC_BLOCK_MAX_TEXELS=16", *includes,
                    "port/ios/tests/texture_upscale_encode_probe.cpp", "port/ios/host/texture_upscale_encode.cpp",
                    "port/linux/src/astc_encode.cpp", "port/third_party/bc7enc/bc7enc.cpp", *map(str, sorted(vendor.glob("*.cpp"))), *objects,
                    "--output", str(BUILD / "probe")], cwd=ROOT, check=True)
    subprocess.run([str(BUILD / "probe")], cwd=ROOT, check=True)


if __name__ == "__main__":
    main()
