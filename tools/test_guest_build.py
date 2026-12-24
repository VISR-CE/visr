"""A build says at startup how it treats stack locals left unwritten, whichever way it was made.

Bug class: two results compared that came from builds made differently. port/linux/src/guest_build.c is compiled with
the flags the builds themselves use, and the words are read back the way the iOS host's header is made.
"""
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc
from tools import ios_embed_guest
from tools.linux_build import auto_init_flags

ROOT = Path(__file__).resolve().parents[1]
PROBE = r"""
#include <stdarg.h>
#include <stdio.h>
#define __HALO_LINUX_PLATFORM_H /* the platform's own header, which needs the Xbox SDK's */
void platform_log(const char *format, ...); /* the seam under test prints */
#include "port/linux/src/guest_build.c"
/* fake: what the build says at startup is what is checked */
void platform_log(const char *format, ...)
{
	va_list arguments;
	va_start(arguments, format);
	vprintf(format, arguments);
	va_end(arguments);
}
int main(void) { guest_build_log(); return 0; }
"""


@pytest.mark.skipif(not cc.available(), reason="needs a C compiler")
@pytest.mark.parametrize("mode", ["off", "zero", "pattern"])
def test_the_startup_line_names_the_mode(tmp_path, mode):
    probe = tmp_path / "probe.c"
    probe.write_text(PROBE)
    flags = auto_init_flags(SimpleNamespace(port_auto_init=mode))
    cc.build([probe], output=tmp_path / "probe", includes=[ROOT],
             options=[flag for flag in flags if flag.startswith("-f")],
             defines=[flag[2:] for flag in flags if flag.startswith("-D")])
    said = subprocess.run([str(tmp_path / "probe")], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS, check=True).stdout
    assert said == f"halo-guest-build auto-init={mode} layout-pad=off"
    # (the host's header is made from the program's own copy of the line)
    assert ios_embed_guest.build_description((tmp_path / "probe").read_bytes()) == f"auto-init={mode} layout-pad=off"
