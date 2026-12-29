/* Controller prompt identities shared by the guest and native raster service. */
#ifndef HALO_CONTROLLER_GLYPHS_H
#define HALO_CONTROLLER_GLYPHS_H

enum { HALO_GLYPH_ORIGINAL, HALO_GLYPH_HIDDEN, HALO_GLYPH_SYMBOL, HALO_GLYPH_KEYCAP };

/* One table drives the menu key presses and the labels on their keycaps. */
#define HALO_GLYPH_MENU_BINDINGS(X) \
	X(0, SDL_SCANCODE_RETURN, "Enter") \
	X(1, SDL_SCANCODE_ESCAPE, "Escape") \
	X(2, SDL_SCANCODE_E, "E") \
	X(3, SDL_SCANCODE_TAB, "Tab")

/* The secondary action (X: delete a profile or a gametype) is the key Mac keyboards label "delete", which is
Backspace; forward delete stays an alias. The legend names the first. */
#define HALO_GLYPH_MENU_SECONDARY_KEYS(X) X(SDL_SCANCODE_BACKSPACE) X(SDL_SCANCODE_DELETE)
#define HALO_GLYPH_MENU_SECONDARY_LABEL "Backspace"

/* The digital buttons' menu keys: the glyph's number, the XInput button it presses, the key, the keycap. The left
stick click is the wildcard fifth action. */
#define HALO_GLYPH_MENU_DIGITAL_BINDINGS(X) \
	X(8, XINPUT_GAMEPAD_DPAD_UP, SDL_SCANCODE_UP, "Up") \
	X(9, XINPUT_GAMEPAD_DPAD_DOWN, SDL_SCANCODE_DOWN, "Down") \
	X(10, XINPUT_GAMEPAD_DPAD_LEFT, SDL_SCANCODE_LEFT, "Left") \
	X(11, XINPUT_GAMEPAD_DPAD_RIGHT, SDL_SCANCODE_RIGHT, "Right") \
	X(13, XINPUT_GAMEPAD_BACK, SDL_SCANCODE_F1, "F1") \
	X(14, XINPUT_GAMEPAD_LEFT_THUMB, SDL_SCANCODE_R, "R")

/* The keycap of a menu button; an empty one keeps the original button art. mac: the Mac app, where F1
never reaches the game (port/macos/host_macos_shortcuts.h), so no keycap may name it. */
static inline const char *halo_glyph_menu_key(int physical, int mac)
{
#define MENU_LABEL(button, scancode, label) case button: return label;
#define MENU_DIGITAL_LABEL(physical, button, scancode, label) case physical: return label;
	if (mac && physical == 13)
		return "";
	switch (physical)
	{
		HALO_GLYPH_MENU_BINDINGS(MENU_LABEL)
		HALO_GLYPH_MENU_DIGITAL_BINDINGS(MENU_DIGITAL_LABEL)
		/* Start chooses, as A does, and the keyboard has only A's key for it (Escape is B) */
		case 12: return "Enter";
		case 16: return "WASD";
		case 17: return "Mouse";
		default: return "";
	}
#undef MENU_LABEL
#undef MENU_DIGITAL_LABEL
}

enum { HALO_GLYPH_INPUT_TOUCH = -2, HALO_GLYPH_INPUT_CONTROLLER = 0, HALO_GLYPH_INPUT_KEYBOARD = 1,
	HALO_GLYPH_INPUT_MOUSE = 2 };
struct halo_glyph_input { int source; unsigned int gamepad; };

/* Events, rather than held state, select the device. Idle and key-repeat
samples cannot steal the prompts from a more recently used device. */
static inline struct halo_glyph_input halo_glyph_input_note(
	struct halo_glyph_input previous, int source, unsigned int gamepad, int active)
{
	if (active)
	{
		previous.source = source;
		previous.gamepad = source == HALO_GLYPH_INPUT_CONTROLLER ? gamepad : 0;
	}
	return previous;
}

/* The mouse is its own source, separate from the keyboard: a click always claims
the prompts, but motion must travel this far (menu units) so a bumped desk does not. */
#define HALO_GLYPH_MOUSE_MOTION_THRESHOLD 2.0f

static inline int halo_glyph_mouse_motion_active(float dx, float dy)
{
	return dx * dx + dy * dy >= HALO_GLYPH_MOUSE_MOTION_THRESHOLD * HALO_GLYPH_MOUSE_MOTION_THRESHOLD;
}

/* The distance is summed over the motion reports since another input was last used: a mouse reporting a point at a
time has moved as far after a few reports as one report of a fast one, while a desk's wobble sums to nothing. A pause
ends the movement: two nudges minutes apart are not one movement. */
#define HALO_GLYPH_MOUSE_MOTION_PAUSE_MS 500
struct halo_glyph_motion { float x, y; unsigned long long moved_ms; };

static inline int halo_glyph_motion_note(struct halo_glyph_motion *motion, float dx, float dy, unsigned long long now_ms)
{
	if (dx == 0.0f && dy == 0.0f) return 0;
	if (now_ms - motion->moved_ms > HALO_GLYPH_MOUSE_MOTION_PAUSE_MS) motion->x = motion->y = 0.0f;
	motion->moved_ms = now_ms;
	motion->x += dx;
	motion->y += dy;
	if (!halo_glyph_mouse_motion_active(motion->x, motion->y)) return 0;
	motion->x = motion->y = 0.0f;
	return 1;
}

union SDL_Event;
void halo_controller_glyph_input_event(union SDL_Event const *event);

/* Icon indices are HUD identities, not frames in the maps' sprite atlases. */
static inline int halo_glyph_keyboard_action(int semantic)
{
	static const signed char actions[] = {13, 7, 6, 14, 4, 8, 11, 12, 5, 10};
	return semantic >= 18 && semantic < 28 ? actions[semantic - 18] : -1;
}

static inline int halo_glyph_is_axis(int physical)
{
	return physical == 6 || physical == 7 || physical == 16 || physical == 17;
}

/* SDL3 button and axis enum values: White/Black are modern shoulders. */
static inline int halo_glyph_element(int physical)
{
	static const signed char elements[] = {0, 1, 2, 3, 10, 9, 4, 5, 11, 12, 13, 14, 6, 4, 7, 8, 0, 2};
	return physical >= 0 && physical < 18 ? elements[physical] : -1;
}

/* The input the player 0 menus' prompts follow: 0 keyboard and mouse, 1 controller, 2 touch. The order is that of the
{keyboard|controller|touch} wordings in help text, which ui_widget.c indexes by it. */
enum { HALO_INPUT_KEYBOARD, HALO_INPUT_CONTROLLER, HALO_INPUT_TOUCH };
int halo_menu_input_kind(void);
/* 0 keyboard/controller, 1 mouse, 2 finger or pinch. */
int halo_menu_pointer_controls(void);
/* 1 when a menu's text field takes the system's keyboard (touch, keyboard), 0 when it opens the letter grid
(controller, mouse). */
int halo_menu_text_system(void);
/* 1 when the name grid (profile and game type names) hands off to the system's keyboard: a finger only, since the grid
already takes a keyboard's typing. */
int halo_menu_text_touch(void);

/* One record says which input the menus and the prompts follow (xinput_sdl.c's glyph_menu_input), and
halo_glyph_input_note is the only way it changes. The help wording, an option row's controls and the legend's family
are all read off that record by the functions below. The legend's family also depends on whether a keyboard is
attached (a mouse with none shows touch's), so it can differ from the controls: the mouse's controls stay 1 on either. */

/* the help wording's input: the mouse reads as the keyboard, only its legend art differs */
static inline int halo_glyph_input_kind(struct halo_glyph_input input)
{
	return input.source == HALO_GLYPH_INPUT_KEYBOARD || input.source == HALO_GLYPH_INPUT_MOUSE ? HALO_INPUT_KEYBOARD :
		input.source == HALO_GLYPH_INPUT_TOUCH ? HALO_INPUT_TOUCH : HALO_INPUT_CONTROLLER;
}

/* a text field's entry: the system's keyboard (1) for a finger or a keyboard, the letter grid (0) for a controller or a
mouse, so a player who has no keyboard in hand is never handed one */
static inline int halo_glyph_input_text_system(struct halo_glyph_input input)
{
	return input.source == HALO_GLYPH_INPUT_TOUCH || input.source == HALO_GLYPH_INPUT_KEYBOARD;
}

/* the touch half of that rule, for the name grid: a keyboard types into the grid itself, so only a finger gets the
system's keyboard there */
static inline int halo_glyph_input_text_touch(struct halo_glyph_input input)
{
	return input.source == HALO_GLYPH_INPUT_TOUCH;
}

/* an option row's controls (halo_menu_row.h): 0 arrows for a keyboard or a controller, 1 mouse, 2 finger or pinch */
static inline int halo_glyph_input_pointer_controls(struct halo_glyph_input input)
{
	return input.source == HALO_GLYPH_INPUT_MOUSE ? 1 : input.source == HALO_GLYPH_INPUT_TOUCH ? 2 : 0;
}

/* the legend's art: a controller's own (""), the keyboard's keycaps, which the mouse shares (its main and secondary
labels draw as mouse art) when a keyboard is attached, or touch's, which a mouse with no keyboard shares (the pills
are the buttons a device without a keyboard shows). The option rows' controls stay the mouse's
(halo_glyph_input_pointer_controls), so arrows and mouse-style rows do not follow the legend. */
static inline char const *halo_glyph_input_family(struct halo_glyph_input input, int keyboard_attached)
{
	return input.source == HALO_GLYPH_INPUT_KEYBOARD || (input.source == HALO_GLYPH_INPUT_MOUSE && keyboard_attached) ?
		"keyboard" : input.source == HALO_GLYPH_INPUT_TOUCH || input.source == HALO_GLYPH_INPUT_MOUSE ? "touch" : "";
}

/* SDL's numbers for the modifier keys, which this header cannot include SDL for (xinput_sdl.c, which does, asserts
them): the scancodes of the left and right Control, Shift, Alt and GUI keys are one run, and the GUI key (Command, or
the Windows key) has a modifier bit for each side. */
#define HALO_GLYPH_SCANCODE_MODIFIER_FIRST 224
#define HALO_GLYPH_SCANCODE_LEFT_GUI 227
#define HALO_GLYPH_SCANCODE_RIGHT_GUI 231
#define HALO_GLYPH_SCANCODE_MODIFIER_LAST 231
#define HALO_GLYPH_KEY_MODIFIER_GUI 0x0C00u

/* Whether a key going down is the player using the keyboard: not a repeat, a hardware keyboard (a software one's
keys stay touch input), and not a modifier alone or a chord with Command or the Windows key, which belong to the
system (the Command of Command-Tab is not the player choosing the keyboard). */
static inline int halo_glyph_key_active(int scancode, unsigned int modifiers, int repeat, int hardware_keyboard)
{
	return !repeat && hardware_keyboard &&
		!(scancode >= HALO_GLYPH_SCANCODE_MODIFIER_FIRST && scancode <= HALO_GLYPH_SCANCODE_MODIFIER_LAST) &&
		!(modifiers & HALO_GLYPH_KEY_MODIFIER_GUI);
}

/* Held state read once a frame (a pad's sticks and buttons, a desktop build's keys) counts when it starts, never
while it lasts: a key or a stick held through a mouse movement must not take the prompts back every frame. */
struct halo_glyph_edge { int held; };

static inline int halo_glyph_edge(struct halo_glyph_edge *edge, int held)
{
	int started = held && !edge->held;

	edge->held = held;
	return started;
}

/* A pad read once a frame has a bit for each control in use (a button, a trigger, a stick's axis), and one counts
when it starts though others are held: a button pressed with a stick still pushed over is the player using the pad. */
#define HALO_GLYPH_STICK_DEAD_ZONE 9000

/* a stick's axis reads both ways, a trigger's one */
static inline int halo_glyph_axis_active(int value, int trigger)
{
	return value > HALO_GLYPH_STICK_DEAD_ZONE || (!trigger && value < -HALO_GLYPH_STICK_DEAD_ZONE);
}
struct halo_glyph_held { unsigned int controls; };

static inline int halo_glyph_held_started(struct halo_glyph_held *held, unsigned int controls)
{
	int started = (controls & ~held->controls) != 0;

	held->controls = controls;
	return started;
}
struct halo_ui_pointer;
void halo_menu_pointer_activity(struct halo_ui_pointer const *pointer);
int halo_controller_glyph_request(short player, short semantic, short physical, char *label, unsigned int size);
struct host_ui_pointer;
/* the screen's secondary action (X) is destructive (it deletes): the keyboard legend names Backspace, and only then do
Backspace and forward delete press X; on any other screen X is a plain action (E) and Backspace does nothing */
void halo_controller_glyph_x_destructive(int destructive);
/* the X legend being drawn is a screen-wide action, not the focused item's secondary: the mouse legend reads
the keyboard key, never the right button (right-click is the secondary action only) */
void halo_controller_glyph_x_global(int global);
void halo_controller_glyph_pointer_activity(int menus, struct host_ui_pointer const *pointer);
#endif
