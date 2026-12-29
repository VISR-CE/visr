"""Which input the menus follow: one record, changed by one rule, read by everything drawn for an input.

Bug classes held here:
- two records of the input (the legend's and the option rows') that different writers changed, so a fix to one
  writer left the other record behind;
- events that are not the player choosing an input counting as one: a window focus change and the system's cursor
  report after it (Command-Tab away and back), a pointer entering or leaving the window, a warp, a report of an
  unchanged position, a modifier key alone, a key repeat, a software keyboard's keys, touch-synthesized mouse motion;
- held state counting every frame: a key, a mouse button or a stick held through a mouse movement taking the input
  back on the next frame.

Each probe compiles the game's own functions out of xinput_sdl.c (the Apple builds' event writers behind the host's
pointer gate, and the desktop builds' polled writers) and plays sequences of events through them, checking after
every step which input is in use and that the help wording, the legend's family and the rows' controls are the ones
for it.
"""
from pathlib import Path
import re
import subprocess

import pytest

from probekit import cc
from tools.test_controller_glyphs import block

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'port/linux/src/xinput_sdl.c'

COMMON = r'''
static struct halo_glyph_input glyph_menu_input;
static int glyph_menus_active;
static struct halo_glyph_motion glyph_mouse_motion;
static int dev, keyboard = 1;
static char const *family = "";
static int host_development_hooks(void) { return dev; }
/* fake: returns the glyph family the probe sets per case */
static char const *config_string(char const *key) { (void)key; return family; }
static int platform_menu_keyboard(void) { return keyboard; }
static struct halo_glyph_input glyph_input_shown(int *overridden);

/* after every step: the input in use is the expected one, and the wording and the controls are that input's */
static int step;
static void expect(int source)
{
	static const int kinds[] = { HALO_INPUT_TOUCH, 0, HALO_INPUT_CONTROLLER, HALO_INPUT_KEYBOARD, HALO_INPUT_KEYBOARD };
	static const int controls[] = { 2, 0, 0, 0, 1 };
	/* (a mouse with no keyboard shows the touch pills: the legend's family, never the rows' controls) */
	static char const *const families[] = { "touch", "", "", "keyboard", "keyboard" };
	char const *legend = halo_glyph_input_family(glyph_input_shown(NULL), keyboard);
	step++;
	/* (the desktop builds draw the game's own controller legend, so their wording is always the controller's) */
	if (glyph_menu_input.source != source || halo_menu_input_kind() != (DESKTOP ? HALO_INPUT_CONTROLLER : kinds[source + 2]) ||
		halo_menu_pointer_controls() != controls[source + 2] || strcmp(legend, source == HALO_GLYPH_INPUT_MOUSE && !keyboard ? "touch" : families[source + 2]))
	{
		printf("step %d: input %d (expected %d), wording %d, controls %d, legend '%s'\n", step, glyph_menu_input.source,
			source, halo_menu_input_kind(), halo_menu_pointer_controls(), legend);
		exit(1);
	}
}
#define TOUCH HALO_GLYPH_INPUT_TOUCH
#define PAD HALO_GLYPH_INPUT_CONTROLLER
#define KEYS HALO_GLYPH_INPUT_KEYBOARD
#define MOUSE HALO_GLYPH_INPUT_MOUSE
'''

APPLE = r'''
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <SDL3/SDL.h> /* apple-only */
#define HALO_IOS 1
#define DESKTOP 0
#define PORT_COUNT 4
typedef struct { unsigned short wButtons; unsigned char bAnalogButtons[8]; short sThumbLX, sThumbLY, sThumbRX, sThumbRY; } XINPUT_GAMEPAD;
#include "halo_controller_glyphs.h"
#include "halo_ui_pointer.h"
#include "halo_host_pointer.h"
#include "halo_pointer_gate.h"
''' + COMMON + r'''
/* FUNCTIONS */

/* events as the host hands them on: each classified once by the pointer gate, then read by the game */
static struct halo_pointer_gate gate;
static void feed(SDL_Event event) { halo_pointer_gate_classify(&gate, &event); halo_controller_glyph_input_event(&event); }
static void window(unsigned type) { SDL_Event event; memset(&event, 0, sizeof(event)); event.type = type; feed(event); }
static Uint64 event_ms = 1000;
static void motion(float x, float y, float dx, float dy, unsigned which)
{
	SDL_Event event; memset(&event, 0, sizeof(event)); event.type = SDL_EVENT_MOUSE_MOTION;
	event.motion.timestamp = SDL_MS_TO_NS(event_ms);
	event.motion.x = x; event.motion.y = y; event.motion.xrel = dx; event.motion.yrel = dy; event.motion.which = which;
	feed(event);
}
static void key(int scancode, unsigned modifiers, int repeat)
{
	SDL_Event event; memset(&event, 0, sizeof(event)); event.type = SDL_EVENT_KEY_DOWN;
	event.key.scancode = scancode; event.key.mod = modifiers; event.key.repeat = repeat;
	feed(event);
}
static void button(void)
{
	SDL_Event event; memset(&event, 0, sizeof(event)); event.type = SDL_EVENT_MOUSE_BUTTON_DOWN; feed(event);
}
static void axis(unsigned which, int axis, int value)
{
	SDL_Event event; memset(&event, 0, sizeof(event)); event.type = SDL_EVENT_GAMEPAD_AXIS_MOTION;
	event.gaxis.which = which; event.gaxis.axis = (Uint8)axis; event.gaxis.value = (Sint16)value;
	feed(event);
}
static void command_tab(float x, float y)
{
	/* away: Command down, focus lost; back: focus gained, the pointer enters, the system reports the cursor */
	key(SDL_SCANCODE_LGUI, SDL_KMOD_LGUI, 0);
	window(SDL_EVENT_WINDOW_FOCUS_LOST); window(SDL_EVENT_WINDOW_MOUSE_LEAVE);
	window(SDL_EVENT_WINDOW_FOCUS_GAINED); window(SDL_EVENT_WINDOW_MOUSE_ENTER);
	motion(x, y, 0, 0, 0);
}

int main(void)
{
	SDL_Event event;
	XINPUT_GAMEPAD pad = {0};
	struct halo_glyph_held pad_use = {0};
	struct host_ui_pointer pointer = {0};
	struct halo_ui_pointer menu_pointer = {0};
	int from;

	expect(PAD);                                                /* a fresh start */
	/* every input, then every event that is not the player choosing one: the input stays */
	for (from = 0; from < 4; from++)
	{
		switch (from)
		{
		case 0: key(SDL_SCANCODE_DOWN, 0, 0); expect(KEYS); break;
		case 1: motion(100, 100, 5, 0, 0); motion(110, 100, 10, 0, 0); expect(MOUSE); break;
		case 2:
			memset(&event, 0, sizeof(event)); event.type = SDL_EVENT_GAMEPAD_BUTTON_DOWN; event.gbutton.which = 22;
			feed(event); expect(PAD); assert(glyph_menu_input.gamepad == 22); break;
		default: window(SDL_EVENT_FINGER_DOWN); expect(TOUCH); break;
		}
		command_tab(110, 100); expect(glyph_menu_input.source);
		{
			int source = glyph_menu_input.source;

			window(SDL_EVENT_WINDOW_FOCUS_GAINED); motion(500, 400, 390, 300, 0); expect(source);   /* a warp */
			motion(500, 400, 0, 0, 0); expect(source);                    /* a report of the same place */
			window(SDL_EVENT_WINDOW_MOUSE_LEAVE); window(SDL_EVENT_WINDOW_MOUSE_ENTER);
			motion(505, 400, 5, 0, 0); expect(source);                    /* the report after an enter */
			motion(505, 400, 0, 0, 0); expect(source);
			key(SDL_SCANCODE_RGUI, 0, 0); key(SDL_SCANCODE_LSHIFT, 0, 0); expect(source);   /* modifiers alone */
			key(SDL_SCANCODE_TAB, SDL_KMOD_LGUI, 0); expect(source);      /* a Command chord */
			key(SDL_SCANCODE_DOWN, 0, 1); expect(source);                 /* a repeat */
			keyboard = 0; key(SDL_SCANCODE_A, 0, 0); expect(source); keyboard = 1;   /* a software keyboard */
			motion(600, 400, 95, 0, SDL_TOUCH_MOUSEID); expect(source);   /* touch-synthesized motion */
			motion(506, 400, 1, 0, 0); expect(source);                    /* a point of wobble */
			motion(505, 400, -1, 0, 0); motion(506, 400, 1, 0, 0); motion(505, 400, -1, 0, 0); expect(source);
			pointer.active = 1; pointer.moved = 0; pointer.radius = 0;
			halo_controller_glyph_pointer_activity(1, &pointer); expect(source);   /* an idle pointer */
			menu_pointer.moved = 1; halo_menu_pointer_activity(&menu_pointer); expect(source);
			glyph_pad_activity(&pad_use, &pad); expect(source);          /* an idle pad */
		}
	}
	/* every pair of inputs, both ways */
	key(SDL_SCANCODE_UP, 0, 0); expect(KEYS);
	motion(506, 400, 1, 0, 0); expect(KEYS);                         /* a slow mouse: a point at a time */
	motion(507, 400, 1, 0, 0); expect(MOUSE);
	key(SDL_SCANCODE_UP, 0, 0); expect(KEYS);
	button(); expect(MOUSE);
	memset(&event, 0, sizeof(event)); event.type = SDL_EVENT_GAMEPAD_BUTTON_DOWN; event.gbutton.which = 21;
	feed(event); expect(PAD);
	motion(520, 400, 13, 0, 0); expect(MOUSE);
	window(SDL_EVENT_FINGER_DOWN); expect(TOUCH);
	motion(540, 400, 20, 0, 0); expect(MOUSE);
	window(SDL_EVENT_FINGER_MOTION); expect(TOUCH);
	key(SDL_SCANCODE_DOWN, 0, 0); expect(KEYS);
	window(SDL_EVENT_FINGER_DOWN); expect(TOUCH);
	feed(event); expect(PAD);
	window(SDL_EVENT_FINGER_DOWN); expect(TOUCH);
	feed(event); expect(PAD);
	key(SDL_SCANCODE_DOWN, 0, 0); expect(KEYS);
	feed(event); expect(PAD);
	memset(&event, 0, sizeof(event)); event.type = SDL_EVENT_MOUSE_WHEEL; event.wheel.y = 1; feed(event); expect(MOUSE);
	/* the host's pointer notes what makes no SDL event: a finger or a pinch, a scripted click */
	key(SDL_SCANCODE_DOWN, 0, 0);
	pointer.moved = 1; pointer.radius = 22; halo_controller_glyph_pointer_activity(1, &pointer); expect(TOUCH);
	pointer.radius = 0; halo_controller_glyph_pointer_activity(1, &pointer); expect(TOUCH);   /* movement is SDL's to note */
	pointer.moved = 0; pointer.left_clicks = 1; halo_controller_glyph_pointer_activity(1, &pointer); expect(MOUSE);
	pointer.left_clicks = 0;
	halo_controller_glyph_pointer_activity(0, &pointer); expect(MOUSE);   /* (no menu up) */
	/* nudges with a long pause between them are not one movement; a slow movement still is */
	key(SDL_SCANCODE_DOWN, 0, 0);
	motion(541, 400, 1, 0, 0); expect(KEYS);
	event_ms += 60000; motion(542, 400, 1, 0, 0); expect(KEYS);
	event_ms += 60000; motion(543, 400, 1, 0, 0); expect(KEYS);
	event_ms += 100; motion(544, 400, 1, 0, 0); expect(MOUSE);
	/* held state counts when it starts: a stick held through a mouse movement does not take the input back */
	key(SDL_SCANCODE_DOWN, 0, 0);
	pad.sThumbLX = 20000; glyph_pad_activity(&pad_use, &pad); expect(PAD);
	motion(560, 400, 20, 0, 0); expect(MOUSE);
	glyph_pad_activity(&pad_use, &pad); glyph_pad_activity(&pad_use, &pad); expect(MOUSE);
	/* a control counts when it starts though another is held: a button pressed with the stick still over */
	pad.wButtons = 1; glyph_pad_activity(&pad_use, &pad); expect(PAD);
	motion(580, 400, 20, 0, 0); expect(MOUSE);
	glyph_pad_activity(&pad_use, &pad); expect(MOUSE);
	pad.bAnalogButtons[2] = 255; glyph_pad_activity(&pad_use, &pad); expect(PAD);   /* a trigger, both still held */
	motion(600, 400, 20, 0, 0); expect(MOUSE);
	pad.sThumbRY = -20000; glyph_pad_activity(&pad_use, &pad); expect(PAD);         /* the other stick */
	motion(620, 400, 20, 0, 0); expect(MOUSE);
	pad.wButtons = 0; pad.bAnalogButtons[2] = 0; pad.sThumbLX = pad.sThumbRY = 0;
	glyph_pad_activity(&pad_use, &pad); expect(MOUSE);            /* letting go is not using the pad */
	pad.wButtons = 1; glyph_pad_activity(&pad_use, &pad); expect(PAD);
	/* a stick's events count when the stick crosses the dead zone, not while it is held over and its value wavers */
	axis(21, SDL_GAMEPAD_AXIS_LEFTX, 3000); expect(PAD);
	motion(640, 400, 20, 0, 0); expect(MOUSE);
	axis(21, SDL_GAMEPAD_AXIS_LEFTX, 8000); expect(MOUSE);            /* inside the dead zone */
	axis(21, SDL_GAMEPAD_AXIS_LEFTX, -20000); expect(PAD); assert(glyph_menu_input.gamepad == 21);
	motion(660, 400, 20, 0, 0); expect(MOUSE);
	for (from = 0; from < 8; from++) { axis(21, SDL_GAMEPAD_AXIS_LEFTX, -20000 - 100 * from); expect(MOUSE); }
	key(SDL_SCANCODE_DOWN, 0, 0); axis(21, SDL_GAMEPAD_AXIS_LEFTX, -19000); expect(KEYS);
	axis(21, SDL_GAMEPAD_AXIS_LEFTY, 15000); expect(PAD);             /* the stick's other axis starts */
	motion(680, 400, 20, 0, 0); expect(MOUSE);
	axis(22, SDL_GAMEPAD_AXIS_RIGHTX, 15000); expect(PAD); assert(glyph_menu_input.gamepad == 22);   /* another pad */
	motion(700, 400, 20, 0, 0); axis(22, SDL_GAMEPAD_AXIS_RIGHTX, 16000); axis(21, SDL_GAMEPAD_AXIS_LEFTY, 16000);
	expect(MOUSE);
	axis(21, SDL_GAMEPAD_AXIS_LEFTX, 0); axis(21, SDL_GAMEPAD_AXIS_LEFTY, 0); expect(MOUSE);   /* letting go */
	axis(21, SDL_GAMEPAD_AXIS_LEFTX, -20000); expect(PAD);            /* and pushing it over again */
	motion(720, 400, 20, 0, 0); expect(MOUSE);
	axis(21, SDL_GAMEPAD_AXIS_RIGHT_TRIGGER, -20000); expect(MOUSE);  /* a trigger reads one way */
	axis(21, SDL_GAMEPAD_AXIS_RIGHT_TRIGGER, 20000); expect(PAD);
	motion(740, 400, 20, 0, 0); axis(21, SDL_GAMEPAD_AXIS_RIGHT_TRIGGER, 25000); expect(MOUSE);
	axis(21, SDL_GAMEPAD_AXIS_LEFTX, 0); axis(21, SDL_GAMEPAD_AXIS_RIGHT_TRIGGER, 0);
	axis(22, SDL_GAMEPAD_AXIS_RIGHTX, 0); expect(MOUSE);
	memset(&event, 0, sizeof(event)); event.type = SDL_EVENT_GAMEPAD_BUTTON_DOWN; event.gbutton.which = 21;
	feed(event); expect(PAD);
	/* a capture's override stands in for the record for every reader at once, in development builds only */
	family = "keyboard"; expect(PAD);
	dev = 1; assert(halo_menu_input_kind() == HALO_INPUT_KEYBOARD && halo_menu_pointer_controls() == 0);
	assert(!strcmp(halo_glyph_input_family(glyph_input_shown(NULL), keyboard), "keyboard"));
	family = "touch"; assert(halo_menu_input_kind() == HALO_INPUT_TOUCH && halo_menu_pointer_controls() == 2);
	assert(!strcmp(halo_glyph_input_family(glyph_input_shown(NULL), keyboard), "touch"));
	family = "xbox"; assert(halo_menu_input_kind() == HALO_INPUT_CONTROLLER && halo_menu_pointer_controls() == 0);
	assert(!*halo_glyph_input_family(glyph_input_shown(NULL), keyboard));
	/* a capture can name a mouse-only device or a mouse with a keyboard: the controls are the mouse's, the legend follows
	   the keyboard (a mouse with none shows the touch pills), whatever the host reports */
	dev = 1; keyboard = 1; family = "mouse";
	assert(halo_menu_pointer_controls() == 1 && !glyph_keyboard_shown());
	assert(!strcmp(halo_glyph_input_family(glyph_input_shown(NULL), glyph_keyboard_shown()), "touch"));
	keyboard = 0; family = "mouse+keyboard";
	assert(halo_menu_pointer_controls() == 1 && glyph_keyboard_shown());
	assert(!strcmp(halo_glyph_input_family(glyph_input_shown(NULL), glyph_keyboard_shown()), "keyboard"));
	keyboard = 1; family = "xbox"; assert(glyph_keyboard_shown() == 1);
	family = ",keyboard"; assert(halo_menu_input_kind() == HALO_INPUT_CONTROLLER);   /* (controller 2's part) */
	/* the legend by the input and the keyboard: a mouse with no keyboard shows the touch pills, with one the keycaps and
	mouse art; the controls of its rows stay the mouse's (1) either way, so the carousel's arrows follow neither */
	family = ""; dev = 0;
	for (int k = 0; k < 2; k++)
	{
		keyboard = k;
		glyph_menu_input.source = MOUSE;
		assert(halo_menu_pointer_controls() == 1);
		assert(!strcmp(halo_glyph_input_family(glyph_input_shown(NULL), keyboard), keyboard ? "keyboard" : "touch"));
		glyph_menu_input.source = TOUCH;
		assert(halo_menu_pointer_controls() == 2 && !strcmp(halo_glyph_input_family(glyph_input_shown(NULL), keyboard), "touch"));
		glyph_menu_input.source = HALO_GLYPH_INPUT_KEYBOARD;
		assert(halo_menu_pointer_controls() == 0 && !strcmp(halo_glyph_input_family(glyph_input_shown(NULL), keyboard), "keyboard"));
		glyph_menu_input.source = PAD;
		assert(halo_menu_pointer_controls() == 0 && !*halo_glyph_input_family(glyph_input_shown(NULL), keyboard));
	}
	keyboard = 1;
	/* a text field's entry follows the same shown input, every kind and every capture pin: the system's keyboard for
	   touch and a keyboard, the letter grid for a controller and a mouse, whether or not a keyboard is attached */
	{
		static const struct { int source; int system; int touch; } kinds[] = {
			{ TOUCH, 1, 1 }, { HALO_GLYPH_INPUT_KEYBOARD, 1, 0 }, { PAD, 0, 0 }, { MOUSE, 0, 0 } };
		static const struct { char const *family; int system; int touch; } pins[] = {
			{ "touch", 1, 1 }, { "keyboard", 1, 0 }, { "xbox", 0, 0 }, { "mouse", 0, 0 }, { "mouse+keyboard", 0, 0 } };
		for (int k = 0; k < 2; k++)
		{
			keyboard = k;
			family = ""; dev = 0;
			for (unsigned i = 0; i < sizeof(kinds) / sizeof(*kinds); i++)
			{
				glyph_menu_input.source = kinds[i].source;
				assert(halo_menu_text_system() == kinds[i].system);
				assert(halo_menu_text_touch() == kinds[i].touch);   /* the name grid's hand-off: a finger only */
			}
			dev = 1;
			for (unsigned i = 0; i < sizeof(pins) / sizeof(*pins); i++)
			{
				glyph_menu_input.source = kinds[i % 2].source;   /* the pin wins over the record */
				family = pins[i].family;
				assert(halo_menu_text_system() == pins[i].system);
				assert(halo_menu_text_touch() == pins[i].touch);
			}
			family = ",keyboard"; glyph_menu_input.source = TOUCH; assert(halo_menu_text_system() == 1);   /* no pin */
			assert(halo_menu_text_touch() == 1);
			glyph_menu_input.source = MOUSE; assert(halo_menu_text_system() == 0); assert(halo_menu_text_touch() == 0);
		}
		family = ""; dev = 0; keyboard = 1;
	}
	printf("%d steps\n", step);
	return 0;
}
'''

DESKTOP = r'''
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define PLATFORM_MOUSE_BUTTON_COUNT 3
#define SDL_SCANCODE_COUNT 512
#define DESKTOP 1
typedef struct { unsigned short wButtons; unsigned char bAnalogButtons[8]; short sThumbLX, sThumbLY, sThumbRX, sThumbRY; } XINPUT_GAMEPAD;
#include "halo_controller_glyphs.h"
#include "halo_ui_pointer.h"
struct host_ui_pointer { int active, moved, left_clicks, right_clicks, wheel_steps; float radius; };
struct platform_input_state { int focused, mouse_released, mouse_buttons[3]; unsigned char keys[512]; float mouse_dx, mouse_dy, mouse_wheel; };
/* fake: the time the probe sets per case */
static unsigned long long polled_ms = 1000;
static unsigned long long SDL_GetTicks(void) { return polled_ms; }
''' + COMMON + r'''
/* FUNCTIONS */

int main(void)
{
	struct platform_input_state input = {0};
	struct halo_ui_pointer menu_pointer = {0};
	XINPUT_GAMEPAD pad = {0};
	struct halo_glyph_held pad_use = {0};
	int frame;

	input.focused = 1;
	glyph_polled_activity(&input); expect(PAD);
	input.keys[81] = 1; glyph_polled_activity(&input); expect(KEYS);          /* Down */
	/* the key still held, the mouse moves: the mouse takes the input and keeps it on the frames after */
	input.mouse_dx = 6; glyph_polled_activity(&input); expect(MOUSE);
	input.mouse_dx = 0;
	for (frame = 0; frame < 3; frame++) { glyph_polled_activity(&input); expect(MOUSE); }
	input.keys[81] = 0; glyph_polled_activity(&input); expect(MOUSE);
	input.keys[82] = 1; glyph_polled_activity(&input); expect(KEYS);          /* Up */
	input.keys[82] = 0;
	/* with the mouse in use: modifiers alone and a chord with Command or the Windows key are not the keyboard */
	input.mouse_dx = 6; glyph_polled_activity(&input); expect(MOUSE);
	input.mouse_dx = 0;
	input.keys[227] = 1; input.keys[226] = 1; glyph_polled_activity(&input); expect(MOUSE);
	input.keys[43] = 1; glyph_polled_activity(&input); expect(MOUSE);         /* Command-Tab */
	input.keys[43] = 0; input.keys[227] = input.keys[226] = 0; glyph_polled_activity(&input); expect(MOUSE);
	input.keys[231] = 1; input.keys[44] = 1; glyph_polled_activity(&input); expect(MOUSE);   /* both on one frame */
	input.keys[231] = input.keys[44] = 0; glyph_polled_activity(&input); expect(MOUSE);
	input.keys[225] = 1; glyph_polled_activity(&input); expect(MOUSE);
	input.keys[43] = 1; glyph_polled_activity(&input); expect(KEYS);          /* Shift-Tab is the keyboard */
	input.keys[225] = input.keys[43] = 0;
	input.mouse_dx = 6; glyph_polled_activity(&input); expect(MOUSE);
	input.mouse_dx = 0; input.keys[226] = 1; glyph_polled_activity(&input); expect(MOUSE);
	input.keys[226] = 0; input.keys[82] = 1; glyph_polled_activity(&input); expect(KEYS);
	input.keys[82] = 0;
	/* a slow mouse sums its movement; a wobble sums to nothing */
	input.mouse_dx = 1; glyph_polled_activity(&input); expect(KEYS);
	input.mouse_dx = -1; glyph_polled_activity(&input); expect(KEYS);
	input.mouse_dx = 1; glyph_polled_activity(&input); expect(KEYS);
	glyph_polled_activity(&input); expect(MOUSE);
	/* nudges with a long pause between them are not one movement */
	input.mouse_dx = 0; input.keys[82] = 1; glyph_polled_activity(&input); expect(KEYS);
	input.keys[82] = 0;
	input.mouse_dx = 1; glyph_polled_activity(&input); expect(KEYS);
	input.mouse_dx = 0; polled_ms += 60000; glyph_polled_activity(&input); expect(KEYS);
	input.mouse_dx = 1; glyph_polled_activity(&input); expect(KEYS);
	input.mouse_dx = 0;
	/* a mouse button held does not take the input back from a key pressed after it */
	input.keys[81] = 1; glyph_polled_activity(&input); expect(KEYS);
	input.mouse_buttons[0] = 1; glyph_polled_activity(&input); expect(MOUSE);
	input.keys[81] = 0; glyph_polled_activity(&input);
	input.keys[81] = 1; glyph_polled_activity(&input); expect(KEYS);
	glyph_polled_activity(&input); expect(KEYS);
	input.mouse_buttons[0] = 0; input.keys[81] = 0;
	/* nothing counts while the window is not in front, or the mouse is released to the system */
	input.focused = 0; input.mouse_dx = 50; input.mouse_buttons[1] = 1; glyph_polled_activity(&input); expect(KEYS);
	input.focused = 1; input.mouse_released = 1; glyph_polled_activity(&input); expect(KEYS);
	input.mouse_released = 0; input.mouse_dx = 0; input.mouse_buttons[1] = 0; glyph_polled_activity(&input);
	input.mouse_wheel = 1; glyph_polled_activity(&input); expect(MOUSE);
	input.mouse_wheel = 0;
	/* the menus' own pointer: the desktop builds' only report of the menus' mouse */
	input.keys[81] = 1; glyph_polled_activity(&input); expect(KEYS);
	halo_menu_pointer_activity(&menu_pointer); expect(KEYS);                  /* idle */
	menu_pointer.moved = 1; halo_menu_pointer_activity(&menu_pointer); expect(MOUSE);
	menu_pointer.radius = 22; halo_menu_pointer_activity(&menu_pointer); expect(TOUCH);
	/* a pad: when its use starts */
	pad.sThumbLX = 20000; glyph_pad_activity(&pad_use, &pad); expect(PAD);
	menu_pointer.radius = 0; halo_menu_pointer_activity(&menu_pointer); expect(MOUSE);
	glyph_pad_activity(&pad_use, &pad); expect(MOUSE);
	/* a control counts when it starts though another is held: a button pressed with the stick still over */
	pad.wButtons = 0x1000; glyph_pad_activity(&pad_use, &pad); expect(PAD);
	halo_menu_pointer_activity(&menu_pointer); expect(MOUSE);
	glyph_pad_activity(&pad_use, &pad); expect(MOUSE);
	pad.wButtons = 0; pad.sThumbLX = 0; glyph_pad_activity(&pad_use, &pad); expect(MOUSE);
	pad.bAnalogButtons[0] = 255; glyph_pad_activity(&pad_use, &pad); expect(PAD);
	printf("%d steps\n", step);
	return 0;
}
'''

SHARED = ('static void glyph_input_note(', 'static unsigned int glyph_gamepad_controls(', 'static void glyph_pad_activity(',
          'static struct halo_glyph_input glyph_input_shown(', 'static int glyph_keyboard_shown(', 'int halo_menu_input_kind(',
          'void halo_menu_pointer_activity(', 'int halo_menu_pointer_controls(', 'int halo_menu_text_system(', 'int halo_menu_text_touch(',
          'void halo_controller_glyph_pointer_activity(')


def run(tmp_path, name, program, markers, sdl):
    source = SOURCE.read_text()
    functions = '\n'.join(block(source, marker) for marker in markers)
    probe, binary = tmp_path / f'{name}.c', tmp_path / name
    probe.write_text(program.replace('/* FUNCTIONS */', functions))
    cc.build([probe], output=binary, relaxed=['unused-function', 'unused-variable'], port_stubs=True,
             includes=sdl.get('includes', []), defines=sdl.get('defines', []), libs=sdl.get('libs', []),
             options=['-iquote', str(ROOT / 'port/linux/include'), '-iquote', str(ROOT / 'port/runtime/include'),
                      *sdl.get('options', [])])
    result = subprocess.run([str(binary)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


def test_apple_builds_follow_one_input_through_every_event(tmp_path):
    if not cc.has_package('sdl3'):
        pytest.skip('SDL3 headers are required')
    sdl = cc.package('sdl3', link=False)
    output = run(tmp_path, 'apple', APPLE, SHARED + ('static int glyph_axis_event_started(',
                                                   'void halo_controller_glyph_input_event('), sdl)
    assert 'steps' in output


def test_desktop_builds_follow_one_input_through_polled_state(tmp_path):
    output = run(tmp_path, 'desktop', DESKTOP, SHARED + ('static void glyph_polled_activity(',), {})
    assert 'steps' in output


def test_there_is_one_record_of_the_input():
    """The second record is gone, and nothing changes the one that is left but its one function."""
    source = SOURCE.read_text()
    assert 'glyph_keyboard_active' not in source and 'glyph_mouse_active' not in source
    writes = [line for line in source.splitlines() if re.search(r'glyph_menu_input(\.\w+)?\s*=[^=]', line)]
    assert writes == ['\tglyph_menu_input = halo_glyph_input_note(glyph_menu_input, source, gamepad, active);'], writes


SCRIPT = r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <SDL3/SDL.h> /* apple-only */
#define HOST_LOG_INFO 0
#define host_logf(level, ...) (fprintf(stderr, __VA_ARGS__), fputc('\n', stderr))
/* FUNCTIONS */

int main(int argc, char **argv)
{
	(void)argc;
	event_script.cursor = argv[1];
	for (;;)
	{
		event_script_next();
		if (!event_script.kind) break;
		printf("%lu %d %d %.2f %.2f\n", event_script.start, event_script.kind, (int)event_script.scancode,
			event_script.x1, event_script.y1);
	}
	return 0;
}
'''


def test_the_event_script_reads_ops_that_end_at_a_semicolon(tmp_path):
    """Bug class: a script word read to the next space, so an op without numbers after its word ("key down",
    "focus") swallowed the ';' and the next op's frame, and the script stopped at its first key. The probe reads
    scripts through the host's own `event_script_next`, the transition check's among them."""
    if not cc.has_package('sdl3'):
        pytest.skip('SDL3 headers are required')
    sdl = cc.package('sdl3', link=False)
    source = (ROOT / 'port/ios/host/host_sdl.c').read_text()
    start = source.index('static struct\n{\n\tint loaded;\n\tconst char *cursor;\n\tunsigned long frame, start;\n\tint kind, step;')
    state = source[start:source.index('} event_script;', start) + len('} event_script;')]
    probe, binary = tmp_path / 'script.c', tmp_path / 'script'
    probe.write_text(SCRIPT.replace('/* FUNCTIONS */', state + '\n' + block(source, 'static void event_script_next(void)')))
    cc.build([probe], output=binary, port_stubs=True, **sdl)

    def read(script):
        lines = subprocess.run([str(binary), script], check=True, capture_output=True, text=True).stdout.splitlines()
        return [(int(frame), int(kind), int(key), float(x), float(y))
                for frame, kind, key, x, y in (line.split() for line in lines)]

    down, up = 81, 82   # SDL_SCANCODE_DOWN, SDL_SCANCODE_UP
    assert read('60 key down;75 key up;160 focus;250 move 0.5 0.17;270 move 0.5 0.80;380 key down;395 key up') == [
        (60, 2, down, 0, 0), (75, 2, up, 0, 0), (160, 3, up, 0, 0), (250, 1, up, 0.5, 0.17), (270, 1, up, 0.5, 0.8),
        (380, 2, down, 0, 0), (395, 2, up, 0, 0)]
    # every op kind before a ';', spaces around it, and a ';' at the end
    assert [op[:2] for op in read('10 leave;20 enter ; 30 focus;40 key return;;50 move 0.1 0.2;')] == [
        (10, 4), (20, 5), (30, 3), (40, 2), (50, 1)]
    assert read('10 key sideways;20 focus') == [] and read('10 hover;20 focus') == []


def test_the_event_script_says_why_it_stopped(tmp_path):
    """Bug class: a script that stops early with nothing in the log, so a run that played no events looks like one
    that did. Every way the reader gives up before the end of the script writes a "the script stops" line, and a
    script read to its end writes none."""
    if not cc.has_package('sdl3'):
        pytest.skip('SDL3 headers are required')
    sdl = cc.package('sdl3', link=False)
    source = (ROOT / 'port/ios/host/host_sdl.c').read_text()
    start = source.index('static struct\n{\n\tint loaded;\n\tconst char *cursor;\n\tunsigned long frame, start;\n\tint kind, step;')
    state = source[start:source.index('} event_script;', start) + len('} event_script;')]
    probe, binary = tmp_path / 'script.c', tmp_path / 'script'
    probe.write_text(SCRIPT.replace('/* FUNCTIONS */', state + '\n' + block(source, 'static void event_script_next(void)')))
    cc.build([probe], output=binary, port_stubs=True, **sdl)

    def play(script):
        result = subprocess.run([str(binary), script], check=True, capture_output=True, text=True)
        return len(result.stdout.splitlines()), result.stderr

    for script in ('10 focus;focus 3;30 leave', '10 focus;20;30 leave', '10 focus;20 move 0.5;30 leave',
                   '10 focus;20 move;30 leave', '10 focus;20 key sideways;30 leave', '10 focus;20 hover;30 leave'):
        ops, log = play(script)
        assert ops == 1 and log.count('the script stops') == 1, (script, log)
    ops, log = play('10 focus;20 move 0.5 0.25;30 key down;40 leave;')
    assert ops == 4 and 'the script stops' not in log and log.count('menu event script: frame') == 4, log
