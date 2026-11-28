#!/usr/bin/env python3
"""Check the texture repair on every texture of every map under a data root (runner hosts only: the stock maps are not
in the repository). Builds port/ios/tests/texture_repair_sweep.m beside the filter and runs it; exit status 1 means a
texel was repaired outside the stored rounding or a texel outside a flagged area changed.

    run-job.sh --kind python LABEL WORKTREE python3 tools/texture_repair_sweep.py [DATA_ROOT]

DATA_ROOT defaults to $HALO_REMOTE_ROOT/data/Documents (maps/ and custom_maps/ below it).
"""
import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from astc_probe_build import build_metal_astc_probe  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("data_root", nargs="?", type=Path)
    parser.add_argument("--table", type=Path, help="write the per-texture rows here (default: standard output)")
    args = parser.parse_args()
    data = args.data_root or Path(os.environ.get("HALO_REMOTE_ROOT", "")) / "data/Documents"
    if not (data / "maps").is_dir():
        sys.exit(f"no maps folder under {data}")
    with tempfile.TemporaryDirectory(prefix="texture-repair-sweep-") as temp:
        executable = build_metal_astc_probe(ROOT, Path(temp), "port/ios/tests/texture_repair_sweep.m",
                                            extra_sources=["port/runtime/texture_repair.c"], name="sweep")
        output = args.table.open("w") if args.table else None
        try:
            result = subprocess.run([str(executable), str(data)], stdout=output)
        finally:
            if output:
                output.close()
    sys.exit(result.returncode)


if __name__ == "__main__":
    main()
