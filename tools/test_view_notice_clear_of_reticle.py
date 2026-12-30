"""Catch a view's notice line drawn over the reticle ("OPEN THE DUO TO CONTINUE" on a closed Duo). The HUD draws the
crosshairs about the view's center and measures how far they reach (hud_reticle_reach, checked against the HUD's size
in tools/test_duo_hud_safe_area.py), so for every view shape (a closed Duo's whole screen, the outer display, an upright
half, a split screen view, with any safe-area insets) and any reach, the line's box ends above the crosshairs and stays
in the view's safe area; before any crosshair draws, it still stays in the safe area."""
from pathlib import Path
import subprocess

from probekit import cc, source as probe_source

ROOT = Path(__file__).resolve().parents[1]

PROGRAM = r'''
#include <stdio.h>
#include <stdlib.h>
#include <math.h>
#define MAX(a, b) ((a) > (b) ? (a) : (b))
typedef float real;
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d: %s (rows %ld to %ld, safe %ld to %ld: box %d to %d)\n", \
    __LINE__, #x, screen.y0, screen.y1, screen.safe_y0, screen.safe_y1, y0, y1); exit(1); } } while (0)
/* HEADER */
/* ENUM */
/* FUNCTION */
int main(void) {
    /* rows of each shape in menu units (halo_screen_menu_screen_rect): landscape screens are 480 rows; an upright half
       is fitted to the width, so it runs past them above and below; a split screen view is half of them */
    static const long shapes[][2] = { {0, 480}, {0, 481}, {-200, 680}, {-120, 600}, {0, 240}, {240, 480} };
    unsigned seed = 11;
    for (unsigned s = 0; s < sizeof(shapes) / sizeof(*shapes); s++)
    for (int round = 0; round < 500; round++) {
        struct halo_menu_screen screen = {0};
        short y0 = 0, y1 = 0;
        long rows = shapes[s][1] - shapes[s][0];
        screen.y0 = shapes[s][0]; screen.y1 = shapes[s][1];
        seed = seed * 1103515245u + 12345u;
        /* insets up to 15% at the top and bottom (a camera band, a home indicator); round 0 none */
        long top = round ? (long)((seed >> 16) % 150) * rows / 1000 : 0;
        seed = seed * 1103515245u + 12345u;
        long bottom = round ? (long)((seed >> 16) % 150) * rows / 1000 : 0;
        screen.safe_y0 = screen.y0 + top; screen.safe_y1 = screen.y1 - bottom;
        long reticle = (screen.y0 + screen.y1) / 2;
        /* no crosshair drawn yet: in the safe area */
        ui_view_notice_rows(&screen, -1.0f, &y0, &y1);
        CHECK(y1 > y0 && y0 >= screen.safe_y0 && y1 <= screen.safe_y1);
        /* crosshairs reaching up to a fifth of the view's height (a large reticle at full size is about a twelfth) */
        seed = seed * 1103515245u + 12345u;
        real reach = ((seed >> 16) % 2000) / 10000.0f;
        long half = (long)ceilf(reach * rows);
        ui_view_notice_rows(&screen, reach, &y0, &y1);
        CHECK(y1 > y0);
        CHECK(y0 >= screen.safe_y0);
        /* clear of the crosshairs whenever the safe area leaves the room above them */
        if (screen.safe_y0 + (y1 - y0) <= reticle - half)
            CHECK(y1 <= reticle - half);
    }
    return 0;
}
'''


def test_view_notice_clears_the_reticle(tmp_path):
    widget = probe_source.read("source/interface/ui_widget.c")
    header = probe_source.read("port/linux/include/halo_menu_screen.h")
    program = (PROGRAM.replace("/* HEADER */", header)
               .replace("/* ENUM */", probe_source.enumeration_in(widget, "UI_VIEW_NOTICE_ROWS") + ";")
               .replace("/* FUNCTION */", probe_source.function_in(widget, "ui_view_notice_rows")))
    source = tmp_path / "probe.c"
    binary = tmp_path / "probe"
    source.write_text(program)
    cc.build([source], output=binary)
    subprocess.run([str(binary)], check=True)
