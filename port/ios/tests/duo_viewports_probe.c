/* Compile the existing port observation hook, without the guest or game data. */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <stdbool.h>
#include "duo_view_bounds.h"
#include "host_duo_dual_policy.h"
#include "../../linux/include/halo_view_display.h"
#define HALO_ILP32 1
#define SCREEN_HEIGHT 480
static int enabled, native_scene, scene_views_now;
static long native_scene_bounds[4];
static float duo_player_views[8];
static unsigned duo_player_views_count;
/* fake: returns the setting each case turns on or off */
static const char *config_string(const char *key)
{
    assert(!strcmp(key, "display.two_screens"));
    return enabled ? "auto" : "off";
}
static long halo_screen_width(void) { return 960; }
#include "duo_viewports_under_test.inc"
/* Compile the guest window calculation too, including its unchanged fallback. */
#define HALO_IOS 1
#define TRUE 1
#define FALSE 0
typedef int boolean;
typedef struct { short y0, x0, y1, x1; } rectangle2d;
static struct { struct { rectangle2d frame_bounds, screen_bounds; } reserved04; } rasterizer_globals;
static int aspects_active, xbox_hud;

/* fake: returns the display shapes each case sets up */
bool halo_view_display(int view, struct halo_view_display *out)
{
    if (!aspects_active) return false;
    out->aspect = view ? 466.0f / 339 : 678.0f / 466;
    return true;
}
static int hud_split_screen_layout(void) { return xbox_hud; }
static int of_views;
/* fake: whether the frame is the views' own (the whole screen) or the game's frame bounds */
unsigned char halo_screen_of_views(void) { return (unsigned char)of_views; }
#define match_assert(file, line, condition) assert(condition)
#include "duo_window_bounds_under_test.inc"

static void check_window_bounds(void)
{
    /* Nonzero frame origins must survive stacking; screen bounds differ. */
    rasterizer_globals.reserved04.frame_bounds = (rectangle2d){10, 20, 470, 940};
    rasterizer_globals.reserved04.screen_bounds = (rectangle2d){0, 0, 480, 960};
    struct duo_view_bounds views[2];
    assert(duo_view_bounds_stack(1, 920, 460, 678.0f / 466, 466.0f / 339, views));
    aspects_active = 1;
    for (int i = 0; i < 2; i++) {
        rectangle2d pixels, safe;
        compute_window_bounds(i, 2, &pixels, &safe);
        assert(pixels.x0 == views[i].x0 + 20 && pixels.x1 == views[i].x1 + 20);
        assert(pixels.y0 == views[i].y0 + 10 && pixels.y1 == views[i].y1 + 10);
        assert(safe.x0 == pixels.x0 + 4 && safe.x1 == pixels.x1 - 4);
        assert(safe.y0 == pixels.y0 + 4 && safe.y1 == pixels.y1 - 4);
    }
    /* A frame sized to the views stacks over the whole screen, not the game's frame bounds. */
    of_views = 1;
    assert(duo_view_bounds_stack(1, 960, 480, 678.0f / 466, 466.0f / 339, views));
    for (int i = 0; i < 2; i++) {
        rectangle2d pixels, safe;
        compute_window_bounds(i, 2, &pixels, &safe);
        assert(pixels.x0 == views[i].x0 && pixels.x1 == views[i].x1);
        assert(pixels.y0 == views[i].y0 && pixels.y1 == views[i].y1);
    }
    of_views = 0;
    assert(duo_view_bounds_stack(1, 920, 460, 678.0f / 466, 466.0f / 339, views));
    for (int hud = 0; hud < 2; hud++) {
        xbox_hud = hud;
        for (int count = 1; count <= 4; count++) {
            if (count == 2) continue;
            for (int i = 0; i < count; i++) {
                rectangle2d off_pixels, off_safe, on_pixels, on_safe;
                aspects_active = 0;
                compute_window_bounds(i, count, &off_pixels, &off_safe);
                aspects_active = 1;
                compute_window_bounds(i, count, &on_pixels, &on_safe);
                assert(!memcmp(&off_pixels, &on_pixels, sizeof(off_pixels)));
                assert(!memcmp(&off_safe, &on_safe, sizeof(off_safe)));
            }
        }
    }
    aspects_active = 0;
    xbox_hud = 1;
    rectangle2d pixels, safe;
    compute_window_bounds(0, 2, &pixels, &safe);
    assert(pixels.x0 == 0 && pixels.x1 == 960 && pixels.y0 == 0 && pixels.y1 == 240);
    assert(safe.x0 == 20 && safe.x1 == 936 && safe.y0 == 10 && safe.y1 == 236);
}

int main(void)
{
    check_window_bounds();
    halo_render_scene_begin(0, 0, 0, 960, 240);
    assert(scene_views_now == 1 && native_scene && duo_player_views_count == 0);
    enabled = 1;
    halo_render_scene_begin(1, 0, 0, 960, 480); /* A mirror must not count. */
    assert(!native_scene && duo_player_views_count == 0);
    halo_render_scene_begin(0, 0, 0, 960, 240);
    halo_render_scene_begin(0, 0, 240, 960, 480);
    const float expected[] = {0, 0, 1, 0.5, 0, 0.5, 1, 0.5};
    assert(duo_player_views_count == 2);
    assert(!memcmp(duo_player_views, expected, sizeof(expected)));
    /* A third view invalidates eligibility and cannot overrun the two crops. */
    halo_render_scene_begin(0, 0, 0, 960, 480);
    assert(duo_player_views_count == 3);
    assert(!memcmp(duo_player_views, expected, sizeof(expected)));
    /* Send the shaped windows through the actual scene observation hook. */
    struct duo_view_bounds views[2];
    assert(duo_view_bounds_stack(1, 960, 480, 678.0 / 466, 466.0 / 339, views));
    duo_player_views_count = 0;
    for (int i = 0; i < 2; i++)
        halo_render_scene_begin(0, views[i].x0, views[i].y0, views[i].x1, views[i].y1);
    assert(host_duo_dual_viewports_valid(duo_player_views_count, duo_player_views));
    for (int i = 0; i < 2; i++) {
        assert(duo_player_views[4*i] == (float)views[i].x0 / 960);
        assert(duo_player_views[4*i+3] == (float)(views[i].y1-views[i].y0) / 480);
    }
    puts("duo viewport observation: passed");
    return 0;
}
