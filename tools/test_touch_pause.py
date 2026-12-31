"""Execute the production touch reader with short taps, held axes and menu changes."""

from pathlib import Path
import subprocess
import tempfile
from unittest import SkipTest

from probekit import cc
from probekit import source as probe_source

ROOT = Path(__file__).resolve().parents[1]


FAKE_SDL = r'''
#pragma once
#include <stdbool.h>
#include <stdlib.h>
typedef int SDL_JoystickID;
typedef int SDL_GamepadButton, SDL_GamepadAxis;
typedef enum { SDL_GAMEPAD_TYPE_UNKNOWN, SDL_GAMEPAD_TYPE_STANDARD } SDL_GamepadType;
typedef struct SDL_Gamepad { int id; int axes[6]; unsigned char buttons[32]; } SDL_Gamepad;
static SDL_JoystickID SDL_GetGamepadID(SDL_Gamepad *pad);
static SDL_Gamepad *SDL_GetGamepadFromID(SDL_JoystickID id);
static __attribute__((unused)) SDL_JoystickID *SDL_GetGamepads(int *count) { *count = 0; return NULL; }
static __attribute__((unused)) SDL_Gamepad *SDL_OpenGamepad(SDL_JoystickID id) { return SDL_GetGamepadFromID(id); }
static __attribute__((unused)) void SDL_free(void *memory) { free(memory); }
static __attribute__((unused)) SDL_GamepadType SDL_GetGamepadTypeForID(SDL_JoystickID id) { (void)id; return SDL_GAMEPAD_TYPE_STANDARD; }
static __attribute__((unused)) void SDL_LockJoysticks(void) {}
static __attribute__((unused)) void SDL_UnlockJoysticks(void) {}
static int SDL_GetHintBoolean(const char *name, int fallback);
static int SDL_GetGamepadButton(SDL_Gamepad *pad, int button);
static int SDL_GetGamepadAxis(SDL_Gamepad *pad, int axis);
'''


def test_paused_touch_input_and_shared_hardware():
    source = (ROOT / "port/ios/host/host_touch.m").read_text()
    start = source.find("static int touch_menu_up(")
    if start < 0:
        start = source.index("int host_ios_gamepad_axis(")
    end = source.index("\nvoid host_ios_touch_frame(", start)
    reader = source[start:end]
    setters = source[source.index("static void button_state("):source.index("void host_ios_touch_initialize(")]
    latches = "\n".join(line for line in source.splitlines()
                        if line.startswith("static struct host_touch_latch "))
    frame_start = source.index("void host_ios_touch_frame(")
    reset_end = source.index("\nvoid host_touch_replay_active(", frame_start)
    frame_reset = source[frame_start:reset_end]
    glyph_state = next(line for line in source.splitlines()
                       if line.startswith("static atomic_int glyph_touch_active"))
    primary_pad = next(line for line in source.splitlines() if line.startswith("static SDL_Gamepad *primary_pad("))
    pause = probe_source.inline("port/ios/host/host_touch.m", "host_ios_touch_pause")
    gate = "\n".join(probe_source.inline("port/ios/host/host_auto_pause.c", name)
                     for name in ("granted_press", "host_lifecycle_pause_frame", "host_lifecycle_pause_request"))
    gate_read = probe_source.inline("port/ios/host/host_auto_pause.c", "host_auto_pause_read")
    if not cc.available():
        raise SkipTest("A C compiler is required for the touch pause probe")
    harness = r'''
#include <assert.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>
#include "host_touch_replay.h"
#include "host_touch_latch.h"
#include <math.h>
typedef int BOOL;
typedef short Sint16;
enum { NO, YES };
enum { SDL_GAMEPAD_BUTTON_SOUTH, SDL_GAMEPAD_BUTTON_EAST, SDL_GAMEPAD_BUTTON_WEST, SDL_GAMEPAD_BUTTON_NORTH,
       SDL_GAMEPAD_BUTTON_BACK, SDL_GAMEPAD_BUTTON_GUIDE, SDL_GAMEPAD_BUTTON_START,
       SDL_GAMEPAD_BUTTON_LEFT_STICK, SDL_GAMEPAD_BUTTON_RIGHT_STICK, SDL_GAMEPAD_BUTTON_LEFT_SHOULDER,
       SDL_GAMEPAD_BUTTON_RIGHT_SHOULDER, SDL_GAMEPAD_BUTTON_DPAD_UP, SDL_GAMEPAD_BUTTON_DPAD_DOWN,
       SDL_GAMEPAD_BUTTON_DPAD_LEFT, SDL_GAMEPAD_BUTTON_DPAD_RIGHT, SDL_GAMEPAD_BUTTON_MISC1,
       SDL_GAMEPAD_BUTTON_RIGHT_PADDLE1, SDL_GAMEPAD_BUTTON_LEFT_PADDLE1, SDL_GAMEPAD_BUTTON_RIGHT_PADDLE2,
       SDL_GAMEPAD_BUTTON_LEFT_PADDLE2, SDL_GAMEPAD_BUTTON_TOUCHPAD, SDL_GAMEPAD_BUTTON_MISC2,
       SDL_GAMEPAD_BUTTON_MISC3, SDL_GAMEPAD_BUTTON_MISC4, SDL_GAMEPAD_BUTTON_MISC5,
       SDL_GAMEPAD_BUTTON_MISC6, SDL_GAMEPAD_BUTTON_COUNT };
__GLYPH_STATE__
enum { SDL_GAMEPAD_AXIS_LEFTX, SDL_GAMEPAD_AXIS_LEFTY, SDL_GAMEPAD_AXIS_RIGHTX,
       SDL_GAMEPAD_AXIS_RIGHTY, SDL_GAMEPAD_AXIS_LEFT_TRIGGER, SDL_GAMEPAD_AXIS_RIGHT_TRIGGER, SDL_GAMEPAD_AXIS_COUNT };
__LATCHES__
static struct host_touch_replay_gate replay_gate;
static int paused, sheet_up, audio_panel_up;
/* the real host_gamepad_merge.h (over the fake SDL3/SDL.h below): the touch pad is id 1, the hardware controller 2 */
#include "host_gamepad_merge.h"
static struct host_gamepad_merge merge = {.virtual_id = 1};
/* fake: reports the sheet state each case sets */
static int host_window_up(void) { return sheet_up; }
/* fake: reports the audio panel state each case sets */
static int host_audio_output_up(void) { return audio_panel_up; }
static SDL_Gamepad touch = {1, {12000, -18000, 14000, -20000, 9000, 15000}, {0}};
static SDL_Gamepad hardware = {2, {-24000, 26000, -28000, 30000, 18000, 21000}, {0}};
static int SDL_GetGamepadButton(SDL_Gamepad *pad, int button) { return pad->buttons[button]; }
static SDL_JoystickID SDL_GetGamepadID(SDL_Gamepad *pad) { return pad->id; }
static int SDL_GetGamepadAxis(SDL_Gamepad *pad, int axis) { return pad->axes[axis]; }
static SDL_Gamepad *SDL_GetGamepadFromID(SDL_JoystickID id) { assert(id == 2); return &hardware; }
/* fake: the latch (host_pad_latch.h, tested by pad_latch_probe.c) with no press waiting */
int host_pad_button(SDL_Gamepad *pad, int button) { return SDL_GetGamepadButton(pad, button); }
/* fake: as above, for the triggers */
int host_pad_axis(SDL_Gamepad *pad, int axis) { return SDL_GetGamepadAxis(pad, axis); }
/* fake: nothing is ever waiting */
void host_pad_latch_reset(void) {}
/* fake: the one hardware controller there is has nobody to be ordered against */
int host_pad_used(uint32_t id) { (void)id; return 0; }
__PRIMARY_PAD__
static int __attribute__((unused)) SDL_GetHintBoolean(const char *name, int fallback) {
    assert(!strcmp(name, "VISR_PAUSE_MENU")); (void)fallback; return paused;
}
static SDL_Gamepad *touch_joystick = &touch;
static void SDL_SetJoystickVirtualButton(SDL_Gamepad *pad, int button, int down) { pad->buttons[button] = down; }
static void SDL_SetJoystickVirtualAxis(SDL_Gamepad *pad, int axis, Sint16 value) {
    /* SDL maps the virtual joystick's signed trigger range to 0..32767. */
    pad->axes[axis] = axis >= SDL_GAMEPAD_AXIS_LEFT_TRIGGER ? (value + 32767) / 2 : value;
}
static float warp_look[2];
/* fake: the turn warp's copy of the look stick (host_turn_warp.m) */
void host_turn_warp_touch_look(int axis, float value) { warp_look[axis] = value; }
#include "host_auto_pause.h"
static struct host_auto_pause auto_pause;
static int start_does = HOST_AUTO_PAUSE_STOPS;
/* fake: what Start would do now, as each case sets it (the guest's halo_external_pause_allowed) */
int halo_external_pause_allowed(void) { return start_does; }
__GATE_READ__
__SETTERS__
__READER__
__FRAME_RESET__
__PAUSE__
__GATE__
/* every button, as sdl_gamepad_state reads the pad */
static unsigned pad_read(void) {
    unsigned down = 0;
    for (int b = 0; b < SDL_GAMEPAD_BUTTON_COUNT; b++) down |= (unsigned)host_ios_gamepad_button(&touch, b) << b;
    return down;
}
int main(void) {
    for (int axis = 0; axis < 6; axis++)
        assert(host_ios_gamepad_axis(&touch, axis) == touch.axes[axis]);
    paused = 1;
    /* The sticks reach the menu (the guest drops the player's movement and
       look behind an open menu); fire and grenade, the triggers, do not. */
    for (int axis = 0; axis < 4; axis++)
        assert(host_ios_gamepad_axis(&touch, axis) == touch.axes[axis]);
    assert(host_ios_gamepad_axis(&touch, 4) == 0);
    assert(host_ios_gamepad_axis(&touch, 5) == 0);
    merge.primary = 2;
    for (int axis = 0; axis < 6; axis++) {
        assert(host_ios_gamepad_axis(&touch, axis) == hardware.axes[axis]);
        assert(host_ios_gamepad_axis(&hardware, axis) == hardware.axes[axis]);
    }
    assert(atomic_load(&glyph_touch_active) == 0);
    paused = 0; merge.primary = 0;
    for (int axis = 0; axis < 6; axis++)
        assert(host_ios_gamepad_axis(&touch, axis) == touch.axes[axis]);
    atomic_store(&replay_gate.active, 1);
    for (int axis = 0; axis < 6; axis++)
        assert(host_ios_gamepad_axis(&touch, axis) == 0);
    merge.primary = 2; paused = 1;
    for (int axis = 0; axis < 6; axis++)
        assert(host_ios_gamepad_axis(&touch, axis) == hardware.axes[axis]);

    /* Buttons: every touch button down; hardware idle. */
    merge.primary = 0; atomic_store(&replay_gate.active, 0);
    for (int b = 0; b < SDL_GAMEPAD_BUTTON_COUNT; b++) touch.buttons[b] = 1;
    paused = 0;
    for (int b = 0; b < SDL_GAMEPAD_BUTTON_COUNT; b++)
        assert(host_ios_gamepad_button(&touch, b) == 1);
    paused = 1;
    for (int b = 0; b < SDL_GAMEPAD_BUTTON_COUNT; b++) {
        int menu = b == SDL_GAMEPAD_BUTTON_SOUTH || b == SDL_GAMEPAD_BUTTON_EAST || b == SDL_GAMEPAD_BUTTON_START ||
            b == SDL_GAMEPAD_BUTTON_DPAD_UP || b == SDL_GAMEPAD_BUTTON_DPAD_DOWN ||
            b == SDL_GAMEPAD_BUTTON_DPAD_LEFT || b == SDL_GAMEPAD_BUTTON_DPAD_RIGHT;
        /* Reload/use, weapon switch, crouch, zoom, flashlight and grenade switch must not reach the game. */
        assert(host_ios_gamepad_button(&touch, b) == menu);
    }
    /* Hardware buttons still merge into the shared pad while paused. */
    merge.primary = 2; touch.buttons[SDL_GAMEPAD_BUTTON_WEST] = 0;
    hardware.buttons[SDL_GAMEPAD_BUTTON_WEST] = 1;
    assert(host_ios_gamepad_button(&touch, SDL_GAMEPAD_BUTTON_WEST) == 1);
    merge.primary = 0;
    /* The pause button still works from touch while a menu is up. */
    touch.buttons[SDL_GAMEPAD_BUTTON_START] = 0; host_ios_touch_pause();
    assert(host_ios_gamepad_button(&touch, SDL_GAMEPAD_BUTTON_START) == 1);
    /* A released tap survives event polls until a read, then all reads in
       that input frame agree. Removing the latch must fail these checks. */
    host_ios_touch_reset(); paused = 0;
    for (int b = 0; b < SDL_GAMEPAD_BUTTON_COUNT; b++) {
        button_state(b, YES); button_state(b, NO);
        host_ios_touch_frame(); host_ios_touch_frame();
        assert(host_ios_gamepad_button(&touch, b) == 1);
        assert(host_ios_gamepad_button(&touch, b) == 1);
        host_ios_touch_frame();
        assert(host_ios_gamepad_button(&touch, b) == 0);
    }
    for (int axis = SDL_GAMEPAD_AXIS_LEFT_TRIGGER; axis <= SDL_GAMEPAD_AXIS_RIGHT_TRIGGER; axis++) {
        axis_state(axis, 1); axis_state(axis, -1);
        host_ios_touch_frame();
        assert(host_ios_gamepad_axis(&touch, axis) == 32767);
        assert(host_ios_gamepad_axis(&touch, axis) == 32767);
        host_ios_touch_frame();
        assert(host_ios_gamepad_axis(&touch, axis) == 0);
    }
    /* Every one-shot button a host hands the pad, read as the guest reads it (xinput_sdl.c's XInputGetState): the whole
       pad for the prompts' glyphs, then the whole pad for the game, in one input frame. The game's read must see it,
       and the next frame must not. Bug class: a press consumed by a read that is not the game's. The last one is the
       flat half's PAUSE (and the pause when an external display goes away). */
    for (int b = 0; b <= SDL_GAMEPAD_BUTTON_COUNT; b++) {
        int button = b == SDL_GAMEPAD_BUTTON_COUNT ? SDL_GAMEPAD_BUTTON_START : b;
        if (b == SDL_GAMEPAD_BUTTON_COUNT) host_ios_touch_pause();
        else { button_state(b, YES); button_state(b, NO); }
        host_ios_touch_frame(); host_ios_touch_frame();
        (void)pad_read();
        assert(pad_read() == 1u << button);
        host_ios_touch_frame();
        assert(pad_read() == 0);
    }
    /* A share sheet keeps the pause of a display lost under it; the reads under it are not the pad's. */
    host_ios_touch_pause(); sheet_up = 1; host_ios_touch_frame(); sheet_up = 0; host_ios_touch_frame();
    (void)pad_read();
    assert(pad_read() == 1u << SDL_GAMEPAD_BUTTON_START);
    host_ios_touch_frame();
    assert(pad_read() == 0);
    /* Letting go of the touches keeps the host's press, whichever comes first: the app resigning asks for both in
       one turn of the run loop. Start reads pressed for one frame, once. */
    assert(host_ios_touch_pause()); host_ios_touch_reset();
    assert(pad_read() == 1u << SDL_GAMEPAD_BUTTON_START);
    assert(pad_read() == 1u << SDL_GAMEPAD_BUTTON_START);
    host_ios_touch_frame();
    assert(pad_read() == 0);
    host_ios_touch_reset(); assert(host_ios_touch_pause());
    assert(pad_read() == 1u << SDL_GAMEPAD_BUTTON_START);
    host_ios_touch_frame();
    assert(pad_read() == 0);
    host_ios_touch_frame();
    assert(pad_read() == 0);
    /* A replay drops it, and refuses one made under it. */
    assert(host_ios_touch_pause()); touch_replay_reset();
    assert(pad_read() == 0);
    atomic_store(&replay_gate.active, 1); assert(!host_ios_touch_pause());
    atomic_store(&replay_gate.active, 0);
    assert(pad_read() == 0);
    /* The host's own request (host_lifecycle.m) reaches Start only where a press does as much as the caller needs.
       A game Start stops: the scene losing its place pauses it, and the touches let go in the same turn. */
    host_lifecycle_pause_frame(HOST_AUTO_PAUSE_STOPS);
    assert(host_lifecycle_pause_request(HOST_AUTO_PAUSE_STOPS)); host_ios_touch_reset();
    assert(pad_read() == 1u << SDL_GAMEPAD_BUTTON_START);
    host_ios_touch_frame();
    assert(pad_read() == 0);
    host_lifecycle_pause_frame(HOST_AUTO_PAUSE_STOPS); /* not taken yet: no second press */
    assert(!host_lifecycle_pause_request(HOST_AUTO_PAUSE_STOPS));
    assert(pad_read() == 0);
    host_lifecycle_pause_frame(0);
    host_ios_touch_reset(); host_lifecycle_pause_frame(HOST_AUTO_PAUSE_STOPS); /* the other order */
    assert(host_lifecycle_pause_request(HOST_AUTO_PAUSE_STOPS));
    assert(pad_read() == 1u << SDL_GAMEPAD_BUTTON_START);
    host_ios_touch_frame();
    assert(pad_read() == 0);
    host_lifecycle_pause_frame(0);
    /* A network game goes on under its menu: left alone by a caller that wants the game stopped, and the level is
       still there for one that only wants the menu (a display unplugged). */
    host_lifecycle_pause_frame(HOST_AUTO_PAUSE_MENU);
    assert(!host_lifecycle_pause_request(HOST_AUTO_PAUSE_STOPS));
    assert(pad_read() == 0);
    assert(host_lifecycle_pause_request(HOST_AUTO_PAUSE_MENU));
    assert(pad_read() == 1u << SDL_GAMEPAD_BUTTON_START);
    host_ios_touch_frame();
    assert(pad_read() == 0);
    /* A press the host was granted is read with what Start would do now. The game went online, or into a menu,
       before the read (a sheet was up, say): the press is dropped unread, and it opens nothing. */
    host_lifecycle_pause_frame(0);
    host_lifecycle_pause_frame(HOST_AUTO_PAUSE_STOPS);
    assert(host_lifecycle_pause_request(HOST_AUTO_PAUSE_STOPS));
    start_does = HOST_AUTO_PAUSE_MENU;
    assert(pad_read() == 0);
    host_ios_touch_frame();
    assert(pad_read() == 0);
    host_lifecycle_pause_frame(HOST_AUTO_PAUSE_STOPS);
    assert(host_lifecycle_pause_request(HOST_AUTO_PAUSE_STOPS));
    start_does = 0;
    assert(pad_read() == 0);
    host_ios_touch_frame();
    /* the player's own press was granted by nobody: it is read whatever Start would do */
    assert(host_ios_touch_pause());
    assert(pad_read() == 1u << SDL_GAMEPAD_BUTTON_START);
    host_ios_touch_frame();
    assert(pad_read() == 0);
    start_does = HOST_AUTO_PAUSE_STOPS;
    host_lifecycle_pause_frame(0);
    /* A menu, loading or a cutscene: nothing. */
    host_lifecycle_pause_frame(0);
    assert(!host_lifecycle_pause_request(HOST_AUTO_PAUSE_MENU));
    assert(!host_lifecycle_pause_request(HOST_AUTO_PAUSE_STOPS));
    assert(pad_read() == 0);
    /* Under a replay the request says it did not press. */
    host_lifecycle_pause_frame(HOST_AUTO_PAUSE_STOPS);
    atomic_store(&replay_gate.active, 1);
    assert(!host_lifecycle_pause_request(HOST_AUTO_PAUSE_STOPS));
    atomic_store(&replay_gate.active, 0);
    assert(pad_read() == 0);
    host_lifecycle_pause_frame(0);
    /* A new press after a read must survive the next poll even if it was
       released before that poll. */
    button_state(SDL_GAMEPAD_BUTTON_SOUTH, YES); button_state(SDL_GAMEPAD_BUTTON_SOUTH, NO);
    assert(host_ios_gamepad_button(&touch, SDL_GAMEPAD_BUTTON_SOUTH) == 1);
    button_state(SDL_GAMEPAD_BUTTON_SOUTH, YES); button_state(SDL_GAMEPAD_BUTTON_SOUTH, NO);
    host_ios_touch_frame();
    assert(host_ios_gamepad_button(&touch, SDL_GAMEPAD_BUTTON_SOUTH) == 1);
    host_ios_touch_frame();
    assert(host_ios_gamepad_button(&touch, SDL_GAMEPAD_BUTTON_SOUTH) == 0);
    /* Held input continues through later frames using SDL's real state. */
    button_state(SDL_GAMEPAD_BUTTON_SOUTH, YES);
    axis_state(SDL_GAMEPAD_AXIS_RIGHT_TRIGGER, 1);
    for (int frame = 0; frame < 3; frame++) {
        assert(host_ios_gamepad_button(&touch, SDL_GAMEPAD_BUTTON_SOUTH) == 1);
        assert(host_ios_gamepad_axis(&touch, SDL_GAMEPAD_AXIS_RIGHT_TRIGGER) == 32767);
        host_ios_touch_frame();
    }
    button_state(SDL_GAMEPAD_BUTTON_SOUTH, NO);
    axis_state(SDL_GAMEPAD_AXIS_RIGHT_TRIGGER, -1);
    assert(host_ios_gamepad_button(&touch, SDL_GAMEPAD_BUTTON_SOUTH) == 0);
    assert(host_ios_gamepad_axis(&touch, SDL_GAMEPAD_AXIS_RIGHT_TRIGGER) == 0);

    /* A pause menu drops pending presses it does not read, so reload or fire
       tapped over it does not act when it closes; menu buttons stay latched.
       Replay blocking does not consume a pending press. Reset clears both
       pending and seen presses, and replay-blocked delivery must never
       create one. */
    button_state(SDL_GAMEPAD_BUTTON_WEST, YES); button_state(SDL_GAMEPAD_BUTTON_WEST, NO);
    axis_state(SDL_GAMEPAD_AXIS_LEFT_TRIGGER, 1); axis_state(SDL_GAMEPAD_AXIS_LEFT_TRIGGER, -1);
    button_state(SDL_GAMEPAD_BUTTON_SOUTH, YES); button_state(SDL_GAMEPAD_BUTTON_SOUTH, NO);
    paused = 1;
    assert(host_ios_gamepad_button(&touch, SDL_GAMEPAD_BUTTON_WEST) == 0);
    assert(host_ios_gamepad_axis(&touch, SDL_GAMEPAD_AXIS_LEFT_TRIGGER) == 0);
    host_ios_touch_frame(); host_ios_touch_frame();
    assert(host_ios_gamepad_button(&touch, SDL_GAMEPAD_BUTTON_SOUTH) == 1);
    host_ios_touch_frame(); paused = 0;
    assert(host_ios_gamepad_button(&touch, SDL_GAMEPAD_BUTTON_WEST) == 0);
    assert(host_ios_gamepad_axis(&touch, SDL_GAMEPAD_AXIS_LEFT_TRIGGER) == 0);
    assert(host_ios_gamepad_button(&touch, SDL_GAMEPAD_BUTTON_SOUTH) == 0);
    button_state(SDL_GAMEPAD_BUTTON_WEST, YES); button_state(SDL_GAMEPAD_BUTTON_WEST, NO);
    axis_state(SDL_GAMEPAD_AXIS_LEFT_TRIGGER, 1); axis_state(SDL_GAMEPAD_AXIS_LEFT_TRIGGER, -1);
    atomic_store(&replay_gate.active, 1);
    assert(host_ios_gamepad_button(&touch, SDL_GAMEPAD_BUTTON_WEST) == 0);
    assert(host_ios_gamepad_axis(&touch, SDL_GAMEPAD_AXIS_LEFT_TRIGGER) == 0);
    host_ios_touch_frame(); atomic_store(&replay_gate.active, 0);
    assert(host_ios_gamepad_button(&touch, SDL_GAMEPAD_BUTTON_WEST) == 1);
    assert(host_ios_gamepad_axis(&touch, SDL_GAMEPAD_AXIS_LEFT_TRIGGER) == 32767);
    button_state(SDL_GAMEPAD_BUTTON_NORTH, YES); button_state(SDL_GAMEPAD_BUTTON_NORTH, NO);
    axis_state(SDL_GAMEPAD_AXIS_RIGHT_TRIGGER, 1); axis_state(SDL_GAMEPAD_AXIS_RIGHT_TRIGGER, -1);
    host_ios_touch_reset();
    assert(host_ios_gamepad_button(&touch, SDL_GAMEPAD_BUTTON_WEST) == 0);
    assert(host_ios_gamepad_button(&touch, SDL_GAMEPAD_BUTTON_NORTH) == 0);
    assert(host_ios_gamepad_axis(&touch, SDL_GAMEPAD_AXIS_LEFT_TRIGGER) == 0);
    assert(host_ios_gamepad_axis(&touch, SDL_GAMEPAD_AXIS_RIGHT_TRIGGER) == 0);
    atomic_store(&replay_gate.active, 1);
    button_state(SDL_GAMEPAD_BUTTON_SOUTH, YES);
    axis_state(SDL_GAMEPAD_AXIS_RIGHT_TRIGGER, 1);
    assert(host_ios_gamepad_button(&touch, SDL_GAMEPAD_BUTTON_SOUTH) == 0);
    assert(host_ios_gamepad_axis(&touch, SDL_GAMEPAD_AXIS_RIGHT_TRIGGER) == 0);
    atomic_store(&replay_gate.active, 0);
    assert(host_ios_gamepad_button(&touch, SDL_GAMEPAD_BUTTON_SOUTH) == 0);
    assert(host_ios_gamepad_axis(&touch, SDL_GAMEPAD_AXIS_RIGHT_TRIGGER) == 0);

    /* A share sheet or the audio output panel drops every latch, pending
       ones too, so a tap made over it never reaches the game afterward. */
    for (int gate = 0; gate < 2; gate++) {
        button_state(SDL_GAMEPAD_BUTTON_WEST, YES); button_state(SDL_GAMEPAD_BUTTON_WEST, NO);
        axis_state(SDL_GAMEPAD_AXIS_RIGHT_TRIGGER, 1); axis_state(SDL_GAMEPAD_AXIS_RIGHT_TRIGGER, -1);
        if (gate) audio_panel_up = 1; else sheet_up = 1;
        host_ios_touch_frame();
        sheet_up = 0; audio_panel_up = 0;
        host_ios_touch_frame();
        assert(host_ios_gamepad_button(&touch, SDL_GAMEPAD_BUTTON_WEST) == 0);
        assert(host_ios_gamepad_axis(&touch, SDL_GAMEPAD_AXIS_RIGHT_TRIGGER) == 0);
    }
    /* Without a gate the same tap survives the frame. */
    button_state(SDL_GAMEPAD_BUTTON_WEST, YES); button_state(SDL_GAMEPAD_BUTTON_WEST, NO);
    host_ios_touch_frame();
    assert(host_ios_gamepad_button(&touch, SDL_GAMEPAD_BUTTON_WEST) == 1);
    host_ios_touch_reset();

    /* The turn warp follows the look stick alone (up positive), and a reset lets it go. */
    axis_state(SDL_GAMEPAD_AXIS_LEFTX, 1); axis_state(SDL_GAMEPAD_AXIS_LEFTY, 1);
    assert(warp_look[0] == 0 && warp_look[1] == 0);
    axis_state(SDL_GAMEPAD_AXIS_RIGHTX, 0.5f); axis_state(SDL_GAMEPAD_AXIS_RIGHTY, 1);
    assert(warp_look[0] == 0.5f && warp_look[1] == -1);
    host_ios_touch_reset();
    assert(warp_look[0] == 0 && warp_look[1] == 0);

    /* Touch latches cannot press a separate hardware pad. */
    button_state(SDL_GAMEPAD_BUTTON_SOUTH, YES); button_state(SDL_GAMEPAD_BUTTON_SOUTH, NO);
    axis_state(SDL_GAMEPAD_AXIS_RIGHT_TRIGGER, 1); axis_state(SDL_GAMEPAD_AXIS_RIGHT_TRIGGER, -1);
    hardware.axes[SDL_GAMEPAD_AXIS_RIGHT_TRIGGER] = 0;
    assert(host_ios_gamepad_button(&hardware, SDL_GAMEPAD_BUTTON_SOUTH) == 0);
    assert(host_ios_gamepad_axis(&hardware, SDL_GAMEPAD_AXIS_RIGHT_TRIGGER) == 0);
    merge.primary = 2;
    assert(host_ios_gamepad_button(&touch, SDL_GAMEPAD_BUTTON_WEST) == 1);
    assert(host_ios_gamepad_axis(&touch, SDL_GAMEPAD_AXIS_LEFT_TRIGGER) == 18000);
    return 0;
}
'''
    with tempfile.TemporaryDirectory(prefix="touch-pause-") as temporary:
        probe = Path(temporary) / "touch_pause.c"
        executable = Path(temporary) / "touch_pause"
        probe.write_text(harness.replace("__READER__", reader).replace("__GLYPH_STATE__", glyph_state)
                         .replace("__LATCHES__", latches).replace("__SETTERS__", setters)
                         .replace("__PAUSE__", pause).replace("__GATE__", gate).replace("__GATE_READ__", gate_read)
                         .replace("__FRAME_RESET__", frame_reset).replace("__PRIMARY_PAD__", primary_pad))
        # SDL itself is not needed (nor installed on every CI runner): host_gamepad_merge.h gets these few names
        (Path(temporary) / "SDL3").mkdir()
        (Path(temporary) / "SDL3/SDL.h").write_text(FAKE_SDL)
        cc.build([probe], output=executable, includes=[temporary, ROOT / "port/ios/host"], extra_warnings=True,
                 options=["-O2"], port_stubs=True)
        subprocess.run([str(executable)], check=True)
