"""harness.build on a host that cannot link a 32-bit program (macOS): the probe is compiled, so a mistake is still a
failure, and only then is the test skipped. Bug class: a test that fails for the host and not for the code."""

import sys
import unittest
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import harness  # noqa: E402

PROBE = '#include "generated.h"\nint main(void) { return value - 3 + (sizeof(void *) != 4); }\n'


@pytest.fixture
def folder(tmp_path, monkeypatch):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "probe.c").write_text(PROBE)
    monkeypatch.setattr(harness, "HARNESS", tmp_path)
    harness.build.cache_clear()
    yield
    harness.build.cache_clear()


def generated(text):
    return (("generated.h", text),)


@pytest.mark.parametrize("links", [True, False])
def test_a_probe_that_does_not_compile_fails_on_every_host(folder, monkeypatch, links):
    monkeypatch.setattr(harness, "links_32_bit", lambda: links)
    with pytest.raises(RuntimeError, match="does not compile"):
        harness.build("probe", generated("static int other = 3;\n"))


def test_a_probe_that_compiles_is_skipped_where_it_cannot_be_linked(folder, monkeypatch):
    monkeypatch.setattr(harness, "links_32_bit", lambda: False)
    with pytest.raises(unittest.SkipTest, match="no 32-bit libraries"):
        harness.build("probe", generated("static int value = 3;\n"))


def test_a_probe_runs_as_a_32_bit_program(folder):
    assert harness.run(harness.build("probe", generated("static int value = 3;\n")), "case") == (0, "")
