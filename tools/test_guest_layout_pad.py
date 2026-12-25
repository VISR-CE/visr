"""--guest-layout-pad lays the same code out differently, and a build that asks for it gets it.

The determinism check compares a padded guest with a plain one to find what depends on where code and locals lie. If
the padding changed nothing the two would always agree, so this compiles production flags and the production prefix
header's own function and looks at the result.
"""
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from probekit import cc
from tools import ios_build
from tools.ios_guest_build import layout_pad_flags

ROOT = Path(__file__).resolve().parents[1]
PREFIX = ROOT / "port/linux/include/halo_linux_prefix.h"

UNIT = """
void fill(int *values);
int two_lifetimes(int which)
{
	if (which) { int first[40]; fill(first); return first[which]; }
	else { int second[40]; fill(second); return second[3]; }
}
"""


def test_the_flags_are_off_by_default():
    assert layout_pad_flags(SimpleNamespace()) == []
    assert layout_pad_flags(SimpleNamespace(port_layout_pad=False)) == []


@pytest.mark.skipif(not cc.available(), reason="needs a C compiler")
def test_the_padded_unit_keeps_the_pad_and_grows_a_frame(tmp_path):
    header = PREFIX.read_text()
    pad = header[header.index("#ifdef HALO_GUEST_LAYOUT_PAD"):header.index("#endif /* __HALO_LINUX_PREFIX_H */")]
    (tmp_path / "unit.c").write_text(pad + UNIT)
    texts = {}
    for name, flags in (("plain", []), ("padded", layout_pad_flags(SimpleNamespace(port_layout_pad=True)))):
        output = tmp_path / f"{name}.s"
        defines = [flag[2:] for flag in flags if flag.startswith("-D")]
        # (a code generation option of the back end's: it goes with the compiler, not with the probe's options)
        backend = [flag for flag in flags if not flag.startswith("-D")]
        cc.build([tmp_path / "unit.c"], output=output, product="assembly", defines=defines, options=["-O2"],
                 compiler=[*cc.choose_compiler(False), *backend])
        texts[name] = output.read_text()
    frame = re.compile(r"(?:sub\tsp, sp, #|subq\t\$)(\d+)")
    sizes = {name: sum(int(size) for size in frame.findall(text)) for name, text in texts.items()}
    assert "halo_guest_layout_pad" not in texts["plain"]
    assert "halo_guest_layout_pad" in texts["padded"]
    assert sizes["padded"] >= sizes["plain"] + 160, sizes


def test_an_app_store_package_cannot_be_padded(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(sys, "argv", ["ios_build.py", "--guest-layout-pad", "--team", "TEAM", "--app-store-package",
                                      str(tmp_path / "package")])
    monkeypatch.setattr(ios_build.host_toolchain, "check_build_host", lambda: None)  # the refusal comes on any host
    with pytest.raises(SystemExit):
        ios_build.main()
    assert "not for an App Store package" in capsys.readouterr().err
