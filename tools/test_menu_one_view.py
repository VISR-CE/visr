"""A menu over the whole screen is placed, scaled and read exactly as it was before split-screen views had fits of their own.

`fixtures/menu_one_view.json` holds what the menu window's geometry in `d3d8_device.c` gave at 44ecfa7acd, the last commit before
them: where a menu is drawn, its zoom, the bounds menus are laid out in, how far fills reach, and where touches land. To
record a wanted change of a one-view screen, run this file as a program.
"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import pytest
from probekit import cc, source as probe_source
from test_menu_split_views import PRELUDE, ROOT, SHAPES

RECORDED = ROOT / "tools/fixtures/menu_one_view.json"

HARNESS = PRELUDE + r'''
__HELPERS__

/* top and bottom of what a menu shows; none stated for the first */
static const float contents[][2] = {{0, 0}, {41, 443}, {0, 480}, {120, 330}};

static void numbers(const char *name, const float *values, int count) {
    int i;
    printf("%s", name);
    for (i = 0; i < count; i++) printf(" %.9g", (double)values[i]);
    printf("\n");
}

static void screen_numbers(const char *name, int zoomed) {
    struct halo_menu_screen s;
    halo_screen_menu_screen_rect(zoomed, &s);
    numbers(name, (float[]){s.x0, s.y0, s.x1, s.y1, s.safe_x0, s.safe_y0, s.safe_x1, s.safe_y1}, 8);
}

int main(int argc, char **argv) {
    static const short touches[][2] = {{0, 0}, {320, 240}, {97, 411}, {640, 480}, {-60, 30}};
    int touch;
    (void)argc;
    assert(sscanf(argv[1], "%dx%d:%f,%f,%f,%f", &width, &height, &insets_now[0], &insets_now[1], &insets_now[2],
        &insets_now[3]) == 6);
    zoom_on = atoi(argv[2]);
    int content = atoi(argv[3]);
#ifdef ONE_VIEW
    ONE_VIEW;
#endif
    if (contents[content][1] > contents[content][0])
        halo_screen_menu_content(contents[content][0], contents[content][1]);
    {
        float window[5], bounds[2], below[2];
        halo_screen_menu_visible_bounds(&bounds[0], &bounds[1]);
        halo_screen_menu_visible_bottom(&below[0], &below[1]);
        halo_screen_menu_window(1);
        menu_window_draw(&window[0], &window[2], &window[4]);
        numbers("drawn", window, 5);
        numbers("bounds", bounds, 2);
        numbers("below", below, 2);
        numbers("pixel", (float[]){halo_screen_menu_pixel_scale()}, 1);
        screen_numbers("screen", 0);
        screen_numbers("screen zoomed", 1);
        halo_screen_menu_window(0);
    }
#ifdef NO_VIEW
    NO_VIEW;
#endif
    for (touch = 0; touch < 5; touch++) {
        struct halo_ui_pointer p = {.x = touches[touch][0], .y = touches[touch][1], .click_x = touches[touch][1],
            .click_y = touches[touch][0], .radius = (short)(touch * 9)};
        menu_window_pointer(&p);
        numbers("touch", (float[]){p.x, p.y, p.click_x, p.click_y, p.radius}, 5);
    }
    return 0;
}
'''


def build(folder, regions, defines=()):
    path, binary = Path(folder) / "one.c", Path(folder) / "one"
    path.write_text("".join(f"#define {line}\n" for line in defines) + HARNESS.replace("__HELPERS__", regions))
    cc.build([path, ROOT / "port/linux/src/menu_scale.c"], output=binary, std="c11", extra_warnings=True,
             relaxed=["unused-function"], includes=[ROOT / "port/linux/src", ROOT / "port/runtime/include"],
             options=["-idirafter", str(ROOT / "port/linux/include")], port_stubs=True)
    return binary


def build_production(folder):
    device = "port/linux/src/d3d8_device.c"
    return build(folder, probe_source.region(device, "ui-surface") + probe_source.region(device, "menu-window"),
                 ("ONE_VIEW halo_screen_menu_view(0, 1, 0, 0, width, 480)", "NO_VIEW halo_screen_menu_view(-1, 0, 0, 0, 0, 0)"))


def measure(binary, shape):
    """What one window shape gives for each menu content, with the menu zoom setting on and off."""
    return {f"zoom {zoom} content {content}": "; ".join(subprocess.run(
        [binary, shape, str(zoom), str(content)], capture_output=True, text=True, check=True).stdout.splitlines())
        for zoom in (0, 1) for content in range(4)}


def words(line):
    return line.replace(";", "").split()


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    if not cc.available():
        pytest.skip("A C compiler is required for the one-view menu probe")
    return build_production(tmp_path_factory.mktemp("menu_one_view"))


@pytest.mark.parametrize("name", SHAPES)
def test_one_view_menu_is_as_recorded(probe, name):
    recorded = json.loads(RECORDED.read_text())[name]
    measured = measure(probe, SHAPES[name])
    assert measured.keys() == recorded.keys()
    # processors differ in a float's last digits
    for case, line in measured.items():
        assert [float(word) if word[-1].isdigit() else word for word in words(line)] == [
            pytest.approx(float(word), abs=1e-3) if word[-1].isdigit() else word for word in words(recorded[case])], f"{name}, {case}"


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as scratch:
        one = build_production(scratch)
        RECORDED.write_text(json.dumps({name: measure(one, shape) for name, shape in SHAPES.items()}, indent=1) + "\n")
    sys.exit(0)
