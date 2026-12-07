"""menu_tags.c's screen predicates, compiled, for tests that check screen names from the menu assets against them:
'settings' is `menu_screen_is_settings` (the screens that begin a profile edit as they open), 'hub' is
`menu_screen_in_hub_flow` (the screens BACK keeps in the settings hub)."""
from pathlib import Path
import subprocess

from . import cc, source

TAGS = Path(__file__).resolve().parents[2] / 'port/linux/game/menu_tags.c'
FUNCTIONS = ('menu_screen_is_settings', 'menu_screen_in_hub_flow')
PROGRAM = r"""
#include <stdio.h>
#include <string.h>
typedef char boolean;
/* PREFIX */
/* FUNCTIONS */
int main(int argc, char **argv)
{
    for (int index = 2; index < argc; index++)
        printf("%d\n", strcmp(argv[1], "settings") ? menu_screen_in_hub_flow(argv[index]) :
            menu_screen_is_settings(argv[index]));
    return 0;
}
"""


def screen_predicate(workdir, predicate, names, name='screen_predicate'):
    """{tag name: whether the predicate ('settings' or 'hub') holds for it}. Needs a C compiler (cc.available())."""
    assert predicate in ('settings', 'hub'), predicate
    workdir = Path(workdir)
    probe, binary = workdir / f'{name}.c', workdir / name
    probe.write_text(PROGRAM.replace('/* PREFIX */', source.macro(TAGS, 'PC_MENU_TAG_PREFIX'))
                     .replace('/* FUNCTIONS */', '\n'.join(source.function(TAGS, f) for f in FUNCTIONS)))
    cc.build([probe], output=binary, std='gnu11', sanitize=True)
    result = subprocess.run([str(binary), predicate, *names], capture_output=True, text=True, check=True)
    return dict(zip(names, (line == '1' for line in result.stdout.split())))
