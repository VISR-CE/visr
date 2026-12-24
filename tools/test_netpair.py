"""Two machines, a host and a client, stay in step across a lossy link, a revert and a changed roster.

tools/netpair compiles the real netcode functions of both sides and joins them with a simulated link, on every network
version a game can have. A bug still open there is an expected failure of its cases (`bugs` in driver.c).
"""
import collections
import re

import pytest

from netpair import build

LINE = re.compile(r"^(ok|REPRODUCED|BY-DESIGN|UNEXPECTED) +(\S+) +(v\d+) (.*)$", re.M)


@pytest.fixture(scope="module")
def pair(tmp_path_factory):
    """run(*arguments): the driver's result with this tree's build on both machines."""
    directory = tmp_path_factory.mktemp("netpair")
    driver, peer = build.build_driver(directory), build.build_peer(directory)
    return lambda *arguments: build.run(directory, driver, peer, peer, arguments)


def test_every_case_does_what_is_expected(pair):
    result = pair()
    cases = LINE.findall(result.stdout)
    assert result.returncode == 0 and cases, result.stdout
    # every scenario ran on every version, so none was dropped from the driver's lists
    versions = collections.defaultdict(set)
    for _, scenario, version, _ in cases:
        versions[scenario].add(version)
    assert set(versions) == {"baseline", "npc-revert", "stale-death", "lost-child", "loose-ammo", "roster"}
    assert all(found == {f"v{number}" for number in range(38, 45)} for found in versions.values()), versions
