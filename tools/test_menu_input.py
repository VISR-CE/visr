"""Generated screen counterparts, without game data."""
import importlib.util
from pathlib import Path
import subprocess
from probekit import cc

ROOT = Path(__file__).resolve().parents[1]


def test_equivalence_generation():
    spec = importlib.util.spec_from_file_location('xbox_menus', ROOT / 'tools/xbox_menus.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.equivalence_header() == (ROOT / 'port/linux/include/menu_equivalence.h').read_text()
    assert not hasattr(module, 'screen_pairs')


def test_screen_counterparts(tmp_path):
    source = tmp_path / 'probe.c'
    source.write_text(r'''
#include <assert.h>
#include "menu_equivalence.h"
int main(void) {
    assert(!menu_screen_equivalent("unpaired"));
    /* a replacement that always applies */
    for (unsigned int i = 0; i < sizeof(menu_screen_always)/sizeof(menu_screen_always[0]); i++)
        assert(!strcmp(menu_screen_equivalent(menu_screen_always[i][0]), menu_screen_always[i][1]));
    return 0;
}
''')
    binary = tmp_path / 'probe'
    cc.build([source], output=binary, std='c11', defines=['xbox=1'], includes=[ROOT / 'port/linux/include'],
             relaxed=['unused-function'], port_stubs=True)
    subprocess.run([str(binary)], check=True)
