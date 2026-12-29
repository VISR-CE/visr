/* The keyboard's menu keys, from xinput_sdl.c's own keyboard_gamepad: Backspace (and forward delete) is the
secondary action X, nothing else is, and a text-entry screen's Backspace never reaches the menu. */
#include <assert.h>
#include <string.h>
#include <SDL3/SDL.h>
typedef int BOOL;
typedef unsigned char BYTE;
typedef char CHAR;
typedef short SHORT;
#define TRUE 1
#define FALSE 0
#define XINPUT_GAMEPAD_A 0
#define XINPUT_GAMEPAD_B 1
#define XINPUT_GAMEPAD_X 2
#define XINPUT_GAMEPAD_Y 3
#define XINPUT_GAMEPAD_DPAD_UP 1
#define XINPUT_GAMEPAD_DPAD_DOWN 2
#define XINPUT_GAMEPAD_DPAD_LEFT 4
#define XINPUT_GAMEPAD_DPAD_RIGHT 8
#define XINPUT_GAMEPAD_START 16
#define XINPUT_GAMEPAD_BACK 32
#define XINPUT_GAMEPAD_LEFT_THUMB 64
#define PLATFORM_MOUSE_BUTTON_COUNT 8
typedef struct {unsigned short wButtons;unsigned char bAnalogButtons[8];short sThumbLX,sThumbLY,sThumbRX,sThumbRY;} XINPUT_GAMEPAD;
#include "sdl_platform.h"
#include "halo_controller_glyphs.h"
#define PROBE_DIGITAL(physical, mask, scancode, label) {physical, mask, scancode, label},
#define PROBE_ROW(button, scancode, label) {button, scancode, label},
static int glyph_x_destructive;
static BOOL text_typing, text_typing_enter_armed, text_typing_submit;
/* ANALOG */
/* TYPING */
/* KEYBOARD */
static void press(struct platform_input_state *input, int scancode) { memset(input, 0, sizeof(*input)); input->keys[scancode] = 1; input->mouse_released = TRUE; }
int main(void)
{
	struct platform_input_state input;
	XINPUT_GAMEPAD pad;
	int scancode;

	/* a list whose X deletes (profiles, gametypes): Backspace and forward delete are X and only X */
	text_typing = FALSE;
	glyph_x_destructive = TRUE;
	int const secondary[] = {SDL_SCANCODE_BACKSPACE, SDL_SCANCODE_DELETE};
	for (scancode = 0; scancode < 2; scancode++)
	{
		press(&input, secondary[scancode]); memset(&pad, 0, sizeof(pad));
		keyboard_gamepad(&input, &pad);
		assert(pad.bAnalogButtons[XINPUT_GAMEPAD_X] == 0xff);
		assert(pad.bAnalogButtons[XINPUT_GAMEPAD_B] == 0 && pad.bAnalogButtons[XINPUT_GAMEPAD_A] == 0 && !pad.wButtons);
	}
	press(&input, SDL_SCANCODE_ESCAPE); memset(&pad, 0, sizeof(pad));
	keyboard_gamepad(&input, &pad);
	assert(pad.bAnalogButtons[XINPUT_GAMEPAD_B] == 0xff && pad.bAnalogButtons[XINPUT_GAMEPAD_X] == 0);
	/* a screen whose X is a plain action (DEFAULTS applies and saves): Backspace and forward delete do nothing, E
	still presses X */
	glyph_x_destructive = FALSE;
	for (scancode = 0; scancode < 2; scancode++)
	{
		press(&input, secondary[scancode]); memset(&pad, 0, sizeof(pad));
		keyboard_gamepad(&input, &pad);
		assert(pad.bAnalogButtons[XINPUT_GAMEPAD_X] == 0 && pad.bAnalogButtons[XINPUT_GAMEPAD_B] == 0 && !pad.wButtons);
	}
	press(&input, SDL_SCANCODE_E); memset(&pad, 0, sizeof(pad));
	keyboard_gamepad(&input, &pad);
	assert(pad.bAnalogButtons[XINPUT_GAMEPAD_X] == 0xff);
	/* a text-entry screen: Backspace edits the text, the menu sees no action */
	text_typing = TRUE;
	glyph_x_destructive = TRUE;
	for (scancode = 0; scancode < 2; scancode++)
	{
		press(&input, secondary[scancode]); memset(&pad, 0, sizeof(pad));
		keyboard_gamepad(&input, &pad);
		assert(pad.bAnalogButtons[XINPUT_GAMEPAD_X] == 0 && pad.bAnalogButtons[XINPUT_GAMEPAD_B] == 0 && !pad.wButtons);
	}
	/* every key the legend names (halo_glyph_menu_key) presses the button it names, and only that one: the legend
	and the keyboard read one table, so a screen that handles the button handles the key */
	{
		static const struct { int button, scancode; char const *label; } shown[] =
			{ HALO_GLYPH_MENU_BINDINGS(PROBE_ROW) };
		int row;

		text_typing = FALSE;
		glyph_x_destructive = FALSE;
		for (row = 0; row < (int)(sizeof(shown) / sizeof(*shown)); row++)
		{
			int other;

			assert(!strcmp(halo_glyph_menu_key(shown[row].button, 0), shown[row].label));
			press(&input, shown[row].scancode); memset(&pad, 0, sizeof(pad));
			keyboard_gamepad(&input, &pad);
			for (other = 0; other < 4; other++)
				assert(pad.bAnalogButtons[other] == (other == shown[row].button ? 0xff : 0));
		}
		for (row = 0; row < (int)(sizeof(shown) / sizeof(*shown)) && shown[row].button != XINPUT_GAMEPAD_Y; row++);
		assert(row < (int)(sizeof(shown) / sizeof(*shown)) && !strcmp(shown[row].label, "Tab"));
		press(&input, SDL_SCANCODE_TAB); memset(&pad, 0, sizeof(pad));
		keyboard_gamepad(&input, &pad);
		assert(pad.bAnalogButtons[XINPUT_GAMEPAD_Y] == 0xff);
	}
	/* the digital buttons too, and no keycap below the sticks' own names a key outside the two tables: Start's is A's */
	{
		static const struct { int physical, mask, scancode; char const *label; } shown[] =
			{ HALO_GLYPH_MENU_DIGITAL_BINDINGS(PROBE_DIGITAL) };
		int row, physical;
		unsigned int named = 0x100f;

		for (row = 0; row < (int)(sizeof(shown) / sizeof(*shown)); row++)
		{
			assert(!strcmp(halo_glyph_menu_key(shown[row].physical, 0), shown[row].label));
			press(&input, shown[row].scancode); memset(&pad, 0, sizeof(pad));
			keyboard_gamepad(&input, &pad);
			assert(pad.wButtons == shown[row].mask);
			named |= 1u << shown[row].physical;
		}
		for (physical = 0; physical < 16; physical++)
			assert((*halo_glyph_menu_key(physical, 0) != 0) == ((named >> physical) & 1));
		assert(!strcmp(halo_glyph_menu_key(12, 0), halo_glyph_menu_key(XINPUT_GAMEPAD_A, 0)));
	}
	/* the legend's label names that key */
	assert(!strcmp(HALO_GLYPH_MENU_SECONDARY_LABEL, "Backspace"));
	return 0;
}
