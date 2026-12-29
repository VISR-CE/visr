/* Controller handles over many reconnects (host_sdl.c), with real SDL virtual pads and the events coming through
   host_sdl_poll_event. A controller that sleeps and wakes is a new one to SDL each time. The class: an entry in a
   fixed table is given back when the thing it names goes away. Two controllers are connected, and one keeps
   reconnecting far more often than the table has room for: the other keeps its handle and its rumble, the one that
   returns reads and rumbles again, and the table still has room. The game's thread may look a controller up at any
   moment of its removal, so the probe does that too: around each close, and with the removal inside the lookup. */
#include "test_wait.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include <SDL3/SDL.h>

static void gamepad_removed(SDL_JoystickID id);
uint32_t host_sdl_gamepad_from_id(uint32_t id);
static SDL_JoystickID pulled;   /* a controller that goes away the next time it is found */

/* the other thread's lookup just before a gamepad closes, and just after */
static void close_between_lookups(SDL_Gamepad *gamepad)
{
	SDL_JoystickID id = SDL_GetGamepadID(gamepad);

	host_sdl_gamepad_from_id(id);
	SDL_CloseGamepad(gamepad);
	host_sdl_gamepad_from_id(id);
}

static SDL_Gamepad *pull(SDL_JoystickID id, SDL_Gamepad *gamepad)
{
	if (gamepad && id == pulled)
	{
		pulled = 0;
		gamepad_removed(id);
	}
	return gamepad;
}

static SDL_Gamepad *found(SDL_JoystickID id) { return pull(id, SDL_GetGamepadFromID(id)); }
static SDL_Gamepad *opened(SDL_JoystickID id) { return pull(id, SDL_OpenGamepad(id)); }
#define SDL_CloseGamepad close_between_lookups
#define SDL_GetGamepadFromID found
#define SDL_OpenGamepad opened
#include "../host/host_sdl.c"
#include "host_gamepad_merge.h"

int host_menu_text_active(void) { return 0; }
int host_menu_keyboard(void) { return 0; }
int host_menu_text_prompt(int active, const char *title, const char *text, int masked)
{ (void)active; (void)title; (void)text; (void)masked; return 0; }
/* fake: no extra window scene to look for */
void host_extra_scene_poll(void) {}
/* fake: no external display */
void host_external_poll(void) {}
/* fake: no AUDIO OUTPUT panel */
void host_audio_output_poll(void) {}
/* fake: no AUDIO OUTPUT panel */
int host_audio_output_up(void) { return 0; }
/* fake: no share sheet */
int host_window_up(void) { return 0; }
/* fake: no invite link */
void host_join_link_poll(void) {}
/* fake: SMOOTH VIEW is off */
int host_turn_warp_active(void) { return 0; }
/* fake: the game runs on this one thread */
int host_game_thread_enabled(void) { return 0; }
/* fake: the game runs on this one thread */
int host_on_main_thread(void) { return 1; }
/* fake: one thread, so no read waits for another */
unsigned long host_main_forbidden_waits(void) { return 0; }
/* fake: the age of a controller read is not under test */
void host_controller_refreshed(void) {}
static int errors;
/* fake: counts and prints errors, which the checks below expect none of */
void host_logf(int priority, const char *format, ...)
{
	va_list args;

	if (priority != HOST_LOG_ERROR) return;
	errors++;
	va_start(args, format);
	vfprintf(stderr, format, args);
	va_end(args);
	fputc('\n', stderr);
}
/* fake: the pads as they are, with no virtual pad merged */
int host_ios_gamepad_button(SDL_Gamepad *pad, int button) { return SDL_GetGamepadButton(pad, (SDL_GamepadButton)button); }

struct rumble { int low, high; };
static bool SDLCALL rumble(void *userdata, Uint16 low, Uint16 high)
{
	struct rumble *felt = userdata;

	felt->low = low;
	felt->high = high;
	return true;
}

static SDL_JoystickID attach(struct rumble *felt)
{
	SDL_VirtualJoystickDesc desc;
	SDL_JoystickID id;

	SDL_INIT_INTERFACE(&desc);
	desc.type = SDL_JOYSTICK_TYPE_GAMEPAD;
	desc.naxes = SDL_GAMEPAD_AXIS_COUNT;
	desc.nbuttons = SDL_GAMEPAD_BUTTON_COUNT;
	desc.axis_mask = (1u << SDL_GAMEPAD_AXIS_COUNT) - 1;
	desc.button_mask = (1u << SDL_GAMEPAD_BUTTON_COUNT) - 1;
	desc.name = "controller";
	desc.userdata = felt;
	desc.Rumble = rumble;
	id = SDL_AttachVirtualJoystick(&desc);
	assert(id);
	return id;
}

/* the guest's event loop: it opens a controller when it connects (sdl_platform.c) */
static void poll_events(void)
{
	SDL_Event event;

	while (host_sdl_poll_event(&event))
		if (event.type == SDL_EVENT_GAMEPAD_ADDED)
			host_sdl_open_gamepad(event.gdevice.which);
}

static int handles_used(void)
{
	int used = 0;

	for (int index = 1; index < HANDLE_COUNT; index++)
		used += handles[index].type != _handle_free;
	return used;
}

/* it rumbles, and reads a button */
static void check_works(uint32_t handle, SDL_JoystickID id, struct rumble *felt)
{
	SDL_Joystick *joystick = SDL_GetJoystickFromID(id);

	assert(handle && handle == host_sdl_gamepad_from_id(id));
	assert(host_sdl_rumble_gamepad(handle, 11, 22, 1000) && felt->low == 11 && felt->high == 22);
	assert(SDL_SetJoystickVirtualButton(joystick, SDL_GAMEPAD_BUTTON_SOUTH, true));
	SDL_UpdateJoysticks();
	assert(host_sdl_gamepad_button(handle, SDL_GAMEPAD_BUTTON_SOUTH));
	assert(SDL_SetJoystickVirtualButton(joystick, SDL_GAMEPAD_BUTTON_SOUTH, false));
	SDL_UpdateJoysticks();
	assert(!host_sdl_gamepad_button(handle, SDL_GAMEPAD_BUTTON_SOUTH));
}

int main(void)
{
	static struct host_gamepad_merge merge;
	struct rumble stays_felt = { 0 }, returns_felt = { 0 }, merged_felt = { 0 };
	SDL_JoystickID stays, returns, ports[4];
	uint32_t stays_handle;
	int used;

	alarm(TEST_WAIT_WATCHDOG_SECONDS);
	/* (virtual pads alone: none of the controllers this Mac may have) */
	SDL_SetHint(SDL_HINT_JOYSTICK_HIDAPI, "0");
	SDL_SetHint(SDL_HINT_JOYSTICK_MFI, "0");
	assert(SDL_Init(SDL_INIT_GAMEPAD));
	poll_events();
	/* (the pad port one's controller merges with, as the touch pad and the remote are) */
	merge.virtual_id = attach(&merged_felt);
	stays = attach(&stays_felt);
	poll_events();
	stays_handle = host_sdl_gamepad_from_id(stays);
	used = handles_used();
	for (int round = 0; round < 3 * HANDLE_COUNT; round++)
	{
		uint32_t handle;

		returns = attach(&returns_felt);
		poll_events();
		/* the ports' enumeration opens the first controller itself when the guest has not yet */
		assert(host_gamepad_merge_enumerate(&merge, ports, 4, NULL, NULL, NULL) == 2);
		handle = host_sdl_gamepad_from_id(returns);
		if (round % 64 == 0)
		{
			check_works(handle, returns, &returns_felt);
			check_works(stays_handle, stays, &stays_felt);
		}
		/* opened twice, as when the guest and the enumeration both do */
		assert(host_sdl_open_gamepad(returns) == handle && handle);
		/* every other time it goes away while another thread looks it up, or opens it again */
		if (round % 2)
		{
			pulled = returns;
			assert(!(round % 4 == 1 ? host_sdl_gamepad_from_id(returns) : host_sdl_open_gamepad(returns)) && !pulled);
		}
		assert(SDL_DetachVirtualJoystick(returns));
		poll_events();
		assert(!SDL_GetGamepadFromID(returns) && !host_sdl_gamepad_from_id(returns));
		assert(!host_sdl_rumble_gamepad(handle, 1, 1, 1) && !host_sdl_gamepad_button(handle, 0));
		assert(handles_used() == used);
	}
	check_works(stays_handle, stays, &stays_felt);
	/* the controller that owns port one goes and comes back: a new handle, the same rumble and buttons */
	assert(SDL_DetachVirtualJoystick(stays));
	poll_events();
	assert(host_gamepad_merge_enumerate(&merge, ports, 4, NULL, NULL, NULL) == 1 && !host_gamepad_merge_primary(&merge));
	stays = attach(&stays_felt);
	poll_events();
	host_gamepad_merge_enumerate(&merge, ports, 4, NULL, NULL, NULL);
	assert(host_gamepad_merge_primary(&merge) == SDL_GetGamepadFromID(stays));
	check_works(host_sdl_gamepad_from_id(stays), stays, &stays_felt);
	assert(!errors);
	SDL_Quit();
	printf("PASS: %d reconnects of one controller, the other's handle, buttons and rumble kept\n", 3 * HANDLE_COUNT);
	return 0;
}
