"""The turn warp re-aims finished frames by its own sample of player one's look stick, taken between the game's reads.

Every source the game's pad read takes (the touch controls, the hardware controller, and both at once) has to reach that
sample with the same value, or the view follows the player only at the game's frames. This runs the production setter and
reader of the touch controls next to the production sample of the turn warp, and compares the two sticks.
"""
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import SkipTest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
from probekit import cc  # noqa: E402
from probekit import source as probe_source  # noqa: E402

TOUCH = 'port/ios/host/host_touch.m'
WARP = 'port/ios/host/host_turn_warp.m'

HARNESS = r'''
#include <math.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include "host_touch_replay.h"
#include "host_touch_latch.h"
typedef int BOOL;
typedef short Sint16;
enum { NO, YES };
enum { SDL_GAMEPAD_AXIS_LEFTX, SDL_GAMEPAD_AXIS_LEFTY, SDL_GAMEPAD_AXIS_RIGHTX, SDL_GAMEPAD_AXIS_RIGHTY,
       SDL_GAMEPAD_AXIS_LEFT_TRIGGER, SDL_GAMEPAD_AXIS_RIGHT_TRIGGER, SDL_GAMEPAD_AXIS_COUNT };
enum { SDL_GAMEPAD_BUTTON_COUNT = 26 };
#include "host_gamepad_merge.h"
static struct host_gamepad_merge merge = {.virtual_id = 1};
static struct host_touch_replay_gate replay_gate;
static struct host_touch_latch trigger_latches[2];
static atomic_int glyph_touch_active;
static SDL_Gamepad touch = {1, {0}}, hardware = {2, {0}};
static SDL_Gamepad *touch_joystick = &touch;
static SDL_JoystickID SDL_GetGamepadID(SDL_Gamepad *pad) { return pad->id; }
static SDL_Gamepad *SDL_GetGamepadFromID(SDL_JoystickID id) { (void)id; return &hardware; }
static int SDL_GetGamepadAxis(SDL_Gamepad *pad, int axis) { return pad->axes[axis]; }
static void SDL_SetJoystickVirtualAxis(SDL_Gamepad *pad, int axis, Sint16 value) { pad->axes[axis] = value; }
/* fake: the latch keeps only triggers for the game's read (host_pad_latch.h), a stick is SDL's own value */
static int host_pad_axis(SDL_Gamepad *pad, int axis) { return SDL_GetGamepadAxis(pad, axis); }
/* fakes: a controller with no button held, one player */
static int SDL_GetGamepadButton(SDL_Gamepad *pad, int button) { (void)pad; (void)button; return 0; }
static int SDL_GetHintBoolean(const char *name, int fallback) { (void)name; return fallback; }
/* fakes: a controller is connected, no menu is up */
static SDL_Gamepad *primary_pad(void) { return &hardware; }
static int touch_menu_up(void) { return 0; }

typedef struct { float x, y; } simd_float2;
static BOOL stick_from_pad;
/* fake: GameController's right thumbstick, up positive, for the same controller */
static simd_float2 pad_stick(void) {
    return (simd_float2){hardware.axes[SDL_GAMEPAD_AXIS_RIGHTX] / 32767.0f, -hardware.axes[SDL_GAMEPAD_AXIS_RIGHTY] / 32767.0f};
}
__WARP__
__TOUCH__
static int check(const char *name) {
    float x = host_ios_gamepad_axis(&touch, SDL_GAMEPAD_AXIS_RIGHTX) / 32767.0f;
    float y = -host_ios_gamepad_axis(&touch, SDL_GAMEPAD_AXIS_RIGHTY) / 32767.0f;
    simd_float2 warp = stick();
    int held = fabsf(x) > 0.1f || fabsf(y) > 0.1f;

    if (fabsf(warp.x - x) < 0.001f && fabsf(warp.y - y) < 0.001f && !stick_from_pad == !held) return 0;
    printf("%s: the game reads %.2f %.2f, the turn warp samples %.2f %.2f\\n", name, x, y, warp.x, warp.y);
    return 1;
}
int main(void) {
    static const float at[] = {0.0f, 0.05f, 0.4f, -0.7f, 1.0f, -1.5f};
    int bad = 0;
    char name[80];

    for (int i = 0; i < 6; i++) for (int j = 0; j < 6; j++) for (int k = 0; k < 6; k++) {
        axis_state(SDL_GAMEPAD_AXIS_RIGHTX, at[i]);
        axis_state(SDL_GAMEPAD_AXIS_RIGHTY, at[j]);
        /* walking never turns the view */
        axis_state(SDL_GAMEPAD_AXIS_LEFTX, at[k]);
        hardware.axes[SDL_GAMEPAD_AXIS_RIGHTX] = (int)(fminf(fabsf(at[k]), 1.0f) * 32767);
        hardware.axes[SDL_GAMEPAD_AXIS_RIGHTY] = (int)(fmaxf(at[(k + 1) % 5], -1.0f) * 32767);
        snprintf(name, sizeof(name), "touch %.2f %.2f, controller %d", at[i], at[j], k);
        bad += check(name);
    }
    /* a recorded touch replay owns the pad: the finger's last look is let go */
    hardware.axes[SDL_GAMEPAD_AXIS_RIGHTX] = hardware.axes[SDL_GAMEPAD_AXIS_RIGHTY] = 0;
    axis_state(SDL_GAMEPAD_AXIS_RIGHTX, 1);
    atomic_store(&replay_gate.active, 1);
    axis_state(SDL_GAMEPAD_AXIS_RIGHTX, 0);
    axis_state(SDL_GAMEPAD_AXIS_RIGHTY, 0);
    bad += check("replay");
    return bad != 0;
}
'''


def _functions(path, names):
    """The production functions, without the ones this source does not have (their effect is then missing below)."""
    text = (ROOT / path).read_text()
    return '\n'.join(probe_source.inline(path, name, which=which) for name, which in names if f' {name}(' in text)


def test_the_turn_warp_samples_the_look_the_game_reads():
    if not cc.available():
        raise SkipTest('A C compiler is required for the look source probe')
    from test_touch_pause import FAKE_SDL
    state = '\n'.join(line for line in (ROOT / WARP).read_text().splitlines() if 'float touch_look[' in line)
    warp = state + '\n' + _functions(WARP, (('host_turn_warp_touch_look', 'atomic_store'), ('stick', None)))
    touch = _functions(TOUCH, (('axis_state', None), ('host_ios_gamepad_axis', None)))
    with tempfile.TemporaryDirectory() as folder:
        fake = Path(folder) / 'SDL3'
        fake.mkdir()
        (fake / 'SDL.h').write_text(FAKE_SDL)
        source = Path(folder) / 'look.c'
        source.write_text(HARNESS.replace('__WARP__', warp).replace('__TOUCH__', touch))
        program = Path(folder) / 'look'
        cc.build([source], output=program, includes=[folder, ROOT / 'port/ios/host'], port_stubs=True)
        ran = subprocess.run([str(program)], capture_output=True, text=True)
    assert ran.returncode == 0, ran.stdout[:1500]
