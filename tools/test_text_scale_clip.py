#!/usr/bin/env python3
"""A text box drawn at text_scale stays clipped at its clip's edge.

The class: a caller that scales text must not also loosen the clip, because rasterizer_text maps the clip into the
pre-scale space itself; doing both widened the right and bottom edges by about 1/scale - 1 of the strip (30 units on
a 600-unit strip at 95%), so a peeking tile's name drew past the strip. This probe compiles the two real pieces (the
scale block of the text draw in ui_widget.c and the clip mapping in rasterizer_text.c, each cut out between its port
comments) into one program, runs a name wider than the strip's right edge and asserts the scaled drawing ends at the
clip edge.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from probekit import cc  # noqa: E402
from probekit import source as probe_source  # noqa: E402

PRELUDE = r'''
#include <assert.h>
#include <stdio.h>
typedef float real;
typedef short boolean;
typedef struct { short x0, y0, x1, y1; } rectangle2d;
struct widget_definition { short text_scale_percent; };
'''

TESTS = r'''
/* the strip frame is 600 wide; the name's box starts inside it and runs 200 units past the right edge */
int main(void) {
    struct widget_definition real_definition = { 95 };
    struct widget_definition *definition = &real_definition;
    rectangle2d bounds = { 500, 100, 800, 130 };
    rectangle2d clip = { 0, 0, 600, 480 };
    rectangle2d viewport_bounds = clip;
    real text_scale_for_mapping;
    SCALE_BLOCK
    text_scale_for_mapping = text_scale;
    assert(text_scale_for_mapping == 0.95f);
    assert(clip.x1 == 600 && clip.y1 == 480); /* the caller passes the clip unenlarged */
    {
        real text_scale_local = text_scale_for_mapping;
        MAP_BLOCK_START
        if (text_scale_local != 1.0f) {
            viewport_bounds.x0 = (short)(text_scale_origin_x + (viewport_bounds.x0 - text_scale_origin_x) / text_scale_local);
            viewport_bounds.x1 = (short)(text_scale_origin_x + (viewport_bounds.x1 - text_scale_origin_x) / text_scale_local);
            viewport_bounds.y0 = (short)(text_scale_origin_y + (viewport_bounds.y0 - text_scale_origin_y) / text_scale_local);
            viewport_bounds.y1 = (short)(text_scale_origin_y + (viewport_bounds.y1 - text_scale_origin_y) / text_scale_local);
        }
        MAP_BLOCK_END
        /* drawn back at 95% about the origin, the mapped edge lands on the strip edge (within a unit of rounding) */
        {
            real on_screen = text_scale_origin_x + (viewport_bounds.x1 - text_scale_origin_x) * text_scale_local;
            assert(on_screen >= 599.0f && on_screen <= 600.0f);
        }
    }
    puts("PASS: scaled text clips at the strip edge");
    return 0;
}
'''


def between(text, start, end):
    first = text.index(start)
    return text[first:text.index(end, first)]


def main():
    widget = probe_source.read("source/interface/ui_widget.c")
    scale_block = between(widget, "/* port: a text box's own scale", "/* port: a text box with room for two lines")
    raster = probe_source.read("source/rasterizer/rasterizer_text.c")
    mapping = between(raster, "/* port: text drawn scaled", "memset(&parameters")
    # the mapping must read the same origin and scale the caller computed
    assert "text_scale_origin_x" in mapping and "text_scale_origin_y" in mapping
    code = PRELUDE + TESTS.replace("SCALE_BLOCK", scale_block).replace("MAP_BLOCK_START", "").replace("MAP_BLOCK_END", "")
    # the real mapping replaces the hand copy in TESTS
    local = between(code, "if (text_scale_local != 1.0f)", "/* drawn back")
    real_map = mapping[mapping.index("if (text_scale != 1.0f)"):].rstrip()
    code = code.replace(local, real_map.replace("text_scale != 1.0f", "text_scale_local != 1.0f").replace("/ text_scale)", "/ text_scale_local)") + "\n        ")
    with tempfile.TemporaryDirectory(prefix="text-scale-clip-") as tmp:
        path = Path(tmp) / "test.c"
        binary = Path(tmp) / "test"
        path.write_text(code)
        cc.build([path], output=binary, std="c11", extra_warnings=True, options=["-O0", "-ffp-contract=off"], apple=True)
        subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    main()
