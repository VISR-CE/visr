#include "host_posture_layout.h"
#include "host_menu_pointer.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

/* A player with only the screen must be able to leave every menu: in every posture, with and without an external
   display, a click on the picture is the menus' click at that point of the picture, whether a finger, a mouse or a
   script makes it, and one anywhere else (the fold, the flat half with PAUSE) is not the menus'. */
enum { FINGER, MOUSE, SCRIPT, SOURCES };
static void click(struct host_menu_pointer *m, int source, float x, float y)
{
    if (source == FINGER) {
        host_menu_pointer_touch_begin(m, 1, x, y);
        host_menu_pointer_touch_end(m, 1);
    } else if (source == MOUSE) {
        host_menu_pointer_device_move(m, x, y);
        host_menu_pointer_device_button(m, 1, x, y);
        host_menu_pointer_device_button(m, 0, x, y);
    } else {
        host_menu_pointer_device_move(m, x, y);
        host_menu_pointer_device_click(m, 0, x, y);
    }
}
/* clicks all over a window whose picture is at `part` (null: the whole window) */
static void clicks_on_picture(const struct host_picture_place *part, float width, float height)
{
    for (int source = 0; source < SOURCES; ++source) {
        struct host_menu_pointer m;
        struct host_ui_pointer out;
        int clicks = 0, refused = 0;
        memset(&m, 0, sizeof m);
        host_menu_pointer_set_menus(&m, 1);
        host_menu_pointer_set_window(&m, width, height, 2007, 2880, part);
        for (float y = 1; y < height; y += 37)
            for (float x = 1; x < width; x += 31) {
                float px = x - (part ? part->left : 0), py = y - (part ? part->top : 0);
                int on = !part || (px >= 0 && py >= 0 && px < part->width && py < part->height);
                click(&m, source, x, y);
                host_menu_pointer_read(&m, &out);
                assert(out.left_clicks == on && !out.held);
                assert(out.moved == on);
                ++*(on ? &clicks : &refused);
                if (!on) continue;
                assert(out.click_x == px && out.click_y == py && out.x == px && out.y == py);
                assert(out.surface_width == (part ? part->width : width));
                assert(out.surface_height == (part ? part->height : height));
                assert(out.drawable_width == (part ? part->drawable_width : 2007));
                assert(out.drawable_height == (part ? part->drawable_height : 2880));
            }
        assert(clicks > 20 && (refused > 20) == (part != NULL));
        if (!part) continue;
        /* a press on the picture may be dragged off it, and its release there is no click */
        host_menu_pointer_device_button(&m, 1, part->left + 5, part->top + 5);
        host_menu_pointer_device_move(&m, part->left + 5, part->top + part->height + 40);
        host_menu_pointer_read(&m, &out);
        assert(out.held && out.y == part->height + 40);
        host_menu_pointer_device_button(&m, 0, part->left + 5, part->top + part->height + 40);
        host_menu_pointer_read(&m, &out);
        assert(!out.held && !out.left_clicks);
        /* a right click and a focus report off the picture are not the menus' either */
        host_menu_pointer_device_report(&m, part->left + 7, part->top + 7);
        host_menu_pointer_device_report(&m, part->left + 7, part->top + part->height + 1);
        host_menu_pointer_device_click(&m, 1, part->left + 7, part->top + part->height + 1);
        host_menu_pointer_read(&m, &out);
        assert(out.y == 7 && !out.right_clicks);
    }
}
static void menu_clicks_in_every_posture(void)
{
    const double width = 669, height = 960;
    int folded_seen = 0, buttons_seen = 0;
    for (int p = HOST_POSTURE_FLAT; p <= HOST_POSTURE_CLOSED; ++p)
        for (int bits = 0; bits < 32; ++bits) {
            int enabled = bits & 1, divided = bits >> 1 & 1, companion = bits >> 2 & 1, metal = bits >> 3 & 1;
            double bottom = bits >> 4 ? 450 : 55;   /* no room for PAUSE */
            struct host_posture_snapshot posture = {p, 7, {0, 0, width, 475}};
            struct host_hinge_snapshot hinge = {.division_active = divided, .division_y = 475,
                .division_width = width, .division_height = 10, .generation = 4};
            struct host_posture_insets safe = {55, 55, bottom, 55};
            struct host_posture_layout l = host_posture_layout_make(enabled, posture, hinge, width, height, safe, 3);
            int folded = host_posture_picture_folded(&l, companion, metal);
            assert(folded == (p == HOST_POSTURE_LAPTOP_L && enabled && divided && !companion && metal));
            struct host_picture_place part = {(float)l.upper_half.x, (float)l.upper_half.y, (float)l.upper_half.width,
                (float)l.upper_half.height, 2007, 1425};
            clicks_on_picture(folded ? &part : NULL, (float)width, (float)height);
            if (!folded) continue;
            ++folded_seen;
            if (l.pause_button.width <= 0) continue;
            ++buttons_seen;
            assert(l.pause_button.y >= part.top + part.height);
        }
    assert(folded_seen && buttons_seen && buttons_seen < folded_seen);
    /* a picture that does not share the window's corner */
    struct host_picture_place inset = {40, 30, 400, 300, 1200, 900};
    clicks_on_picture(&inset, (float)width, (float)height);
}

/* A press belongs to the picture it was made on. The picture moves within the window (a phone is folded or opened, or
   its fold moves) while a finger or a button is down, or before a click was read: nothing on the new picture is
   clicked. A new size of the whole window, or a new resolution, moves nothing. */
static void presses_across_a_moved_picture(void)
{
    static const struct host_picture_place upper = {0, 0, 669, 475, 2007, 1425}, moved = {0, 0, 669, 465, 2007, 1395},
        sharper = {0, 0, 669, 475, 1338, 950}, inset = {40, 30, 669, 475, 2007, 1425};
    static const struct { const struct host_picture_place *from, *to; float width; int kept; } changes[] = {
        {NULL, &upper, 669, 0}, {&upper, NULL, 669, 0}, {&upper, &moved, 669, 0}, {&upper, &inset, 669, 0},
        {&upper, &upper, 669, 1}, {&upper, &sharper, 669, 1}, {NULL, NULL, 669, 1}, {NULL, NULL, 700, 1},
    };
    for (unsigned i = 0; i < sizeof changes / sizeof *changes; ++i)
        for (int source = 0; source < SOURCES; ++source) {
            struct host_menu_pointer m;
            struct host_ui_pointer out;
            memset(&m, 0, sizeof m);
            host_menu_pointer_set_menus(&m, 1);
            host_menu_pointer_set_window(&m, 669, 960, 2007, 2880, changes[i].from);
            if (source == FINGER) host_menu_pointer_touch_begin(&m, 1, 300, 200);
            else if (source == MOUSE) host_menu_pointer_device_button(&m, 1, 300, 200);
            else click(&m, SCRIPT, 300, 200);
            host_menu_pointer_set_window(&m, changes[i].width, 960, 2007, 2880, changes[i].to);
            if (source == FINGER) host_menu_pointer_touch_end(&m, 1);
            else if (source == MOUSE) host_menu_pointer_device_button(&m, 0, 300, 200);
            host_menu_pointer_read(&m, &out);
            assert(out.left_clicks == changes[i].kept && !out.held);
            /* the next press is an ordinary one */
            host_menu_pointer_set_window(&m, changes[i].width, 960, 2007, 2880, changes[i].to);
            click(&m, source, 310, 210);
            host_menu_pointer_read(&m, &out);
            assert(out.left_clicks == 1);
        }
}

int main(void)
{
    presses_across_a_moved_picture();
    menu_clicks_in_every_posture();
    struct host_posture_snapshot posture = {HOST_POSTURE_LAPTOP_L, 7, {0, 0, 669, 475}};
    struct host_hinge_snapshot hinge = {.division_active = 1, .division_y = 475,
        .division_width = 669, .division_height = 10, .generation = 4};
    struct host_posture_insets safe = {55, 55, 55, 55};
    struct host_posture_layout l = host_posture_layout_make(1, posture, hinge, 669, 960, safe, 3);
    assert(l.laptop && l.upper_half.width == 669 && l.upper_half.height == 475);
    assert(l.flat_half.y == 485 && l.flat_half.height == 475);
    assert(l.backdrop.y == 475 && l.backdrop.height == 485);
    assert(l.pause_button.width == 44 && l.pause_button.height == 44);
    assert(l.pause_button.x >= safe.left && l.pause_button.x + 44 <= 669 - safe.right);
    assert(l.pause_button.y >= 485 && l.pause_button.y + 44 <= 960 - safe.bottom);
    assert(l.safe_area.top == 55 && l.scale == 3 && l.hinge.generation == 4);
    struct host_posture_layout old = l;
    hinge.angle = 1.8; ++hinge.generation;
    l = host_posture_layout_make(1, posture, hinge, 669, 960, safe, 3);
    assert(!host_posture_layout_changed(&old, &l));
    hinge.division_height = 20;
    l = host_posture_layout_make(1, posture, hinge, 669, 960, safe, 3);
    assert(host_posture_layout_changed(&old, &l) && l.flat_half.y == 495);
    safe.bottom = 80;
    l = host_posture_layout_make(1, posture, hinge, 669, 960, safe, 3);
    assert(host_posture_layout_changed(&old, &l));
    for (int p = HOST_POSTURE_FLAT; p <= HOST_POSTURE_CLOSED; ++p) {
        if (p == HOST_POSTURE_LAPTOP_L) continue;
        posture.posture = p;
        l = host_posture_layout_make(1, posture, hinge, 669, 960, safe, 3);
        assert(!l.laptop && l.upper_half.height == 960 && !l.flat_half.height);
        assert(host_posture_layout_changed(&old, &l));
    }
    posture.posture = HOST_POSTURE_LAPTOP_L;
    l = host_posture_layout_make(0, posture, hinge, 669, 960, safe, 3);
    assert(!l.laptop && l.upper_half.height == 960);
    hinge.division_y = NAN;
    l = host_posture_layout_make(1, posture, hinge, 669, 960, safe, 3);
    assert(!l.laptop);
    hinge.division_y = 475; hinge.division_height = 10;
    l = host_posture_layout_make(1, posture, hinge, 669, 500, safe, 3);
    assert(l.laptop && !l.pause_button.width);
    l = host_posture_layout_make(1, posture, hinge, 669, 0, safe, 3);
    assert(!l.laptop);
    /* G: with a controller, or no room for a 44 pt target, the flat half is empty */
    for (int laptop = 0; laptop < 2; laptop++)
        for (int controller = 0; controller < 2; controller++)
            for (int size = 0; size <= 88; size += 44) {
                assert(host_touch_posture_pause_shown(laptop, controller, size, 44) == (laptop && !controller && size >= 44));
                assert(host_touch_posture_pause_shown(laptop, controller, 44, size) == (laptop && !controller && size >= 44));
            }
    puts("PASS: posture picture, fold backdrop, flat region, safe pause target, layout cancellation, and menu clicks in every posture");
    return 0;
}
