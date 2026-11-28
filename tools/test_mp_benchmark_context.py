"""Exercise production match guards with four local controllers and one-view network rosters."""
from pathlib import Path
import subprocess
from unittest import SkipTest

from probekit import cc

ROOT = Path(__file__).resolve().parents[1]


def test_generic_match_context_and_ordinary_input_guards(tmp_path):
    if not cc.available():
        raise SkipTest("A C compiler is required for the benchmark context probe")
    binary = tmp_path / "mp-context"
    cc.build([ROOT / "port/ios/tests/mp_benchmark_context_probe.c", ROOT / "port/linux/src/mp_benchmark_probe.c"],
             output=binary, sanitize=True, options=["-O2", "-iquote", ROOT / "port/linux/include"], port_stubs=True)
    subprocess.run([str(binary)], check=True)
