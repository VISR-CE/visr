"""The pause menu's box, in one view and in split screen, ends where its picture does.

`pause_box_redraw` (`menu_tags.c`) gives the disc's box the port's pictures. A split view fits the box as well as
what is in it, so a box taller than its picture shrinks the menu for rows nothing is drawn in.
"""
import subprocess
import xml.etree.ElementTree as ElementTree
from pathlib import Path

import pytest
import port_settings
from probekit import cc, source as probe_source

ROOT = Path(__file__).resolve().parents[1]
SOURCE = "port/linux/game/menu_tags.c"
PIECES = ("left", "center", "right")

HARNESS = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define NONE (-1)
#define PIN(value, low, high) ((value) < (low) ? (low) : (value) > (high) ? (high) : (value))
enum { UI_WIDGET_DEFINITION_TAG, BITMAP_GROUP_TAG };
__FIRST_BUTTONS__

struct tag_reference { long index; };
struct tag_block { long count; void *address; };
struct ui_widget_definition {
    struct { short y0, x0, y1, x1; } bounds;
    struct tag_reference background_bitmap;
    struct tag_block child_widgets;
};
struct ui_widget_child_reference { struct tag_reference widget_tag; short horizontal_offset; };
struct bitmap_data { short width, height; };
struct bitmap_group_sequence { short first_bitmap_index, bitmap_count; };
struct bitmap_group { struct tag_block sequences, bitmaps; };

static char const *const names[] = {"pause/pausebox_left", "pause/pausebox_center", "pause/pausebox_right"};
static struct bitmap_data frames[3][2] = {__FRAMES__};
static struct bitmap_group_sequence sequences[3];
static struct bitmap_group groups[3];
static struct ui_widget_definition pieces[3];
static struct { long bitmap_count; } menus = {3};
static struct { __typeof__(menus) *menus; long bitmap_tags[3]; } build = {&menus, {0, 1, 2}};
static short pause_widen;

static char const *bitmap_name(long index) { return names[index]; }
static long find(char const *name, long count, char const *(*name_of)(long)) {
    long index;
    for (index = 0; index < count; index++)
        if (!strcmp(name, name_of(index)))
            return index;
    return NONE;
}
static void *tag_get(long group, long index) { (void)group; return &pieces[index]; }
static struct bitmap_group *bitmap_group_get(long index) { return &groups[index]; }
static void reference_set(struct tag_reference *reference, long group, long index) {
    (void)group;
    reference->index = index;
}

__FUNCTION__

/* BUTTONS TOP WIDEN: each piece's top, bottom, width, picture and frame, then the right cap's offset */
int main(int argc, char **argv) {
    struct ui_widget_child_reference children[3] = {{{0}, 0}, {{1}, 16}, {{2}, 100}};
    struct ui_widget_definition box = {.child_widgets = {3, children}};
    int index;

    (void)argc;
    for (index = 0; index < 3; index++) {
        short top = (short)atoi(argv[2]);
        sequences[index] = (struct bitmap_group_sequence){0, 2};
        groups[index] = (struct bitmap_group){{1, &sequences[index]}, {2, frames[index]}};
        /* (the disc's box: as tall as its own picture) */
        pieces[index] = (struct ui_widget_definition){.bounds = {top, 0, (short)(top + 256), 64}, .background_bitmap = {NONE}};
    }
    pause_widen = (short)atoi(argv[3]);
    pause_box_redraw(&box, atoi(argv[1]));
    for (index = 0; index < 3; index++)
        printf("%d %d %d %ld %d %d\n", pieces[index].bounds.y0, pieces[index].bounds.y1,
            pieces[index].bounds.x1 - pieces[index].bounds.x0, pieces[index].background_bitmap.index,
            sequences[index].first_bitmap_index, sequences[index].bitmap_count);
    printf("%d\n", children[2].horizontal_offset);
    return 0;
}
'''


def _frame_sizes():
    menus = ElementTree.parse(ROOT / "port/assets/menus/xbox/bitmaps.xml").getroot()
    bitmaps = {bitmap.get("name"): bitmap for bitmap in menus.iter("bitmap")}
    return [[(int(frame.get("width")), int(frame.get("height"))) for frame in
             bitmaps[f"pause/pausebox_{piece}"].iter("frame")] for piece in PIECES]


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    if not cc.available():
        pytest.skip("A C compiler is required for the pause box probe")
    first = [line for line in (ROOT / SOURCE).read_text(encoding="utf-8").splitlines()
             if "PAUSE_BOX_FIRST_BUTTONS" in line and ("define" in line or "=" in line)][0]
    frames = ", ".join("{" + ", ".join(f"{{{width}, {height}}}" for width, height in piece) + "}"
                       for piece in _frame_sizes())
    text = HARNESS.replace("__FIRST_BUTTONS__", first).replace("__FRAMES__", frames).replace(
        "__FUNCTION__", probe_source.function(SOURCE, "pause_box_redraw"))
    folder = tmp_path_factory.mktemp("pause_box_bounds")
    path, binary = folder / "box.c", folder / "box"
    path.write_text(text, encoding="utf-8")
    cc.build([path], output=binary, std="gnu11", extra_warnings=True)
    return binary


# (nothing in the function knows how many views there are: one view's box is this one too)
@pytest.mark.parametrize("top", (0, 7))
@pytest.mark.parametrize("widen", (0, 24))
@pytest.mark.parametrize("buttons", (2, 3, 4, 5))
def test_the_box_is_as_tall_as_its_picture(probe, buttons, widen, top):
    drawn = min(max(buttons, 3), 4)
    lines = subprocess.run([probe, str(buttons), str(top), str(widen)], capture_output=True, text=True,
                           check=True).stdout.splitlines()
    for index in range(3):
        y0, y1, width, picture, frame, count = map(int, lines[index].split())
        assert (y0, y1 - y0) == (top, port_settings.pause_box_height(drawn)), PIECES[index]
        assert (picture, frame, count) == (index, drawn - 3, 1), PIECES[index]
        assert width == 64 + (widen if index == 1 else 0), PIECES[index]
    assert int(lines[3]) == 100 + widen
