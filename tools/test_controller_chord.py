"""Exercise the production controller chord without launching the game."""
from pathlib import Path
import subprocess

from probekit import cc, source as probe_source

ROOT = Path(__file__).resolve().parents[1]

FIXTURE = r'''
#include <assert.h>
#include <math.h>
typedef unsigned short WORD;
typedef unsigned char BYTE;
typedef struct { WORD wButtons; BYTE bAnalogButtons[8]; short sThumbLX,sThumbLY,sThumbRX,sThumbRY; } XINPUT_GAMEPAD;
enum { XINPUT_GAMEPAD_A, XINPUT_GAMEPAD_B, XINPUT_GAMEPAD_X, XINPUT_GAMEPAD_Y,
       XINPUT_GAMEPAD_BLACK, XINPUT_GAMEPAD_WHITE, XINPUT_GAMEPAD_LEFT_TRIGGER, XINPUT_GAMEPAD_RIGHT_TRIGGER };
#define XINPUT_GAMEPAD_DPAD_UP 1
#define XINPUT_GAMEPAD_DPAD_DOWN 2
#define XINPUT_GAMEPAD_BACK 32
#define XINPUT_GAMEPAD_LEFT_THUMB 64
#define XINPUT_GAMEPAD_RIGHT_THUMB 128
#define PITCH_CHORD_PUSH 0.7f
#define PITCH_CHORD_RELEASE 0.3f
#define LASER_CHORD_PULL 128
#define LASER_CHORD_RELEASE 40
static int aiming=1, laser, pitch, steady, follow;
static int halo_controller_hand_aiming(int player){ assert(player==0); return aiming; }
static void halo_controller_laser_cycle(void){ laser++; }
static void halo_controller_reticle_ease_toggle(void){}
static void halo_controller_arms_turn_limit_cycle(void){}
static void halo_controller_arms_follow_cycle(void){ follow++; }
static void halo_controller_origin_raise_step(int direction){ (void)direction; }
static void halo_aim_assist_step(int direction){ (void)direction; }
static void halo_controller_pitch_offset_step(int direction){ pitch+=direction; }
static void halo_aim_steady_cycle(void){ steady++; }
static void halo_controller_weapon_smoothing_toggle(void){}
static void halo_controller_arms_cycle(int direction){ (void)direction; }
static int config_boolean(const char *name){ (void)name; return @ENABLED@; } /* fake: the probe sets whether the chord is enabled */
'''


def build_and_run(tmp_path, name, enabled, main):
    source = (ROOT / "port/linux/src/xinput_sdl.c").read_text()
    chord = probe_source.function_in(source, "aim_pitch_offset_chord")
    source_file = tmp_path / (name + ".c")
    binary = tmp_path / name
    source_file.write_text(FIXTURE.replace("@ENABLED@", str(enabled)) + chord + main)
    cc.build([source_file], output=binary, sanitize=True, options=["-O1"], port_stubs=True)
    result = subprocess.run([str(binary)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_aim_chord_is_ordinary_input_without_the_debug_setting(tmp_path):
    main = r'''
int main(void){
 XINPUT_GAMEPAD pad={0};
 pad.wButtons=XINPUT_GAMEPAD_BACK|XINPUT_GAMEPAD_RIGHT_THUMB;
 pad.sThumbRY=30000;
 pad.sThumbLX=30000;
 pad.bAnalogButtons[XINPUT_GAMEPAD_RIGHT_TRIGGER]=255;
 pad.bAnalogButtons[XINPUT_GAMEPAD_A]=255;
 aim_pitch_offset_chord(&pad);
 assert(laser==0 && pitch==0 && steady==0 && follow==0);
 assert(pad.sThumbRY==30000 && pad.sThumbLX==30000 && (pad.wButtons & XINPUT_GAMEPAD_RIGHT_THUMB));
 assert(pad.bAnalogButtons[XINPUT_GAMEPAD_RIGHT_TRIGGER]==255 && pad.bAnalogButtons[XINPUT_GAMEPAD_A]==255);
 return 0;
}
'''
    build_and_run(tmp_path, "controller_chord_off", 0, main)


def test_aim_chord_consumes_buttons_until_release(tmp_path):
    main = r'''
int main(void){
 XINPUT_GAMEPAD pad={0};
 pad.wButtons=XINPUT_GAMEPAD_BACK;
 pad.bAnalogButtons[XINPUT_GAMEPAD_RIGHT_TRIGGER]=255;
 aim_pitch_offset_chord(&pad);
 assert(laser==1 && pad.bAnalogButtons[XINPUT_GAMEPAD_RIGHT_TRIGGER]==0);
 pad.wButtons=0;
 pad.bAnalogButtons[XINPUT_GAMEPAD_RIGHT_TRIGGER]=255;
 aim_pitch_offset_chord(&pad);
 assert(laser==1 && pad.bAnalogButtons[XINPUT_GAMEPAD_RIGHT_TRIGGER]==0);
 pad.bAnalogButtons[XINPUT_GAMEPAD_RIGHT_TRIGGER]=0;
 aim_pitch_offset_chord(&pad);
 pad.wButtons=XINPUT_GAMEPAD_BACK|XINPUT_GAMEPAD_RIGHT_THUMB;
 pad.sThumbRY=30000;
 aim_pitch_offset_chord(&pad);
 assert(pitch==-1 && steady==1 && pad.sThumbRY==0 && !(pad.wButtons & XINPUT_GAMEPAD_RIGHT_THUMB));
 pad.wButtons=XINPUT_GAMEPAD_BACK;
 pad.bAnalogButtons[XINPUT_GAMEPAD_A]=255;
 aim_pitch_offset_chord(&pad);
 assert(follow==1 && pad.bAnalogButtons[XINPUT_GAMEPAD_A]==0);
 return 0;
}
'''
    build_and_run(tmp_path, "controller_chord", 1, main)


KNOB_FIXTURE = r'''
#include <assert.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
typedef unsigned short WORD;
typedef unsigned char BYTE;
typedef struct { WORD wButtons; BYTE bAnalogButtons[8]; short sThumbRY; } XINPUT_GAMEPAD;
#define XINPUT_GAMEPAD_DPAD_UP 1
#define XINPUT_GAMEPAD_DPAD_DOWN 2
#define XINPUT_GAMEPAD_DPAD_LEFT 4
#define XINPUT_GAMEPAD_DPAD_RIGHT 8
#define XINPUT_GAMEPAD_BACK 32
#include "knob_cycle.h"
static char applied[64], message[96], logged[64];
static int applications;
static int config_boolean(const char *name){ (void)name; return @ENABLED@; } /* fake: the probe sets whether the chord is enabled */
static const char *config_string(const char *name){ return !strcmp(name, "debug.knob_cycle_start") ? "@START@" : !strcmp(name, "debug.knob_cycle_values") ? "@VALUES@" : "max"; } /* fake: the max quality string, and the chord's start and value list the test gives */
enum { CONFIG_SCENE_GAMEPLAY };
static long config_scene_integer(const char *name, int scene){ (void)scene; return !strcmp(name, "display.shadow_map_size") ? 512 : 0; }
static int config_scene_boolean(const char *name, int scene){ (void)name; (void)scene; return 0; }
static int config_scene_string(const char *name, int scene, char *text, unsigned long size){ (void)name; (void)scene; snprintf(text, size, "max"); return 0; }
static float halo_knob_render_quality(void){ return 0.6f; }
static int config_set_live(const char *name, const char *value, char *note, size_t size){ snprintf(applied, sizeof(applied), "%s=%s", name, value); snprintf(note, size, "%s = %s", name, value); applications++; return 1; }
static void halo_knob_message(const char *text){ snprintf(message, sizeof(message), "%s", text); }
static void platform_log(const char *format, ...){ va_list arguments; va_start(arguments, format); vsnprintf(logged, sizeof(logged), format, arguments); va_end(arguments); } /* fake: keeps the knob note the test reads back */
'''


def run_knob_chord(tmp_path, name, enabled, main, start="", values=""):
    source = (ROOT / "port/linux/src/xinput_sdl.c").read_text()
    chord = probe_source.function_in(source, "knob_current") + "\n" + probe_source.function_in(source, "knob_cycle_chord")
    source_file = tmp_path / (name + ".c")
    source_file.write_text(KNOB_FIXTURE.replace("@ENABLED@", str(enabled)).replace("@START@", start).replace("@VALUES@", values) + chord + main)
    binary = tmp_path / name
    cc.build([source_file], output=binary, sanitize=True, includes=[ROOT / "port/linux/src"], options=["-O1"],
             port_stubs=True)
    result = subprocess.run([str(binary)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_knob_chord_consumes_nothing_without_the_debug_setting(tmp_path):
    run_knob_chord(tmp_path, "knob_off", 0, r'''
int main(void){
 XINPUT_GAMEPAD pad={0};
 pad.wButtons=XINPUT_GAMEPAD_BACK|XINPUT_GAMEPAD_DPAD_RIGHT|XINPUT_GAMEPAD_DPAD_DOWN;
 knob_cycle_chord(&pad);
 assert(pad.wButtons==(XINPUT_GAMEPAD_BACK|XINPUT_GAMEPAD_DPAD_RIGHT|XINPUT_GAMEPAD_DPAD_DOWN));
 assert(!applications && !message[0]);
 return 0;
}
''')


def test_knob_chord_steps_a_value_and_keeps_the_d_pad_from_the_game(tmp_path):
    run_knob_chord(tmp_path, "knob_on", 1, r'''
int main(void){
 XINPUT_GAMEPAD pad={0};
 /* without Back the D-pad is the game's */
 pad.wButtons=XINPUT_GAMEPAD_DPAD_RIGHT;
 knob_cycle_chord(&pad);
 assert(pad.wButtons==XINPUT_GAMEPAD_DPAD_RIGHT && !applications);
 /* Back + down chooses the shadow map (the second knob), changing nothing */
 pad.wButtons=XINPUT_GAMEPAD_BACK|XINPUT_GAMEPAD_DPAD_DOWN;
 knob_cycle_chord(&pad);
 assert(pad.wButtons==XINPUT_GAMEPAD_BACK && !applications && !strcmp(message, "shadow map 512"));
 /* a press held across frames steps once */
 pad.wButtons=XINPUT_GAMEPAD_BACK|XINPUT_GAMEPAD_DPAD_LEFT;
 knob_cycle_chord(&pad);
 knob_cycle_chord(&pad);
 assert(applications==1 && !strcmp(applied, "display.shadow_map_size=256") && !strcmp(logged, "knob: display.shadow_map_size = 256"));
 assert(!strcmp(message, "shadow map 256") && pad.wButtons==XINPUT_GAMEPAD_BACK);
 return 0;
}
''')


def test_knob_chord_starts_quality_at_the_live_target_and_steps_it(tmp_path):
    run_knob_chord(tmp_path, "knob_quality", 1, r'''
int main(void){
 XINPUT_GAMEPAD pad={0};
 int quality=0;
 while (strcmp(knob_table[quality].name, "display.render_quality")) quality++;
 for (int i=0; i<quality; i++) {
  pad.wButtons=XINPUT_GAMEPAD_BACK|XINPUT_GAMEPAD_DPAD_DOWN;
  knob_cycle_chord(&pad);
  pad.wButtons=XINPUT_GAMEPAD_BACK;
  knob_cycle_chord(&pad);
 }
 assert(!applications && !strcmp(message, "render quality 0.6"));
 pad.wButtons=XINPUT_GAMEPAD_BACK|XINPUT_GAMEPAD_DPAD_LEFT;
 knob_cycle_chord(&pad);
 assert(applications==1 && !strcmp(applied, "display.render_quality=0.5"));
 assert(!strcmp(message, "render quality 0.5") && pad.wButtons==XINPUT_GAMEPAD_BACK);
 return 0;
}
''')


NARROWED_MAIN = r'''
static void press(WORD button){ XINPUT_GAMEPAD pad={0}; pad.wButtons=XINPUT_GAMEPAD_BACK; knob_cycle_chord(&pad);
 pad.wButtons=(WORD)(XINPUT_GAMEPAD_BACK|button); knob_cycle_chord(&pad); assert(pad.wButtons==XINPUT_GAMEPAD_BACK); }
int main(void){
 press(0);
 press(XINPUT_GAMEPAD_DPAD_RIGHT);
 @CHECKS@
 return 0;
}
'''


def test_knob_chord_steps_only_the_narrowed_values_by_letter(tmp_path):
    # the fake setting reads 0: B in "1,0", so right is the end, left is A (1), and no press reaches 2
    run_knob_chord(tmp_path, "knob_narrowed", 1, NARROWED_MAIN.replace("@CHECKS@", r'''
 assert(!applications && !strcmp(message, "cadence B") && !logged[0]);
 press(XINPUT_GAMEPAD_DPAD_LEFT);
 assert(applications==1 && !strcmp(applied, "display.frame_repeat=1") && !strcmp(message, "cadence A"));
 press(XINPUT_GAMEPAD_DPAD_LEFT);
 assert(applications==1 && !strcmp(message, "cadence A"));
 press(XINPUT_GAMEPAD_DPAD_RIGHT);
 assert(applications==2 && !strcmp(applied, "display.frame_repeat=0") && !strcmp(message, "cadence B"));'''),
                   start="display.frame_repeat", values="1,0")


def test_knob_chord_says_so_and_stays_whole_for_a_bad_value_list(tmp_path):
    run_knob_chord(tmp_path, "knob_bad_list", 1, NARROWED_MAIN.replace("@CHECKS@", r'''
 assert(strstr(logged, "debug.knob_cycle_values") || applications==1);
 assert(applications==1 && !strcmp(applied, "display.frame_repeat=1") && !strcmp(message, "cadence B"));''').replace(
                       " press(0);\n", " press(0);\n assert(strstr(logged, \"debug.knob_cycle_values\"));\n"),
                   start="display.frame_repeat", values="1,9")


def test_anisotropy_returns_to_the_setting_when_the_benchmark_clears_its_value(tmp_path):
    source = (ROOT / "port/linux/src/d3d8_device.c").read_text()
    fixture = r'''
#include <assert.h>
static long benchmark_anisotropy;
static long config_integer(const char *name){ (void)name; return 8; } /* fake: the probe wants an anisotropy setting of 8 */
static unsigned long config_changes(void) { return 0; }
''' + probe_source.function_in(source, "anisotropy_in_force") + r'''
int main(void){
 assert(anisotropy_in_force()==8);
 benchmark_anisotropy=2;
 assert(anisotropy_in_force()==2);
 benchmark_anisotropy=0;
 assert(anisotropy_in_force()==8);
 benchmark_anisotropy=1;
 assert(anisotropy_in_force()==1);
 return 0;
}
'''
    source_file = tmp_path / "anisotropy.c"
    source_file.write_text(fixture)
    binary = tmp_path / "anisotropy"
    cc.build([source_file], output=binary, sanitize=True, options=["-O1"], port_stubs=True)
    assert subprocess.run([str(binary)], capture_output=True, text=True).returncode == 0
