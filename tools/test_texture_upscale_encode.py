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
    directories = ("port/linux/src", "port/runtime", "port/ios/host", "port/third_party/bc7enc", "port/third_party/bc7enc16",
                   "port/third_party/astcenc")
    common = dict(product="object", apple=apple, sanitize=True, options=["-O2", "-g"], includes=[ROOT / path for path in directories])
    objects = []
    for source in ("port/linux/src/astc_rewrite.c", "port/runtime/texture_cache.c", "port/linux/src/texture_override_cache.c",
                   "port/ios/tests/texture_upscale_reader_probe.c",
                   "port/third_party/bc7enc16/bc7decomp.c"):
        output = BUILD / (Path(source).stem + ".o")
        # vendored code keeps its own warnings: -w, as before
        cc.build([source], output=output, quiet="third_party" in source, **common)
        objects.append(str(output))
    output = BUILD / "texture_upscale_generate_probe.o"
    cc.build(["port/ios/tests/texture_upscale_generate_probe.c"], output=output, defines=["main=texture_upscale_generate_probe_main"], **common)
    objects.append(str(output))
    output = BUILD / "texture_upscale_generate.o"
    cc.build(["port/ios/host/texture_upscale_generate.m"], output=output, language="c", **common)
    objects.append(str(output))
    vendor = ROOT / "port/third_party/astcenc"
    vendored = []
    for source in ("port/third_party/bc7enc/bc7enc.cpp", *map(str, sorted(vendor.glob("*.cpp")))):
        # the vendored encoders are not warning-clean: -w for them alone
        vendored.append(BUILD / (Path(source).stem + ".o"))
        cc.build([source], output=vendored[-1], apple=apple, product="object", cxx=True, std="c++14", sanitize=True,
                 quiet=True, options=["-O2", "-g", "-pthread"], defines=["ASTCENC_BLOCK_MAX_TEXELS=16"],
                 includes=[ROOT / path for path in directories])
    cc.build(["port/ios/tests/texture_upscale_encode_probe.cpp", "port/ios/host/texture_upscale_encode.cpp",
              "port/linux/src/astc_encode.cpp", *vendored, *objects],
             output=BUILD / "probe", apple=apple, cxx=True, std="c++14", sanitize=True,
             options=["-O2", "-g", "-pthread"], defines=["ASTCENC_BLOCK_MAX_TEXELS=16"],
             includes=[ROOT / path for path in directories])
    subprocess.run([str(BUILD / "probe")], cwd=ROOT, check=True)


if __name__ == "__main__":
    main()
