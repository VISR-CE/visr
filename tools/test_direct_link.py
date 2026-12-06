"""Run Direct Link's production step decision without game data or a network host."""

from pathlib import Path
import subprocess

import pytest

from probekit import cc


ROOT = Path(__file__).resolve().parents[1]


def test_direct_link_step(tmp_path):
    if not cc.available():
        pytest.skip("the Direct Link probe requires a C compiler")
    binary = tmp_path / "direct-link-probe"
    cc.build([ROOT / "port/ios/tests/direct_link_probe.c"], output=binary, std="c11", extra_warnings=True,
             includes=[ROOT / "port/linux/src"], port_stubs=True)
    subprocess.run([str(binary)], check=True)


def test_failure_stages_start_where_p2p_h_says():
    """The header reads p2p.h's stages as numbers: the first failure is the sixth, and every stage before it connects."""
    text = (ROOT / "port/linux/src/p2p.h").read_text()
    body = text[text.index("P2P_JOIN_NONE,"):text.index("P2P_JOIN_LOCAL_NETWORK,")]
    names = [line.strip().rstrip(",") for line in body.splitlines() if line.strip().startswith("P2P_JOIN_")]
    assert names.index("P2P_JOIN_NO_SERVER") == 5 and names.index("P2P_JOIN_CONNECTED") == 4
