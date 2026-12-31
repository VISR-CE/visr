/*
HOST_SDL.C

SDL3 on behalf of the guest (guest/runtime/guest_sdl.c). SDL objects are
64-bit pointers, which the guest cannot hold; it gets small handles into the
table here instead.

The guest calls these on its own threads, whose stacks remain inside the
native guest arena (host_thread.c). SDL's audio thread is the exception: it has no guest stack,
so the audio callback is handed to a thread that has one.
*/

#include <mach/mach.h>
#include <mach/mach_time.h>
#include <TargetConditionals.h>
#include <CoreFoundation/CoreFoundation.h>
#include <dispatch/dispatch.h>
#if TARGET_OS_VISION
#include "host_theater.h"
#include "host_stereo.h"
#endif
#include "host_audio_session.h"
#include "host.h"
#include "host_app_version.h"
#include "host_config.h"
#include "host_cloud_saves.h"
#include "host_log_send.h"
#include "host_open_website.h"
#include "host_frame_pacer.h"
#include "host_game_thread.h"
#include "host_controller_age.h"
#include "host_pad_latch.h"
#include "host_main_thread.h"
#include "host_present_stall.h"
#include "host_startup.h"
#include "host_turn_warp.h"

#include <SDL3/SDL.h>
#include <assert.h>
#include <limits.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <pthread.h>
#include <stdatomic.h>
#include <string.h>
#include "ios_host.h"
#include "host_auto_pause.h"
#include "host_alert_wait.h"
#if HALO_NATIVE_MAC
#include "host_macos_event.h"
#include "host_macos_shortcuts.h"
#include "host_macos.h"
#endif
#include "host_join_link.h"
#include "host_external.h"
#include "../../linux/include/halo_controller_glyphs.h"
#include "host_audio_output.h"
#include "halo_host_pointer.h"
#include "halo_pointer_gate.h"
#include "host_menu_pointer.h"
#include "host_menu_gaze.h"
#include "host_development_env.h"

#define HANDLE_COUNT 256

enum handle_type
{
	_handle_free,
	_handle_window,
	_handle_context,
	_handle_gamepad,
	_handle_audio,
};

struct handle
{
	int type;
	void *object;
};

static struct handle handles[HANDLE_COUNT];
static pthread_mutex_t handle_lock = PTHREAD_MUTEX_INITIALIZER;

static uint32_t handle_new(int type, void *object)
{
	uint32_t index;

	if (!object)
		return 0;
	pthread_mutex_lock(&handle_lock);
	/* an object that already has a handle keeps it */
	for (index = 1; index < HANDLE_COUNT; index++)
	{
		if (handles[index].type == type && handles[index].object == object)
		{
			pthread_mutex_unlock(&handle_lock);
			return index;
		}
	}
	for (index = 1; index < HANDLE_COUNT; index++)
	{
		if (handles[index].type == _handle_free)
		{
			handles[index].type = type;
			handles[index].object = object;
			pthread_mutex_unlock(&handle_lock);
			return index;
		}
	}
	pthread_mutex_unlock(&handle_lock);
	host_logf(HOST_LOG_ERROR, "out of SDL handles");
	return 0;
}

/* gives back an object's handle, if it has one */
static void handle_free(int type, const void *object)
{
	pthread_mutex_lock(&handle_lock);
	for (uint32_t index = 1; index < HANDLE_COUNT; index++)
		if (handles[index].type == type && handles[index].object == object)
			handles[index] = (struct handle){ _handle_free, NULL };
	pthread_mutex_unlock(&handle_lock);
}

static void *handle_get(uint32_t handle, int type)
{
	void *object = NULL;

	if (handle == 0 || handle >= HANDLE_COUNT)
		return NULL;
	pthread_mutex_lock(&handle_lock);
	if (handles[handle].type == type)
		object = handles[handle].object;
	pthread_mutex_unlock(&handle_lock);
	return object;
}

/* ---------- general */

static void gamepad_removed(SDL_JoystickID id);
static void menu_pointer_hint(void *userdata, const char *name, const char *old_value, const char *value);
static void menu_pointer_event(const SDL_Event *event, int real_motion);
static void menu_pointer_sync(void);
static void touch_gameplay_hint(void *userdata, const char *name, const char *old_value, const char *value);
static void present_steady_hint(void *userdata, const char *name, const char *old_value, const char *value);

int host_sdl_init(uint32_t flags)
{
	static int hinted;

	if (!hinted)
	{
		hinted = 1;
		SDL_AddHintCallback("VISR_MENU_ACTIVE", menu_pointer_hint, NULL);
		SDL_AddHintCallback("VISR_TOUCH_GAMEPLAY", touch_gameplay_hint, NULL);
		SDL_AddHintCallback("VISR_PRESENT_STEADY", present_steady_hint, NULL);
	}
	return SDL_Init((SDL_InitFlags)flags);
}

#include <TargetConditionals.h>
#if TARGET_OS_TV
/* tvOS has no orientation host (host_orientation.m is not built there): always landscape */
static int host_ios_portrait_allowed(void) { return 0; }
#else
int host_ios_portrait_allowed(void);
#endif

int host_sdl_set_hint(const char *name, const char *value)
{
	/* the guest's music-off choice for the audio session; SDL has no hint for it (host_audio_session.m) */
	if(!strcmp(name, "VISR_AUDIO_MIX_ONLY"))
	{
		host_audio_session_set_mix_only(value && *value);
		return 1;
	}
	/* The guest's platform start-up asks for landscape only; where portrait
	   is allowed, the host's own orientation hint stands. */
	if (name && !strcmp(name, SDL_HINT_ORIENTATIONS) && host_ios_portrait_allowed())
		return 1;
	/* an empty value puts the hint back to its default */
	if(value && !*value)return SDL_ResetHint(name);
	return SDL_SetHint(name, value);
}

void host_sdl_get_error(char *buffer, uint32_t size)
{
	SDL_strlcpy(buffer, SDL_GetError(), size);
}

void host_sdl_scancode_name(int32_t scancode, char *buffer, uint32_t size)
{
	SDL_strlcpy(buffer, SDL_GetScancodeName((SDL_Scancode)scancode), size);
}

int32_t host_sdl_scancode_from_name(const char *name)
{
	return (int32_t)SDL_GetScancodeFromName(name);
}

int64_t host_sdl_ticks(void)
{
	return (int64_t)SDL_GetTicks();
}

int64_t host_sdl_thread_id(void)
{
	return (int64_t)SDL_GetCurrentThreadID();
}

/* ---------- video */

/* the Metal window's view (display.renderer = "metal"), whose layer the Metal
backend draws into (gpu_metal.m) */
static SDL_MetalView metal_view;
static _Atomic(void *) metal_layer;

/* Main publishes each dimension pair in one atomic value. The handle table
   already protects window identity; no SDL query runs while its lock is held. */
struct window_cache
{
	_Atomic uint64_t pixels, points;
	_Atomic SDL_WindowID id;
	_Atomic SDL_PropertiesID properties;
};
static struct window_cache window_cache[HANDLE_COUNT];

static uint64_t window_dimensions(int width, int height)
{
	return ((uint64_t)(uint32_t)width << 32) | (uint32_t)height;
}

static struct window_cache *window_cache_for(SDL_Window *window)
{
	struct window_cache *cache = NULL;

	pthread_mutex_lock(&handle_lock);
	for (unsigned i = 1; i < HANDLE_COUNT; i++)
		if (handles[i].type == _handle_window && handles[i].object == window)
		{
			cache = &window_cache[i];
			break;
		}
	pthread_mutex_unlock(&handle_lock);
	return cache;
}

/* host_event_pump calls this after SDL finishes updating native windows.
   Creation seeds the cache before returning the handle to the game. */
void host_sdl_refresh_window_cache(void)
{
	assert(host_on_main_thread());
	for (unsigned i = 1; i < HANDLE_COUNT; i++)
	{
		SDL_Window *window = handle_get(i, _handle_window);
		int width = 0, height = 0;

		if (!window)
			continue;
		bool valid = SDL_GetWindowSizeInPixels(window, &width, &height);
		atomic_store(&window_cache[i].pixels, valid ? window_dimensions(width, height) : UINT64_MAX);
		valid = SDL_GetWindowSize(window, &width, &height);
		atomic_store(&window_cache[i].points, valid ? window_dimensions(width, height) : UINT64_MAX);
		atomic_store(&window_cache[i].properties, SDL_GetWindowProperties(window));
		atomic_store(&window_cache[i].id, SDL_GetWindowID(window));
	}
}

static bool cached_window_dimensions(SDL_Window *window, int *width, int *height, int pixels)
{
	struct window_cache *cache = window_cache_for(window);
	uint64_t size = cache ? atomic_load(pixels ? &cache->pixels : &cache->points) : UINT64_MAX;

	if (size == UINT64_MAX)
		return false;
	*width = (int)(size >> 32);
	*height = (int)(uint32_t)size;
	return true;
}

void host_sdl_window_pixels(SDL_Window *window, int *width, int *height)
{
	if (host_on_main_thread())
		SDL_GetWindowSizeInPixels(window, width, height);
	else
		cached_window_dimensions(window, width, height, 1);
}

static bool window_size(SDL_Window *window, int *width, int *height)
{
	return host_on_main_thread() ? SDL_GetWindowSize(window, width, height) :
		cached_window_dimensions(window, width, height, 0);
}

static SDL_Window *window_from_id(SDL_WindowID id)
{
	if (host_on_main_thread())
		return SDL_GetWindowFromID(id);
	if (id)
		for (unsigned i = 1; i < HANDLE_COUNT; i++)
			if (atomic_load(&window_cache[i].id) == id)
				return handle_get(i, _handle_window);
	return NULL;
}

struct window_create
{
	const char *title;
	int width, height;
	SDL_WindowFlags flags;
	uint32_t handle;
	char error[256];
};

static void window_create_main(void *context)
{
	struct window_create *request = context;
	SDL_Window *window = SDL_CreateWindow(request->title, request->width, request->height, request->flags);

	/* SDL_Metal_CreateView replaces the root view; controls must attach after it. */
	if (window && (request->flags & SDL_WINDOW_METAL))
	{
#if HALO_NATIVE_MAC
		/* SDL's view would write the layer's scale and drawableSize at every resize, and SMOOTH VIEW's presenter may be
		   using the layer then. SDL reads the hint only as it creates the view; host_macos_metal_view_ready takes over */
		SDL_SetHint(SDL_HINT_VIDEO_METAL_AUTO_RESIZE_DRAWABLE, "0");
#endif
		metal_view = SDL_Metal_CreateView(window);
		atomic_store(&metal_layer, metal_view ? SDL_Metal_GetLayer(metal_view) : NULL);
		if (!metal_view)
			host_logf(HOST_LOG_ERROR, "SDL_Metal_CreateView failed: %s", SDL_GetError());
#if HALO_NATIVE_MAC
		else
			host_macos_metal_view_ready(window, metal_view);
#endif
		host_ios_touch_attach(window);
		host_external_attach(window, 1);
	}
	if (!window)
		snprintf(request->error, sizeof(request->error), "%s", SDL_GetError());
	request->handle = handle_new(_handle_window, window);
	if (request->handle)
		host_sdl_refresh_window_cache();
}

#if TARGET_OS_MACCATALYST || HALO_NATIVE_MAC || TARGET_OS_IOS
struct window_relative_mouse
{
	SDL_Window *window;
	int enabled, result;
};

static void window_relative_mouse_main(void *context)
{
	struct window_relative_mouse *request = context;

	request->result = SDL_SetWindowRelativeMouseMode(request->window, request->enabled != 0);
}

static int window_relative_mouse(SDL_Window *window, int enabled)
{
	struct window_relative_mouse request = { .window = window, .enabled = enabled };

	if (!window)
		return 0;
	host_main_sync_f(&request, window_relative_mouse_main);
	return request.result;
}

#endif

#if HALO_NATIVE_MAC
/* The shared ILP32 guest requests fullscreen on every Apple target. Native Mac
   defaults to a resizable window while honoring the existing explicit Mac settings. */
static SDL_WindowFlags native_window_flags(SDL_WindowFlags flags)
{
    char mode[32], fullscreen[16];
    const char *environment = getenv("HALO_DISPLAY_MODE");
    int wanted = 0;

    host_config_string("display.mode", "", mode, sizeof(mode));
    if (environment && *environment) snprintf(mode, sizeof(mode), "%s", environment);
    if (*mode)
    {
        wanted = !strcmp(mode, "fullscreen") || !strcmp(mode, "borderless");
        if (!wanted && strcmp(mode, "windowed"))
            host_logf(HOST_LOG_WARN, "Unknown native display.mode %s; using a window", mode);
    }
    else
    {
        environment = getenv("HALO_FULLSCREEN");
        host_config_string("display.fullscreen", "false", fullscreen, sizeof(fullscreen));
        if (environment) snprintf(fullscreen, sizeof(fullscreen), "%s", environment);
        wanted = !strcmp(fullscreen, "true") || !strcmp(fullscreen, "1");
    }
    flags = (flags & ~SDL_WINDOW_FULLSCREEN) | SDL_WINDOW_RESIZABLE;
    return wanted ? flags | SDL_WINDOW_FULLSCREEN : flags;
}
#endif

uint32_t host_sdl_create_window(const char *title, int width, int height, int64_t flags)
{
#if HALO_NATIVE_MAC
    SDL_WindowFlags requested = (SDL_WindowFlags)flags;
    flags = (int64_t)native_window_flags(requested);
    /* The shared guest supplies its original title; the native app has its own name. */
    title = "VISR";
    host_logf(HOST_LOG_INFO, "Native SDL window flags: requested 0x%llx, effective 0x%llx (%s)",
        (unsigned long long)requested, (unsigned long long)flags,
        (flags & SDL_WINDOW_FULLSCREEN) ? "explicit fullscreen" : "resizable window");
#endif
	struct window_create request = { .title = title, .width = width, .height = height, .flags = (SDL_WindowFlags)flags };

	host_main_sync_f(&request, window_create_main);
	if (request.error[0] && !host_on_main_thread())
		SDL_SetError("%s", request.error);
	return request.handle;
}

void *host_sdl_metal_layer(void)
{
	if (!host_on_main_thread())
		return atomic_load(&metal_layer);
	return metal_view ? SDL_Metal_GetLayer(metal_view) : NULL;
}

static int pinned_width, pinned_height, output_capped, output_cap_requested, native_width, native_height;

void host_sdl_pin_window_pixels(int width, int height)
{
	pinned_width = width;
	pinned_height = height;
}

void host_sdl_output_native(int width, int height, int requested_cap)
{
	native_width = width;
	native_height = height;
	output_cap_requested = requested_cap > 0 ? requested_cap : 0;
}

void host_sdl_native_output(int *width, int *height)
{
	*width = native_width;
	*height = native_height;
}

int host_sdl_output_cap_requested(void)
{
	return output_cap_requested;
}

void host_sdl_cap_output(int width, int height)
{
	host_sdl_pin_window_pixels(width, height);
	output_capped = 1;
}

void host_sdl_uncap_output(void)
{
	if (output_capped)
		host_sdl_pin_window_pixels(0, 0);
	output_capped = 0;
}

int host_sdl_output_cap(int *width, int *height)
{
	*width = output_capped ? pinned_width : 0;
	*height = output_capped ? pinned_height : 0;
	return output_capped;
}

int host_sdl_display_max_fps(void)
{
#if HALO_NATIVE_MAC
	return (int)host_macos_refresh_rate();
#else
	return 0;
#endif
}

int host_sdl_display_target_fps(void)
{
	return (int)(host_frame_rate_display_target() + 0.5);
}

void host_sdl_window_size_in_pixels(uint32_t window, int *width, int *height)
{
	SDL_Window *object = handle_get(window, _handle_window);

	*width = 0;
	*height = 0;
#if TARGET_OS_VISION
	/* theater mode: the game renders for the screen in the room, not for its
	hidden window (host_theater.m); in head-tracked stereo, for the eyes'
	views (host_stereo.m) */
	if (object && host_theater_active())
	{
		if (!host_stereo_picture_size(width, height))
			host_theater_picture_size(width, height);
		return;
	}
#endif
    if(object && host_external_size(width,height))return;
	if (object && pinned_width)
	{
		*width = pinned_width;
		*height = pinned_height;
		return;
	}
	if (object)
		host_sdl_window_pixels(object, width, height);
}

/* Menu units are sized in the current window's points, independent of its
   drawable cap, render resolution, Retina density or a resized Mac window. */
int host_sdl_menu_height_points(void)
{
	SDL_Window *window = host_sdl_window();
	int width = 0, height = 0;
	if (!window)
		return 0;
	/* External output is a TV surface; its pixel height is at least the
	   content's 480 units. The phone's window does not size its menus. */
	if (host_external_size(&width, &height))
		return height;
	if (pinned_height)
	{
		const char *text = getenv("HALO_HOST_DISPLAY");
		float scale;
		if (text && sscanf(text, "%dx%d@%f", &width, &height, &scale) == 3)
			return width < height ? width : height;
	}
	return SDL_GetWindowSize(window, &width, &height) ? height : 0;
}

int host_sdl_set_relative_mouse(uint32_t window, int enabled)
{
	SDL_Window *object = handle_get(window, _handle_window);

#if TARGET_OS_MACCATALYST || HALO_NATIVE_MAC
	/* The guest asks for the mouse to be held while the game is played. */
	return window_relative_mouse(object, enabled);
#else
#if TARGET_OS_IOS
	/* (the iOS app run on a Mac as "Designed for iPad": SDL's UIKit backend holds the mouse through
	GCMouse and prefersPointerLocked) */
	if (host_ios_app_on_mac())
		return window_relative_mouse(object, enabled);
#endif
	/* Touch screens have no cursor to hold, and SDL's relative mode would
	reroute their synthesized mouse events. */
	(void)enabled;
	return object ? 1 : 0;
#endif
}

/* Guest display math must keep landscape limits on the other Apple hosts. */
int host_display_supports_portrait(void)
{
#if TARGET_OS_IOS && !TARGET_OS_MACCATALYST && !TARGET_OS_VISION && !HALO_NATIVE_MAC
    return 1;
#else
    return 0;
#endif
}

int host_sdl_gl_set_attribute(int attribute, int value)
{
	/* EAGL exposes ES 3.0; capabilities are queried from the created context. */
	if (attribute == SDL_GL_CONTEXT_MINOR_VERSION) value = 0;
	return SDL_GL_SetAttribute((SDL_GLAttr)attribute, value);
}

uint32_t host_sdl_gl_create_context(uint32_t window)
{
	SDL_Window *object = handle_get(window, _handle_window);
	SDL_GLContext context = object ? SDL_GL_CreateContext(object) : NULL;
	if (context) { host_ios_touch_attach(object);host_external_attach(object,0); }
	return handle_new(_handle_context, context);
}

int host_sdl_gl_make_current(uint32_t window, uint32_t context)
{
	return SDL_GL_MakeCurrent(handle_get(window, _handle_window), handle_get(context, _handle_context));
}

int host_sdl_gl_set_swap_interval(int interval)
{
	return SDL_GL_SetSwapInterval(interval);
}

int host_sdl_gl_swap_window(uint32_t window)
{
	SDL_Window *object = handle_get(window, _handle_window);

	return object ? SDL_GL_SwapWindow(object) : 0;
}

/* ---------- events */

/* host_main.m: a second window scene's start, undone (see there); and its
test */
void host_extra_scene_poll(void);
void host_extra_scene_test(void);

/* (the system's keyboard, below) */
static void text_input_update(void);
/* while a share or audio output sheet is up the player's presses and
movements are the sheet's, not the game's: the game gets the releases alone,
so nothing stays held */
#if !TARGET_OS_TV && !TARGET_OS_VISION && !HALO_NATIVE_MAC
int host_menu_text_active(void);
#endif
static int held_back(const SDL_Event *event)
{
	int text_prompt = 0;
#if !TARGET_OS_TV && !TARGET_OS_VISION && !HALO_NATIVE_MAC
	text_prompt = host_menu_text_active();
#endif
	if (!text_prompt && !host_window_up() && !host_audio_output_up())
		return 0;
	switch (event->type)
	{
	case SDL_EVENT_KEY_DOWN:
	case SDL_EVENT_TEXT_INPUT:
	case SDL_EVENT_MOUSE_MOTION:
	case SDL_EVENT_MOUSE_BUTTON_DOWN:
	case SDL_EVENT_MOUSE_WHEEL:
	case SDL_EVENT_FINGER_DOWN:
	case SDL_EVENT_FINGER_MOTION:
	case SDL_EVENT_GAMEPAD_BUTTON_DOWN:
	case SDL_EVENT_GAMEPAD_AXIS_MOTION:
		return 1;
	default:
		return 0;
	}
}

#if HALO_NATIVE_MAC
/* The menu bar's Release Mouse and Back are the guest's F12 and F1 keys, pressed
for it (the physical keys are removed, below): the guest's own toggle runs, and
a press lasts several frames so a held-key reader sees it. */
#define SYNTHETIC_HOLD_MS 80
static atomic_int synthetic_requests;
static struct host_macos_key_state mac_key_state;

void host_sdl_request_key(int shortcut)
{
	atomic_fetch_or(&synthetic_requests, 1 << shortcut);
}

static int synthetic_key(SDL_Event *event)
{
	static SDL_Scancode pressed;
	static Uint64 released_at;

	if (pressed)
	{
		if (SDL_GetTicks() < released_at)
			return 0;
		SDL_zerop(event);
		event->type = SDL_EVENT_KEY_UP;
		event->key.scancode = pressed;
		pressed = SDL_SCANCODE_UNKNOWN;
		return 1;
	}
	{
		int requests = atomic_load(&synthetic_requests);
		int shortcut = (requests & (1 << HOST_MACOS_SHORTCUT_MOUSE)) ? HOST_MACOS_SHORTCUT_MOUSE :
			(requests & (1 << HOST_MACOS_SHORTCUT_BACK)) ? HOST_MACOS_SHORTCUT_BACK : HOST_MACOS_SHORTCUT_NONE;

		if (shortcut == HOST_MACOS_SHORTCUT_NONE)
			return 0;
		atomic_fetch_and(&synthetic_requests, ~(1 << shortcut));
		host_logf(HOST_LOG_INFO, "menu: %s key pressed for the game", shortcut == HOST_MACOS_SHORTCUT_MOUSE ? "F12" : "F1");
		pressed = shortcut == HOST_MACOS_SHORTCUT_MOUSE ? SDL_SCANCODE_F12 : SDL_SCANCODE_F1;
		released_at = SDL_GetTicks() + SYNTHETIC_HOLD_MS;
		SDL_zerop(event);
		event->type = SDL_EVENT_KEY_DOWN;
		event->key.scancode = pressed;
		event->key.down = true;
		/* menu-bar commands, so the game treats them as chords (the intro
		movie does not skip on them) */
		event->key.mod = SDL_KMOD_CTRL | SDL_KMOD_GUI;
		return 1;
	}
}
#endif

/* port: display.turn_warp, the mouse's motion as it arrives, for the re-aim at every refresh (host_turn_warp.h) */
static int mouse_watched;

static bool mouse_watch(void *data, SDL_Event *event)
{
	(void)data;
	if (event->type == SDL_EVENT_MOUSE_MOTION)
		host_turn_warp_mouse_fed(event->motion.xrel, event->motion.yrel);
	return true;
}

static int next_event(SDL_Event *event)
{
	if (!host_game_thread_enabled())
	{
		int more = SDL_PollEvent(event);

		host_controller_refreshed();
		return more;
	}
	/* Phase 4 pumps from the main run loop while the game drains events. */
	if (host_on_main_thread())
		host_event_pump();
	else
		/* the game thread's own poll: SDL reads controller hardware only when asked, so
		this keeps what the game reads as old as the poll, not as old as the main timer */
		host_controller_refresh_bounded();
	return SDL_PeepEvents(event, 1, SDL_GETEVENT, SDL_EVENT_FIRST, SDL_EVENT_LAST) == 1;
}

static void __attribute__((unused)) gaze_events_drain(void);

int host_sdl_poll_event(void *event)
{
#if TARGET_OS_IOS || TARGET_OS_TV || TARGET_OS_VISION
	/* Retire only presses returned by the previous guest input frame. */
	host_ios_touch_frame();
#endif
	host_pad_latch_frame(host_window_up() || host_audio_output_up());
	host_auto_pause_input_frame();
	SDL_Event host_event;
	static int test_extra_scene = -1;
	static unsigned long polls;

#if TARGET_OS_VISION
	/* the game thread's own latch points, before anything reads what they bring: a renderer the main thread left
	waiting (nothing with a frame open) and the pinches it queued. Both are empty with the game on main */
	host_theater_adopt_pending();
	gaze_events_drain();
#endif
	menu_pointer_sync();
	host_extra_scene_poll();
    host_external_poll();
    host_audio_output_poll();
#if TARGET_OS_VISION
	if (test_extra_scene < 0)
	{
		test_extra_scene = host_config_boolean("debug.test_extra_scene", 0);
	}
	/* a few seconds in, once the game's window is up */
	if (test_extra_scene && ++polls == 600)
		host_extra_scene_test();
	/* and later, that the host still reads config.toml */
	if (test_extra_scene && polls == 1800)
		host_logf(HOST_LOG_INFO, "debug.test_extra_scene: config.toml's display.theater_distance reads %.2f",
			host_config_real("display.theater_distance", -1.0));
	{
		int count = 0, held = 0;
		SDL_JoystickID *ids = SDL_GetGamepads(&count);

		for (int index = 0; ids && index < count && !held; index++)
		{
			SDL_Gamepad *gamepad = SDL_GetGamepadFromID(ids[index]);
			held = gamepad && SDL_GetGamepadButton(gamepad, SDL_GAMEPAD_BUTTON_BACK) &&
				SDL_GetGamepadButton(gamepad, SDL_GAMEPAD_BUTTON_START);
		}
		SDL_free(ids);
		host_theater_chord(held || host_spatial_sense_menus_held());
	}
	/* debug.test_theater_reopen: Exit VR if the space is open, else Enter VR,
	six times, 900 polls apart. The first is after debug.test_theater_first
	polls (900 unless set): 1 enters VR before the launch's first map is
	loaded, so the map is loaded in VR and the next switch leaves it */
	{
		static int test_theater_reopen = -1;
		static unsigned long theater_polls, theater_first;

		if (test_theater_reopen < 0)
		{
			long first = host_config_integer("debug.test_theater_first", 900);

			test_theater_reopen = host_config_boolean("debug.test_theater_reopen", 0);
			theater_first = first > 0 ? (unsigned long)first : 900;
		}
		if (test_theater_reopen && ++theater_polls >= theater_first && (theater_polls - theater_first) % 900 == 0 &&
			theater_polls <= theater_first + 4500)
			host_theater_test_toggle();
	}
#else
	(void)test_extra_scene;
	(void)polls;
#endif
	text_input_update();
	/* (a malformed join link's message, between frames: host_join_link.c) */
	host_join_link_poll();
#if HALO_NATIVE_MAC
	if (synthetic_key(&host_event))
	{
		memcpy(event, &host_event, sizeof(host_event));
		return 1;
	}
#endif
	/* with display.turn_warp off the watch is never installed and no motion touches the warp's lock */
	if (!mouse_watched && host_turn_warp_active())
	{
		mouse_watched = 1;
		SDL_AddEventWatch(mouse_watch, NULL);
	}
	do
	{
		if (!next_event(&host_event))
			return 0;
		/* (before anything can hold the event back) */
		if (host_event.type == SDL_EVENT_GAMEPAD_REMOVED)
			gamepad_removed(host_event.gdevice.which);
		/* (every motion taken off the queue counts as drained, the held back too: the re-aim's mouse) */
		if (mouse_watched && host_event.type == SDL_EVENT_MOUSE_MOTION)
			host_turn_warp_mouse_drained(host_event.motion.xrel, host_event.motion.yrel);
	}
#if HALO_NATIVE_MAC
	/* the chords and the removed function keys never reach the game (the menu
	bar items carry the chords out) */
	while (((host_event.type == SDL_EVENT_KEY_DOWN || host_event.type == SDL_EVENT_KEY_UP) &&
		host_macos_key_swallow(&mac_key_state, &host_event.key)) || held_back(&host_event));
#else
	while (held_back(&host_event));
#endif
	/* one classification per event: the menu pointer takes real_motion, the game's legend reads the zeroed deltas */
	{
		static struct halo_pointer_gate pointer_gate;
		int real_motion = halo_pointer_gate_classify(&pointer_gate, &host_event);

		menu_pointer_event(&host_event, real_motion);
	}
#if HALO_NATIVE_MAC
    host_macos_normalize_event(&host_event);
#endif
#if HALO_FRAME_PACING && (TARGET_OS_MACCATALYST || HALO_NATIVE_MAC) && defined(HALO_DEVELOPMENT_HOOKS)
	/* the Mac app's F8: the frame pacer's late start on and off while
	playing, to feel the difference (display.late_start). Development builds
	only: a release build has no such key. */
	if (host_event.type == SDL_EVENT_KEY_DOWN && !host_event.key.repeat && host_event.key.scancode == SDL_SCANCODE_F8)
		frame_pacer_late_start_toggle();
#endif
	/* the layouts agree except for the pointers of text, drop and user
	events, which the guest does not read */
	memcpy(event, &host_event, sizeof(host_event));
	return 1;
}

/* ---------- gamepads */

static atomic_int rumble_held;

int host_sdl_controller_aim_owns(uint32_t id)
{
	const char *name = SDL_GetGamepadNameForID((SDL_JoystickID)id);
	return name && strstr(name, "VR2 Sense") && host_spatial_owns_sense_controllers();
}

void host_sdl_rumble_hold(int hold)
{
	int count = 0;
	SDL_JoystickID *ids;

	atomic_store(&rumble_held, hold != 0);
	if (!hold)
		return;
	ids = SDL_GetGamepads(&count);
	for (int index = 0; ids && index < count; index++)
	{
		SDL_Gamepad *gamepad = SDL_GetGamepadFromID(ids[index]);
		if (gamepad)
			SDL_RumbleGamepad(gamepad, 0, 0, 0);
	}
	SDL_free(ids);
}

/* A controller read never waits on the main thread: the main thread can be busy for a long time,
and the wait sits right before the game uses what it read. The gamepad entry points below run in
host_main_thread.h's no-wait zone; the first wait made in one is logged as an error. Shared state
they read is atomic or SDL's own (taken under SDL's joystick lock), never main's. A development build
stops there (as the GPU owner check does). tools/test_sdl_event_callbacks.py checks the same statically. */
static void pad_read_begin(void)
{
	host_main_wait_forbid();
}

static void pad_read_end(void)
{
	static atomic_int logged;

	host_main_wait_allow();
	if (host_main_forbidden_waits() && !atomic_exchange(&logged, 1))
	{
		host_logf(HOST_LOG_ERROR, "a controller read waited on the main thread (%lu so far): reads must not",
			host_main_forbidden_waits());
#ifdef HALO_DEVELOPMENT_HOOKS
		host_crash("a controller read waited on the main thread");
#endif
	}
}

int host_sdl_get_gamepads(uint32_t *ids, int capacity)
{
	int count;

	pad_read_begin();
	count = host_ios_gamepads(ids, capacity);
	pad_read_end();
	return count;
}

/* The game's controller reads (XInputGetState, the late look's stick read) call this first: the poll's
2 ms gate and a long frame can leave them a frame behind, and only the game thread can bring the state
up to date for them (the main thread's pump does, on its timer). */
void host_sdl_update_joysticks(void)
{
	pad_read_begin();
	if (host_game_thread_enabled() && !host_on_main_thread())
		host_controller_refresh_for_read();
	else
		host_controller_sample();
	pad_read_end();
}

/* A gamepad's handle. The controller can go away on the main thread once this thread has its pointer, and its handle
with it, so one that SDL no longer has by the time it is filed gives the handle back here. */
static uint32_t gamepad_handle(SDL_JoystickID id, SDL_Gamepad *gamepad)
{
	uint32_t handle = handle_new(_handle_gamepad, gamepad);

	if (!handle || SDL_GetGamepadFromID(id) == gamepad)
		return handle;
	handle_free(_handle_gamepad, gamepad);
	return 0;
}

uint32_t host_sdl_open_gamepad(uint32_t id)
{
	SDL_Gamepad *gamepad;

	pad_read_begin();
	gamepad = SDL_OpenGamepad((SDL_JoystickID)id);
	pad_read_end();
	if (gamepad)
		host_logf(HOST_LOG_INFO, "gamepad %u: " HOST_LOG_PRIVATE " (type %d, %04x:%04x)", (unsigned)id, SDL_GetGamepadName(gamepad),
			(int)SDL_GetGamepadType(gamepad), SDL_GetGamepadVendor(gamepad), SDL_GetGamepadProduct(gamepad));
	return gamepad_handle(id, gamepad);
}

/* A controller that disconnected is closed and its handle given back: it returns as a new one, with an ID of its
own, so a handle that was kept would never be used again, and the table would run out. SDL counts every open (the
guest's on the connect event, host_gamepad_merge.h's), and nothing uses a gamepad after it disconnects, so all of
them are closed. A read on another thread that still has the pointer finds nothing: SDL checks each gamepad it is
given against those it has open. The handle goes last: until SDL has closed the gamepad, a lookup on the game's thread
would file it again. The players keep their ports (host_gamepad_seats.h). */
static void gamepad_removed(SDL_JoystickID id)
{
	SDL_Gamepad *gamepad;

	while ((gamepad = SDL_GetGamepadFromID(id)))
	{
		SDL_CloseGamepad(gamepad);
		if (SDL_GetGamepadFromID(id) != gamepad)
			handle_free(_handle_gamepad, gamepad);
	}
}

uint32_t host_sdl_gamepad_from_id(uint32_t id)
{
	return gamepad_handle(id, SDL_GetGamepadFromID(id));
}

int host_sdl_gamepad_axis(uint32_t gamepad, int axis)
{
	SDL_Gamepad *object = handle_get(gamepad, _handle_gamepad);
	int value;

	pad_read_begin();
	/* (at rest while a share sheet is up) */
	value = object && !host_window_up() && !host_audio_output_up() ? host_ios_gamepad_axis(object, axis) : 0;
	pad_read_end();
	return value;
}

int host_sdl_gamepad_button(uint32_t gamepad, int button)
{
	SDL_Gamepad *object = handle_get(gamepad, _handle_gamepad);
	int value;

	pad_read_begin();
	/* (none pressed while a share sheet is up) */
	value = object && !host_window_up() && !host_audio_output_up() ? host_ios_gamepad_button(object, button) : 0;
	pad_read_end();
	return value;
}

uint32_t host_sdl_gamepad_id(uint32_t gamepad)
{
	SDL_Gamepad *object = handle_get(gamepad, _handle_gamepad);
	uint32_t value;

	pad_read_begin();
	value = object ? host_ios_gamepad_id(object) : 0;
	pad_read_end();
	return value;
}

int host_sdl_gamepad_type(uint32_t gamepad)
{
	SDL_Gamepad *object = handle_get(gamepad, _handle_gamepad);
	int type;

	pad_read_begin();
	type = object ? host_ios_gamepad_type(object) : SDL_GAMEPAD_TYPE_UNKNOWN;
	pad_read_end();
	return type;
}

/* The guest's handle can name the virtual pad merging touch and hardware.
Resolve through the same platform service that supplies that handle's input. */
int host_sdl_gamepad_glyph(uint32_t gamepad, int physical, const char *family, char *label, unsigned int size, int player, int menus)
{
	SDL_Gamepad *object = handle_get(gamepad, _handle_gamepad);
	SDL_Gamepad *pad = object ? host_ios_gamepad_physical(object) : NULL;
	const char *symbol = NULL;
	int element = halo_glyph_element(physical);
	int host_menu_keyboard(void);

	if (!label || size < 2 || size > 128 || element < 0) return HALO_GLYPH_ORIGINAL;
	label[0] = 0;
	if (family && *family)
	{
		static const char *const symbols[] = { "a.circle", "b.circle", "x.circle", "y.circle",
			"r1.rectangle.roundedbottom", "l1.rectangle.roundedbottom", "l2.rectangle.roundedtop",
			"r2.rectangle.roundedtop", "dpad.up.filled", "dpad.down.filled", "dpad.left.filled",
			"dpad.right.filled", "line.3.horizontal.circle", "rectangle.on.rectangle.circle",
			"l.joystick.press.down", "r.joystick.press.down", "l.joystick", "r.joystick" };
		if (!strcmp(family, "missing")) return HALO_GLYPH_ORIGINAL;
		if (!strcmp(family, "xbox"))
		{
			/* These action-row buttons have no packaged Xbox bitmap. */
			if (menus && physical == 14)
				symbol = "l.joystick.press.down";
			else return HALO_GLYPH_ORIGINAL;
		}
		if (!strcmp(family, "touch")) return HALO_GLYPH_HIDDEN;
		if (!strcmp(family, "keyboard")) return HALO_GLYPH_KEYCAP;
		if (!strcmp(family, "playstation") || !strcmp(family, "switch") || !strcmp(family, "mfi"))
		{
			symbol = symbols[physical];
			if (physical < 4 && !strcmp(family, "playstation"))
			{
				static const char *const face[] = {"xmark.circle", "circle.circle", "square.circle", "triangle.circle"};
				symbol = face[physical];
			}
			if (physical < 4 && !strcmp(family, "switch"))
			{
				static const char *const face[] = {"b.circle", "a.circle", "y.circle", "x.circle"};
				symbol = face[physical];
			}
		}
	}
	if (!symbol)
	{
		int host_spatial_controller_glyph(int physical, int menus, char *label, unsigned int size);
		if (player == 0 && host_spatial_owns_sense_controllers())
			return host_spatial_controller_glyph(physical, menus, label, size) ? HALO_GLYPH_SYMBOL : HALO_GLYPH_ORIGINAL;
		if (!pad)
		{
			if (player != 0 && !object) return HALO_GLYPH_ORIGINAL;
#if TARGET_OS_TV
			/* A Siri Remote without a physical pad is not touch input. */
			if (object) return HALO_GLYPH_ORIGINAL;
#endif
			return !object && host_menu_keyboard() ? HALO_GLYPH_KEYCAP : HALO_GLYPH_HIDDEN;
		}
		SDL_GamepadType type = SDL_GetGamepadType(pad);
		if (type == SDL_GAMEPAD_TYPE_XBOX360 || type == SDL_GAMEPAD_TYPE_XBOXONE)
		{
			if (menus && physical == 14)
				symbol = "l.joystick.press.down";
			else return HALO_GLYPH_ORIGINAL;
		}
		else symbol = halo_glyph_is_axis(physical)
			? SDL_GetGamepadAppleSFSymbolsNameForAxis(pad, (SDL_GamepadAxis)element)
			: SDL_GetGamepadAppleSFSymbolsNameForButton(pad, (SDL_GamepadButton)element);
	}
	if (!symbol || !*symbol || strlen(symbol) >= size) return HALO_GLYPH_ORIGINAL;
	snprintf(label, size, "%s", symbol);
	return HALO_GLYPH_SYMBOL;
}

int host_sdl_rumble_gamepad(uint32_t gamepad, uint32_t low, uint32_t high, uint32_t milliseconds)
{
	SDL_Gamepad *object = handle_get(gamepad, _handle_gamepad);

	if (atomic_load(&rumble_held))
		low = high = milliseconds = 0;
	return object ? SDL_RumbleGamepad(object, (Uint16)low, (Uint16)high, milliseconds) : 0;
}

/* ---------- audio */

/* SDL holds its stream lock while calling audio_callback. The guest worker
must stage its PCM here: calling SDL_PutAudioStreamData from that worker would
wait for the lock held by the callback that is waiting for the worker. Only
the original SDL callback thread submits the staged samples to the stream. */
struct audio_binding
{
	uint32_t handle;
	uint32_t callback;
	uint32_t userdata;
	pthread_mutex_t lock;
	pthread_cond_t requested;
	pthread_cond_t done;
	int pending;
	int additional;
	int total;
	unsigned char *samples;
	int length;
	int capacity;
	SDL_AudioFormat format;
	int logged_output;
	/* how long the guest takes to mix (audio_callback_timing) */
	double bytes_per_second;
	Uint64 timing_since;
	unsigned long timing_callbacks, timing_late;
	double timing_slowest_ms, timing_slowest_sound_ms;
	/* SDL_GetTicksNS at the latest callback, or when the stream was opened or resumed (host_sdl_audio_stalled) */
	_Atomic Uint64 last_callback_ns;
	/* the guest's format, which every reopen keeps; and, while a reopen has failed and the slot has no stream,
	whether it was playing (host_sdl_audio_route_changed) */
	SDL_AudioSpec source;
	bool playing_when_lost;
	/* host_sdl_destroy_audio_stream: stop asks the worker to leave, exited says it has; audio_open is 0 once
	   the device is closed, so the stall watchdog ignores it */
	int stop;
	int exited;
	_Atomic int audio_open;
	/* how long one buffer of the device plays, which a route change can alter: the worker's realtime policy
	follows it (audio_binding_measure, audio_thread) */
	_Atomic Uint64 period_ns;
};

/* Every 30 seconds, how long the guest took to mix a callback's sound against how long that sound plays: a mix
slower than its sound falls behind the device, which then runs dry */
static void audio_callback_timing(struct audio_binding *binding, int additional, Uint64 began, Uint64 ended)
{
	double mix_ms = (double)(ended - began) / 1.0e6;
	double sound_ms = binding->bytes_per_second > 0.0 ? 1000.0 * (double)additional / binding->bytes_per_second : 0.0;

	if (!binding->timing_since)
		binding->timing_since = began;
	binding->timing_callbacks++;
	if (sound_ms > 0.0 && mix_ms > sound_ms)
		binding->timing_late++;
	if (mix_ms > binding->timing_slowest_ms)
	{
		binding->timing_slowest_ms = mix_ms;
		binding->timing_slowest_sound_ms = sound_ms;
	}
	if (ended - binding->timing_since >= 30 * SDL_NS_PER_SECOND)
	{
		host_logf(HOST_LOG_INFO, "audio mix: %lu callbacks in %.0f s, %lu slower than the sound they made; slowest %.2f ms for %.2f ms of sound",
			binding->timing_callbacks, (double)(ended - binding->timing_since) / 1.0e9, binding->timing_late,
			binding->timing_slowest_ms, binding->timing_slowest_sound_ms);
		binding->timing_since = ended;
		binding->timing_callbacks = binding->timing_late = 0;
		binding->timing_slowest_ms = binding->timing_slowest_sound_ms = 0.0;
	}
}

static __thread struct audio_binding *audio_worker_binding;

/* The stream's device buffer and rate as they are now. 512 frames at 48 kHz, what the guest asks for, when the
device does not say. Not from the device's own callback: the query takes the device's lock. */
static void audio_binding_measure(struct audio_binding *binding, SDL_AudioStream *stream)
{
	SDL_AudioSpec device;
	int frames = 0;

	if (!SDL_GetAudioDeviceFormat(SDL_GetAudioStreamDevice(stream), &device, &frames) || frames <= 0 || device.freq <= 0)
	{
		frames = 512;
		device.freq = 48000;
	}
	atomic_store(&binding->period_ns, (Uint64)frames * SDL_NS_PER_SECOND / (Uint64)device.freq);
}

/* The calling thread wakes once a device buffer, computes for up to 3/16 of it and has its sound ready in 3/4 of
it: 2 ms and 8 ms of the usual 10.667 ms. */
static int audio_worker_set_realtime(Uint64 period_ns)
{
	mach_timebase_info_data_t timebase;
	thread_time_constraint_policy_data_t policy;
	uint32_t period;
	mach_port_t self;
	kern_return_t result;

	mach_timebase_info(&timebase);
	period = (uint32_t)SDL_min(period_ns * timebase.denom / timebase.numer, (Uint64)UINT32_MAX);
	policy.period = period;
	policy.computation = period / 16 * 3;
	policy.constraint = period / 4 * 3;
	policy.preemptible = 1;
	self = mach_thread_self();
	result = thread_policy_set(self, THREAD_TIME_CONSTRAINT_POLICY, (thread_policy_t)&policy,
		THREAD_TIME_CONSTRAINT_POLICY_COUNT);
	mach_port_deallocate(mach_task_self(), self);
	return result == KERN_SUCCESS;
}

/* audio.worker_priority: SDL's own audio thread is time-critical and waits on this worker for each callback's
sound, so a worker at default priority (below the game thread, which is user-interactive) holds it up whenever
the cores are busy. "interactive" (default) is the game thread's class, "realtime" a time-constraint policy of
the device's period (what Core Audio's I/O threads use), "default" leaves the thread alone. */
static const char *audio_worker_set_priority(Uint64 period_ns)
{
	char mode[24];

	host_config_string("audio.worker_priority", "interactive", mode, sizeof(mode));
	if (!strcmp(mode, "default"))
		return "default";
	if (!strcmp(mode, "realtime"))
		return audio_worker_set_realtime(period_ns) ? "realtime" : "realtime refused";
	if (strcmp(mode, "interactive"))
		host_logf(HOST_LOG_WARN, "audio.worker_priority \"%s\" is not default, interactive or realtime; using interactive", mode);
	return host_thread_interactive() == 0 ? "interactive" : "interactive refused";
}

static void *audio_thread(void *context)
{
	struct audio_binding *binding = context;
	Uint64 period_ns = atomic_load(&binding->period_ns);
	const char *priority;
	int realtime;

	/* (named, so per-thread CPU lists show the game's sound mixing under its own name) */
	pthread_setname_np("audio mix");
	audio_worker_binding = binding;
	priority = audio_worker_set_priority(period_ns);
	realtime = !strcmp(priority, "realtime");
	host_logf(HOST_LOG_INFO, "audio mix worker priority: %s", priority);
	pthread_mutex_lock(&binding->lock);
	for (;;)
	{
		int additional, total;

		while (!binding->pending && !binding->stop)
			pthread_cond_wait(&binding->requested, &binding->lock);
		if (binding->stop)
		{
			binding->exited = 1;
			pthread_cond_signal(&binding->done);
			pthread_mutex_unlock(&binding->lock);
			return NULL;
		}
		additional = binding->additional;
		total = binding->total;
		pthread_mutex_unlock(&binding->lock);
		if (realtime && atomic_load(&binding->period_ns) != period_ns)
		{
			/* a reopen moved the stream to a device with another buffer */
			period_ns = atomic_load(&binding->period_ns);
			audio_worker_set_realtime(period_ns);
		}
		host_call_guest(binding->callback, binding->userdata, binding->handle, (uint32_t)additional, (uint32_t)total);
		pthread_mutex_lock(&binding->lock);
		binding->pending = 0;
		pthread_cond_signal(&binding->done);
	}
	return NULL;
}

static void SDLCALL audio_callback(void *userdata, SDL_AudioStream *stream, int additional, int total)
{
	struct audio_binding *binding = userdata;
	Uint64 began = SDL_GetTicksNS();

	atomic_store(&binding->last_callback_ns, began);

	pthread_mutex_lock(&binding->lock);
	binding->length = 0;
	binding->additional = additional;
	binding->total = total;
	binding->pending = 1;
	pthread_cond_signal(&binding->requested);
	while (binding->pending)
		pthread_cond_wait(&binding->done, &binding->lock);
	audio_callback_timing(binding, additional, began, SDL_GetTicksNS());
	if (binding->length && !SDL_PutAudioStreamData(stream, binding->samples, binding->length))
		host_logf(HOST_LOG_ERROR, "cannot submit audio: %s", SDL_GetError());
	if (!binding->logged_output && binding->format == SDL_AUDIO_F32)
	{
		const float *samples = (const float *)binding->samples;
		float peak = 0.0f;
		for (int i = 0; i < binding->length / (int)sizeof(float); ++i)
			peak = SDL_max(peak, SDL_fabsf(samples[i]));
		if (peak > 0.0001f)
		{
			host_logf(HOST_LOG_INFO, "audio output active: %d PCM bytes, peak %.4f", binding->length, peak);
			binding->logged_output = 1;
		}
	}
	pthread_mutex_unlock(&binding->lock);
}

/* the open audio streams, which host_sdl_audio_pause stops while the app is
in the background (host_lifecycle.m) */
static SDL_AudioStream *audio_streams[4];
static struct audio_binding *audio_bindings[4];

/* Keep the guest's source format stable. SDL converts it to the new route's
   device rate; changing the source rate would change the game's pitch.

   Every stream is closed before any is opened again. SDL keeps one physical
   device (on iOS, one AudioQueue) open while any stream is bound to it, so a
   stream opened before the old one closed joined the same queue, and a queue
   the system had stopped (an interruption, or a route change such as an HDMI
   display connecting mid-game) stayed silent through every later reopen. Only
   a physical device closed and opened again gets a new queue on the current
   route at its current rate and channel count.

   audio_life_lock guards audio_streams and audio_bindings, and keeps the streams and bindings in
   them alive: the game thread opens and closes them, main pauses, resumes and checks them, and the
   reopen queue (host_sdl_audio_reopen) reopens them. The order is audio_life_lock, then SDL's own
   device and stream locks, then a binding's lock, then the guest mixer's; handle_lock is taken alone
   or inside audio_life_lock and holds nothing else. So nothing the audio callback or its worker runs
   may take audio_life_lock: whoever holds it may be waiting for that callback to finish. Nor may its
   holder wait for the main thread. The callback itself never waits for it. Nor does the main thread's poll, every
   frame: a reopen holds it across the audio session's activation, and the game thread across an open. What the poll
   asks (host_sdl_audio_any_open, _open_count, _stalled) answers -1 while someone else holds it. */
static pthread_mutex_t audio_life_lock=PTHREAD_MUTEX_INITIALIZER;

static void audio_route_changed_locked(void)
{
    SDL_AudioStream *old[SDL_arraysize(audio_streams)]={0};
    bool paused[SDL_arraysize(audio_streams)];
    int count=0;
    for(size_t i=0;i<SDL_arraysize(audio_streams);i++) {
        if(!audio_bindings[i])continue;
        old[i]=audio_streams[i];
        /* (a slot whose last reopen failed has no stream: it is opened again as it was) */
        if(!old[i]){paused[i]=!audio_bindings[i]->playing_when_lost;count++;continue;}
        /* (pausing waits for a callback under way, so none runs while the streams change) */
        paused[i]=SDL_AudioStreamDevicePaused(old[i]);
        SDL_PauseAudioStreamDevice(old[i]);
        count++;
    }
    if(!count)return;
    /* the guest's calls find no stream until the replacement is in place (a put is dropped, as into a paused stream) */
    pthread_mutex_lock(&handle_lock);
    for(size_t i=0;i<SDL_arraysize(audio_streams);i++)
        if(old[i]) {handles[audio_bindings[i]->handle].object=NULL;audio_streams[i]=NULL;}
    pthread_mutex_unlock(&handle_lock);
    for(size_t i=0;i<SDL_arraysize(audio_streams);i++)
        if(old[i])SDL_DestroyAudioStream(old[i]);
    for(size_t i=0;i<SDL_arraysize(audio_streams);i++) {
        struct audio_binding *binding=audio_bindings[i];
        if(!binding)continue;
        SDL_AudioStream *replacement=SDL_OpenAudioDeviceStream(SDL_AUDIO_DEVICE_DEFAULT_PLAYBACK,&binding->source,
            binding->callback?audio_callback:NULL,binding);
        if(replacement)host_audio_session_apply();
        if(!replacement) {
            /* (the slot stays bound to its handle with no stream: host_sdl_audio_stalled asks for another try) */
            host_logf(HOST_LOG_ERROR,"audio route: cannot reopen stream: %s",SDL_GetError());
            binding->playing_when_lost=!paused[i];
            continue;
        }
        pthread_mutex_lock(&handle_lock);
        handles[binding->handle].object=replacement;
        audio_streams[i]=replacement;
        pthread_mutex_unlock(&handle_lock);
        atomic_store(&binding->last_callback_ns,SDL_GetTicksNS());
        audio_binding_measure(binding,replacement);
        if(!paused[i])SDL_ResumeAudioStreamDevice(replacement);
        SDL_AudioSpec output;
        if(SDL_GetAudioDeviceFormat(SDL_GetAudioStreamDevice(replacement),&output,NULL))
            host_logf(HOST_LOG_INFO,"audio route: stream reopened on a new device at %d Hz, %d channels (guest source %d Hz)",
                output.freq,output.channels,binding->source.freq);
    }
}

/* (the lifecycle lock keeps a route change from reading a binding that a close is freeing) */
void host_sdl_audio_route_changed(void)
{
    pthread_mutex_lock(&audio_life_lock);
    audio_route_changed_locked();
    pthread_mutex_unlock(&audio_life_lock);
}

/* A slot is open from the guest's open to its close. One whose last reopen failed has a binding and no stream, and
   still counts: its sound comes back with the next reopen. audio_life_lock is held. */
static int audio_any_open_locked(void)
{
    for(size_t i=0;i<SDL_arraysize(audio_bindings);i++)
        if(audio_bindings[i])return 1;
    return 0;
}

/* A reopen takes the system 100 ms and more, and the game waits for the main thread every frame, so it runs on a
   queue of its own, one at a time. `activate` makes the audio session active, and returns 0 to leave the streams as
   they are (an interruption still going on): it runs under audio_life_lock, so the guest cannot close its last stream
   between the check for one and the activation, and not at all while no stream is open. `done`, which may be NULL,
   runs last whether or not anything was reopened. Neither may wait for the main thread. `why` is kept until then: a
   string literal. */
struct audio_reopen_request {
    const char *why;
    int (*activate)(const char *why);
    void (*done)(void);
};
static atomic_int audio_reopenings; /* 0 or 1 */

static void audio_reopen_job(void *context)
{
    struct audio_reopen_request request=*(struct audio_reopen_request *)context;
    free(context);
    pthread_mutex_lock(&audio_life_lock);
    if(audio_any_open_locked()) {
        if(request.activate(request.why))audio_route_changed_locked();
    } else host_logf(HOST_LOG_INFO,"audio route: no sound device open, nothing to reopen (%s)",request.why);
    pthread_mutex_unlock(&audio_life_lock);
    if(request.done)request.done();
    atomic_store(&audio_reopenings,0);
}

static dispatch_queue_t audio_reopen_queue;
static void audio_reopen_queue_make(void *context)
{
    (void)context;
    audio_reopen_queue=dispatch_queue_create("audio reopen",
        dispatch_queue_attr_make_with_qos_class(DISPATCH_QUEUE_SERIAL_WITH_AUTORELEASE_POOL,QOS_CLASS_USER_INITIATED,0));
}

/* 1 when queued; 0 with one under way, whose streams come back on the route of now anyway, or no memory for it */
int host_sdl_audio_reopen(const char *why, int (*activate)(const char *why), void (*done)(void))
{
    int idle=0;
    static dispatch_once_t once;
    dispatch_once_f(&once,NULL,audio_reopen_queue_make);
    if(!atomic_compare_exchange_strong(&audio_reopenings,&idle,1))return 0;
    struct audio_reopen_request *request=malloc(sizeof(*request));
    if(!request){atomic_store(&audio_reopenings,0);return 0;}
    *request=(struct audio_reopen_request){why,activate,done};
    dispatch_async_f(audio_reopen_queue,request,audio_reopen_job);
    return 1;
}

/* 1 from a reopen's request to its end. Takes no lock. */
int host_sdl_audio_reopening(void)
{
    return atomic_load(&audio_reopenings);
}

/* 1 while the guest has any sound stream open, -1 when it is not known now (audio_life_lock is held).
   With sound off nothing is open and the audio session belongs to
   other apps, so nothing here may make it active (host_external.m's audio_hold_poll and the reopen above ask first). */
int host_sdl_audio_any_open(void)
{
    if(pthread_mutex_trylock(&audio_life_lock))return -1;
    int any=audio_any_open_locked();
    pthread_mutex_unlock(&audio_life_lock);
    return any;
}

/* how many sound streams are open (debug.audio_cycle's log), -1 when it is not known now */
int host_sdl_audio_open_count(void)
{
    int count=0;
    if(pthread_mutex_trylock(&audio_life_lock))return -1;
    for(size_t i=0;i<SDL_arraysize(audio_streams);i++)
        if(audio_streams[i])count++;
    pthread_mutex_unlock(&audio_life_lock);
    return count;
}

/* how many threads the app has (debug.audio_cycle's log) */
int host_thread_count(void)
{
    thread_act_array_t threads;
    mach_msg_type_number_t count;

    if(task_threads(mach_task_self(),&threads,&count)!=KERN_SUCCESS)return -1;
    for(mach_msg_type_number_t at=0;at<count;at++)mach_port_deallocate(mach_task_self(),threads[at]);
    vm_deallocate(mach_task_self(),(vm_address_t)threads,count*sizeof(*threads));
    return (int)count;
}

/* A stream that should be playing whose callbacks stopped coming: the system stopped the device without a
   notification that reached SDL or the route check (an interruption whose end was never sent, a route change
   while the app was in the background). now: SDL_GetTicksNS. 1 when a stream has been silent for over 1.5 s,
   -1 when it is not known now. */
static _Atomic Uint64 audio_touched_ns; /* host_sdl_audio_touch */

int host_sdl_audio_stalled(Uint64 now)
{
    int stalled=0;
    Uint64 touched=atomic_load(&audio_touched_ns);
    if(pthread_mutex_trylock(&audio_life_lock))return -1;
    for(size_t i=0;i<SDL_arraysize(audio_streams);i++) {
        struct audio_binding *binding=audio_bindings[i];
        if(!binding)continue;
        /* (a reopen that failed: another try, unless the app or the guest paused it since) */
        if(!audio_streams[i]){stalled|=binding->playing_when_lost;continue;}
        if(!binding->callback || !atomic_load(&binding->audio_open))continue;
        if(SDL_AudioStreamDevicePaused(audio_streams[i]))continue;
        Uint64 last=atomic_load(&binding->last_callback_ns);
        if(last && last<touched)last=touched;
        if(last && now>last && now-last>1500*SDL_NS_PER_MS)stalled=1;
    }
    pthread_mutex_unlock(&audio_life_lock);
    return stalled;
}

/* every stream's stall clock starts now (a system interruption has ended: host_sdl_audio_stalled). Takes no lock. */
void host_sdl_audio_touch(void)
{
	atomic_store(&audio_touched_ns, SDL_GetTicksNS());
}

/* A device that would not open is tried again when the count of chances moves (the guest polls it: guest_host.h). On
iOS the main thread's poll says when that is (host_external.m, host_audio_open_due). */
static atomic_int audio_open_refused, audio_open_chance_count, audio_return_count;
static _Atomic Uint64 audio_refused_ns;

int host_sdl_audio_open_refused(void)
{
	return atomic_load(&audio_open_refused);
}

void host_sdl_audio_open_chance(void)
{
	atomic_fetch_add(&audio_open_chance_count, 1);
}

int host_sdl_audio_returns(void)
{
	return atomic_load(&audio_return_count);
}

int host_sdl_audio_open_chances(void)
{
	int chances = atomic_load(&audio_open_chance_count);

#if !TARGET_OS_IOS || TARGET_OS_MACCATALYST
	/* no poll here: the return to the foreground (host_sdl_audio_pause), and once a minute */
	chances += atomic_load(&audio_return_count);
	if (atomic_load(&audio_open_refused))
		chances += (int)((SDL_GetTicksNS() - atomic_load(&audio_refused_ns)) / (60 * SDL_NS_PER_SECOND));
#endif
	return chances;
}

static void audio_open_result(int opened)
{
	if (!opened)
	{
		if (!atomic_load(&audio_open_refused))
			atomic_store(&audio_refused_ns, SDL_GetTicksNS());
		atomic_store(&audio_open_refused, 1);
	}
	/* (another stream's open worked, a movie's for one: so may the refused one) */
	else if (atomic_exchange(&audio_open_refused, 0))
		host_sdl_audio_open_chance();
}

void host_sdl_audio_pause(int paused)
{
	size_t index;

	if (!paused)
		atomic_fetch_add(&audio_return_count, 1);
	pthread_mutex_lock(&audio_life_lock);
	for (index = 0; index < SDL_arraysize(audio_streams); index++)
		if (audio_streams[index])
		{
			if (paused)
				SDL_PauseAudioStreamDevice(audio_streams[index]);
			else
			{
				if (audio_bindings[index])
					atomic_store(&audio_bindings[index]->last_callback_ns, SDL_GetTicksNS());
				SDL_ResumeAudioStreamDevice(audio_streams[index]);
			}
		}
		/* (a slot whose last reopen failed: its next one leaves it paused or playing as asked here) */
		else if (audio_bindings[index])
			audio_bindings[index]->playing_when_lost = !paused;
	pthread_mutex_unlock(&audio_life_lock);
}

uint32_t host_sdl_open_audio_stream(uint32_t device, const void *spec, uint32_t callback, uint32_t userdata)
{
	struct audio_binding *binding;
	SDL_AudioStream *stream;

	/* (refused like an open the system refuses, so the same rule says when to try again: host_audio_open_due) */
	if (host_external_audio_interrupted())
	{
		SDL_SetError("a system interruption holds the sound");
		audio_open_result(0);
		return 0;
	}
	binding = SDL_calloc(1, sizeof(*binding));
	if (!binding)
		return 0;
	binding->callback = callback;
	binding->userdata = userdata;
	binding->format = ((const SDL_AudioSpec *)spec)->format;
	binding->source = *(const SDL_AudioSpec *)spec;
	binding->bytes_per_second = (double)((const SDL_AudioSpec *)spec)->freq * ((const SDL_AudioSpec *)spec)->channels *
		SDL_AUDIO_BYTESIZE(binding->format);
	pthread_mutex_init(&binding->lock, NULL);
	pthread_cond_init(&binding->requested, NULL);
	pthread_cond_init(&binding->done, NULL);
	stream = SDL_OpenAudioDeviceStream((SDL_AudioDeviceID)device, spec,
		callback ? audio_callback : NULL, binding);
	audio_open_result(stream != NULL);
	if (stream)
		host_audio_session_apply();
	if (!stream)
	{
		pthread_cond_destroy(&binding->done);
		pthread_cond_destroy(&binding->requested);
		pthread_mutex_destroy(&binding->lock);
		SDL_free(binding);
		return 0;
	}
	/* the host's audio device, one of the host inputs that reaches game state (the guest mixes
	on its callback's cadence): compared between runners by tools/mac_run.py compare-inputs */
	{
		SDL_AudioSpec device_spec;
		int device_frames = 0;
		if (SDL_GetAudioDeviceFormat(SDL_GetAudioStreamDevice(stream), &device_spec, &device_frames))
			host_logf(HOST_LOG_INFO, "audio device: %d Hz, %d channels, format 0x%x, %d sample frames",
				device_spec.freq, device_spec.channels, (unsigned)device_spec.format, device_frames);
		/* a separate line: tools/mac_run.py compares "audio device:" between runners and these values differ per run */
		{
			char granted[256];

			host_audio_session_describe(granted, sizeof(granted));
			host_logf(HOST_LOG_INFO, "audio device timing: %s", granted);
		}
	}
	audio_binding_measure(binding, stream);
	/* the device starts paused, so no callback can run before this */
	pthread_mutex_lock(&audio_life_lock);
	binding->handle = handle_new(_handle_audio, stream);
	{
		size_t index;

		/* (a slot with a binding and no stream waits for its next reopen) */
		for (index = 0; index < SDL_arraysize(audio_streams); index++)
			if (!audio_bindings[index])
			{
				audio_streams[index] = stream;
                audio_bindings[index]=binding;
				break;
			}
	}
	if (callback && host_native_thread_create(audio_thread, binding, 256 * 1024) != 0)
		host_crash("cannot start the audio thread");
	atomic_store(&binding->audio_open, 1);
	pthread_mutex_unlock(&audio_life_lock);
	return binding->handle;
}

int host_sdl_put_audio_stream_data(uint32_t stream, const void *data, int length)
{
	struct audio_binding *binding = audio_worker_binding;

	if (binding && binding->handle == stream)
	{
		/* The callback is asleep until this worker signals completion. Copy
		   now because the guest's mix buffer is on its stack and is reused. */
		if (length < 0 || (!data && length) || length > INT_MAX - binding->length)
			return SDL_SetError("invalid guest audio buffer");
		int needed = binding->length + length;
		if (needed > binding->capacity)
		{
			int capacity = SDL_max(needed, 65536);
			void *samples = SDL_realloc(binding->samples, (size_t)capacity);
			if (!samples)
				return SDL_OutOfMemory();
			binding->samples = samples;
			binding->capacity = capacity;
		}
		if (length)
			SDL_memcpy(binding->samples + binding->length, data, (size_t)length);
		binding->length = needed;
		return 1;
	}
	SDL_AudioStream *object = handle_get(stream, _handle_audio);

	return object ? SDL_PutAudioStreamData(object, data, length) : 0;
}

int host_sdl_resume_audio_stream_device(uint32_t stream)
{
	SDL_AudioStream *object;
	size_t index;
	int resumed;

	pthread_mutex_lock(&audio_life_lock);
	object = handle_get(stream, _handle_audio);
	/* (a stream paused for a while is not stalled the moment it resumes: host_sdl_audio_stalled) */
	for (index = 0; index < SDL_arraysize(audio_bindings); index++)
		if (audio_bindings[index] && audio_bindings[index]->handle == stream)
		{
			atomic_store(&audio_bindings[index]->last_callback_ns, SDL_GetTicksNS());
			audio_bindings[index]->playing_when_lost = true;
		}
	resumed = object ? SDL_ResumeAudioStreamDevice(object) : 0;
	pthread_mutex_unlock(&audio_life_lock);
	return resumed;
}

/* Closes a stream for good: the device (a physical device with no stream left is closed by SDL), the worker thread,
   the binding and its handle slot. Not an audio route change: the stream is not reopened. The guest's later calls
   with the handle find nothing, as into a paused stream. */
static void audio_destroy_locked(uint32_t stream);
void host_sdl_destroy_audio_stream(uint32_t stream)
{
	pthread_mutex_lock(&audio_life_lock);
	audio_destroy_locked(stream);
	pthread_mutex_unlock(&audio_life_lock);
}

static void audio_destroy_locked(uint32_t stream)
{
	size_t index;
	struct audio_binding *binding = NULL;
	SDL_AudioStream *object;

	pthread_mutex_lock(&handle_lock);
	for (index = 0; index < SDL_arraysize(audio_bindings); index++)
		if (audio_bindings[index] && audio_bindings[index]->handle == stream)
		{
			binding = audio_bindings[index];
			break;
		}
	if (!binding)
	{
		pthread_mutex_unlock(&handle_lock);
		return;
	}
	atomic_store(&binding->audio_open, 0);
	object = audio_streams[index];
	handles[stream].object = NULL;
	audio_streams[index] = NULL;
	audio_bindings[index] = NULL;
	pthread_mutex_unlock(&handle_lock);
	/* no callback runs once SDL has destroyed the stream */
	if (object)
		SDL_DestroyAudioStream(object);
	if (binding->callback)
	{
		pthread_mutex_lock(&binding->lock);
		binding->stop = 1;
		pthread_cond_signal(&binding->requested);
		while (!binding->exited)
			pthread_cond_wait(&binding->done, &binding->lock);
		pthread_mutex_unlock(&binding->lock);
	}
	pthread_mutex_lock(&handle_lock);
	handles[stream].type = _handle_free;
	pthread_mutex_unlock(&handle_lock);
	SDL_free(binding->samples);
	pthread_cond_destroy(&binding->done);
	pthread_cond_destroy(&binding->requested);
	pthread_mutex_destroy(&binding->lock);
	SDL_free(binding);
	/* the last device gone: the session goes back to other apps, which are told they may resume */
	if (!audio_any_open_locked())
		host_audio_session_release();
}

/* ---------- the clipboard (internet play's invite links) */

int host_sdl_set_clipboard_text(const char *text)
{
	return SDL_SetClipboardText(text) ? 1 : 0;
}

void host_sdl_get_clipboard_text(char *buffer, uint32_t size)
{
	char *text = SDL_GetClipboardText();

	SDL_strlcpy(buffer, text ? text : "", size);
	SDL_free(text);
}

/* ---------- the system's keyboard (a menu's text field: a join code, a
password, a game's name)

On a phone, a tablet or a headset the keyboard is the system's, on screen,
up while the field is edited. SDL turns what is typed on it into key presses
(SDL_uikitviewcontroller.m's SDL_SendKeyboardUnicodeKey, shift held for a
capital), which the guest reads as a hardware keyboard's; its Return is a
Return key press. On an Apple TV SDL's hidden text field brings no keyboard
up, so the field is asked for with tvOS's own dialog (host_tv.m), whose text
the guest takes whole (host_sdl_text_result). Either is begun from
host_sdl_poll_event (text_input_update), which runs on the game thread when the
game thread owns the loop; every call that reaches UIKit runs on the main
thread, which UIKit needs: SDL's text input through text_input_start_main and
text_input_stop_main on host_main_sync_f, the touch and tvOS prompts through
their own host_main_sync. */

#if !TARGET_OS_TV && !TARGET_OS_VISION && !HALO_NATIVE_MAC
int host_menu_text_prompt(int on, const char *title, const char *text, int masked);
int host_menu_text_result(char *buffer, uint32_t size);
#endif
static int text_input_wanted, text_input_on, text_input_masked;
#if !TARGET_OS_TV
static int text_input_touch, text_input_touch_wanted;
static unsigned int text_input_revision, text_input_applied;
#endif
static char text_input_title[64], text_input_text[512];

void host_sdl_text_input(int on, const char *title, const char *text, int masked, int touch)
{
#if TARGET_OS_TV
	(void)touch;
#endif
	if (on)
	{
#if !TARGET_OS_TV
		text_input_revision++;
		/* the guest's answer (the menus' input is a finger), never the attached devices': a finger on an iPad with
		a keyboard attached still gets the prompt the guest is waiting on */
		text_input_touch_wanted = touch != 0;
#endif
		SDL_strlcpy(text_input_title, title ? title : "", sizeof(text_input_title));
		SDL_strlcpy(text_input_text, text ? text : "", sizeof(text_input_text));
		text_input_masked = masked != 0;
	}
	text_input_wanted = on != 0;
}

/* ---------- fingers and pointer devices in the menus (halo_host_pointer.h, host_menu_pointer.h)

One state for them all: the fingers (host_menu_pointer.m) and a mouse or
trackpad (SDL's mouse events, read in host_sdl_poll_event) add to it, and the
guest's host_ui_pointer_read takes what they did. It reports a source on every
host with a screen to touch or a mouse to move, and on the Vision Pro, where a
look and pinch drives it (host_menu_gaze.h); the Apple TV has none, and its
menus stay as they were. */

static struct host_menu_pointer menu_pointer;
/* the window's points, and the drawable the picture is fit into (host_picture_drawable), else the window's pixels; or
the part of the window the picture is on. For every source of window points: fingers, a mouse, and the scripts */
void host_menu_pointer_note_window(float surface_width, float surface_height)
{
	struct host_picture_place part;
	SDL_Window *window = host_sdl_window();
	float width = 0.0f, height = 0.0f;
	int pixel_width = 0, pixel_height = 0;

	host_picture_drawable(&width, &height);
	if ((width < 1.0f || height < 1.0f) && window)
	{
		host_sdl_window_pixels(window, &pixel_width, &pixel_height);
		width = (float)pixel_width;
		height = (float)pixel_height;
	}
	host_menu_pointer_set_window(&menu_pointer, surface_width, surface_height, width, height,
		host_external_picture_place(&part) ? &part : NULL);
}
static void (*pointer_feedback)(int);
static void (*pointer_menus_changed)(int);

struct host_menu_pointer *host_menu_pointer_shared(void)
{
	return &menu_pointer;
}

void host_ui_pointer_install(void (*feedback)(int), void (*menus_changed)(int))
{
	pointer_feedback = feedback;
	pointer_menus_changed = menus_changed;
}

/* the guest publishes VISR_MENU_ACTIVE with the menus (halo_ui_pointer_update). SDL calls this with its hints locked,
so it only notes the value; menu_pointer_sync takes it up on the next poll or read, on the main thread */
static atomic_int menu_pointer_hinted = -1;

static void menu_pointer_hint(void *userdata, const char *name, const char *old_value, const char *value)
{
	int menus = value && (value[0] == '1' || !SDL_strcasecmp(value, "true"));

	(void)userdata;
	(void)name;
	(void)old_value;
	atomic_store(&menu_pointer_hinted, menus);
}

/* the guest publishes VISR_TOUCH_GAMEPLAY while a map is running with nothing over it; the touch controls show only
then. Noted here like the menu hint and taken up by menu_pointer_sync */
static atomic_int touch_gameplay_hinted = -1;

static void touch_gameplay_hint(void *userdata, const char *name, const char *old_value, const char *value)
{
	int gameplay = value && (value[0] == '1' || !SDL_strcasecmp(value, "true"));

	(void)userdata;
	(void)name;
	(void)old_value;
	atomic_store(&touch_gameplay_hinted, gameplay);
}

/* the guest publishes VISR_PRESENT_STEADY while frames present steadily (not during map loads or movies); the
present-stall watchdog arms only then */
static void present_steady_hint(void *userdata, const char *name, const char *old_value, const char *value)
{
	(void)userdata;
	(void)name;
	(void)old_value;
	host_present_stall_steady(value && (value[0] == '1' || !SDL_strcasecmp(value, "true")));
}

static void touch_gameplay_main(void *context)
{
	host_ios_touch_gameplay_changed((int)(intptr_t)context);
}

static void menu_pointer_sync(void)
{
	int gameplay = atomic_exchange(&touch_gameplay_hinted, -1);
	int menus = atomic_exchange(&menu_pointer_hinted, -1);

	if (gameplay >= 0)
		host_main_poll_hop_f((void *)(intptr_t)gameplay, touch_gameplay_main);
	if (menus < 0)
		return;
	host_menu_pointer_set_menus(&menu_pointer, menus);
	if (pointer_menus_changed)
		pointer_menus_changed(menus);
}

void host_menu_pointer_block(int blocked)
{
	host_menu_pointer_set_blocked(&menu_pointer, blocked);
}

static void menu_pointer_event(const SDL_Event *event, int real_motion)
{
	static float wheel;
	SDL_Window *window;
	int width = 0, height = 0;

	/* Software keyboard keys must not change the last physical input. */
	if (event->type == SDL_EVENT_GAMEPAD_BUTTON_DOWN ||
		(event->type == SDL_EVENT_GAMEPAD_AXIS_MOTION && abs(event->gaxis.value) > 16000))
		menu_pointer.touch = 0;
	if (event->type == SDL_EVENT_KEY_DOWN)
	{
		int host_menu_keyboard(void);
		if (host_menu_keyboard()) menu_pointer.touch = 0;
	}

#if TARGET_OS_VISION
	/* the Vision Pro's menus are on a surface in the room, not in the window a mouse moves in; a look and pinch
	drives them (host_menu_gaze_spatial_event) */
	(void)event;
	(void)real_motion;
	(void)wheel;
	(void)window;
	(void)width;
	(void)height;
	return;
#endif
	switch (event->type)
	{
	case SDL_EVENT_WINDOW_FOCUS_LOST:
		host_menu_pointer_clear(&menu_pointer);
		return;
	case SDL_EVENT_MOUSE_MOTION:
		if (event->motion.which == SDL_TOUCH_MOUSEID || event->motion.which == SDL_PEN_MOUSEID)
			return;
		window = window_from_id(event->motion.windowID);
		break;
	case SDL_EVENT_MOUSE_BUTTON_DOWN:
	case SDL_EVENT_MOUSE_BUTTON_UP:
		if (event->button.which == SDL_TOUCH_MOUSEID || event->button.which == SDL_PEN_MOUSEID)
			return;
		window = window_from_id(event->button.windowID);
		break;
	case SDL_EVENT_MOUSE_WHEEL:
		window = window_from_id(event->wheel.windowID);
		break;
	default:
		return;
	}
	if (window && window_size(window, &width, &height))
		host_menu_pointer_note_window((float)width, (float)height);
	switch (event->type)
	{
	case SDL_EVENT_MOUSE_MOTION:
		if (real_motion)
			host_menu_pointer_device_move(&menu_pointer, event->motion.x, event->motion.y);
		else
			host_menu_pointer_device_report(&menu_pointer, event->motion.x, event->motion.y);
		break;
	case SDL_EVENT_MOUSE_BUTTON_DOWN:
	case SDL_EVENT_MOUSE_BUTTON_UP:
		if (event->button.button == SDL_BUTTON_LEFT)
			host_menu_pointer_device_button(&menu_pointer, event->button.down, event->button.x, event->button.y);
		else if (event->button.down && event->button.button == SDL_BUTTON_RIGHT)
			host_menu_pointer_device_click(&menu_pointer, 1, event->button.x, event->button.y);
		break;
	default:
		wheel += event->wheel.y;
		while (wheel >= 1.0f)
		{
			host_menu_pointer_device_wheel(&menu_pointer, 1);
			wheel -= 1.0f;
		}
		while (wheel <= -1.0f)
		{
			host_menu_pointer_device_wheel(&menu_pointer, -1);
			wheel += 1.0f;
		}
		break;
	}
}

/* ---------- look and pinch on the Vision Pro's menus (host_menu_gaze.h)

The presenters note where they drew the menus' surface (host_stereo.m, host_theater.m); Theater.swift hands each
spatial event of the immersive space to host_menu_gaze_spatial_event, on the main thread. With the game on main
the event is applied there at once; with the game thread it is queued for the game's poll (below), since the menu
pointer and the gaze state are the game thread's. */

static struct host_menu_gaze_surface gaze_surface;
/* the scripted pinch's id (HALO_MENU_POINTER_SCRIPT) */
#define MENU_SCRIPT_PINCH 9001
static struct host_menu_gaze gaze;

static double gaze_now(void)
{
	return (double)SDL_GetTicksNS() / 1e9;
}

void host_menu_gaze_note_surface(const float frame_to_origin[16], const float center[3], const float x_axis[3],
	const float y_axis[3], const float eye[3])
{
	host_menu_gaze_surface_set(&gaze_surface, frame_to_origin, center, x_axis, y_axis, eye, gaze_now());
}

static const struct host_menu_gaze_surface *gaze_surface_drawn(void)
{
	return host_menu_gaze_surface_fresh(&gaze_surface, gaze_now()) ? &gaze_surface : NULL;
}

/* A pinch arrives on the main thread (the CompositorLayer's spatial events). With the game thread the menu pointer
and the gaze state are the game thread's, so the event is queued under a lock and the game's poll applies it
(gaze_events_drain); with the game on main, or called by the game itself (the scripted pinch), it is applied at
once. */
#define GAZE_QUEUE_SIZE 64
struct gaze_queued
{
	intptr_t id;
	int phase, has_ray, has_hand;
	float ray[6], hand[3];
};
static struct gaze_queued gaze_queue[GAZE_QUEUE_SIZE];
static int gaze_queue_count;
static pthread_mutex_t gaze_queue_lock = PTHREAD_MUTEX_INITIALIZER;

static void gaze_spatial_event_apply(intptr_t id, int phase, int has_ray, const float *ray, int has_hand,
	const float *hand);

void host_menu_gaze_spatial_event(intptr_t id, int phase, int has_ray, const float *ray, int has_hand,
	const float *hand)
{
	struct gaze_queued event = { id, phase, has_ray != 0, has_hand != 0, { 0 }, { 0 } };

	if (!host_game_thread_enabled() || !host_on_main_thread())
	{
		gaze_spatial_event_apply(id, phase, has_ray, ray, has_hand, hand);
		return;
	}
	if (has_ray && ray)
		memcpy(event.ray, ray, sizeof(event.ray));
	else
		event.has_ray = 0;
	if (has_hand && hand)
		memcpy(event.hand, hand, sizeof(event.hand));
	else
		event.has_hand = 0;
	pthread_mutex_lock(&gaze_queue_lock);
	/* a full queue drops its oldest event: only a stalled game thread gets here, and the newest events matter */
	if (gaze_queue_count == GAZE_QUEUE_SIZE)
	{
		memmove(gaze_queue, gaze_queue + 1, (GAZE_QUEUE_SIZE - 1) * sizeof(*gaze_queue));
		gaze_queue_count--;
	}
	gaze_queue[gaze_queue_count++] = event;
	pthread_mutex_unlock(&gaze_queue_lock);
}

/* the game thread's poll: applies what the main thread queued, in order */
static void __attribute__((unused)) gaze_events_drain(void)
{
	struct gaze_queued events[GAZE_QUEUE_SIZE];
	int count;

	pthread_mutex_lock(&gaze_queue_lock);
	count = gaze_queue_count;
	memcpy(events, gaze_queue, count * sizeof(*events));
	gaze_queue_count = 0;
	pthread_mutex_unlock(&gaze_queue_lock);
	for (int index = 0; index < count; index++)
		gaze_spatial_event_apply(events[index].id, events[index].phase, events[index].has_ray,
			events[index].has_ray ? events[index].ray : NULL, events[index].has_hand,
			events[index].has_hand ? events[index].hand : NULL);
}

static void gaze_spatial_event_apply(intptr_t id, int phase, int has_ray, const float *ray, int has_hand,
	const float *hand)
{
	static int frames_logged;
	int tracking = gaze.tracking, clicks, taken;
	const struct host_menu_gaze_surface *surface;

	menu_pointer_sync();
	surface = gaze_surface_drawn();
	/* once, the first pinch that could be the menus' (not a scripted one): the ray, the hand and the surface as
	they arrive, so one headset run shows whether the spatial events' frame and units are the drawables' (ARKit's
	origin, meters) */
	if (!frames_logged && id != MENU_SCRIPT_PINCH && phase == HOST_MENU_GAZE_ACTIVE && !tracking &&
		host_menu_pointer_listening(&menu_pointer))
	{
		float u = -1.0f, v = -1.0f;
		int hit = surface && has_ray && host_menu_gaze_hit(surface, ray, ray + 3, HOST_MENU_GAZE_EDGE_MARGIN, &u, &v);

		frames_logged = 1;
		host_logf(HOST_LOG_INFO, "menu pointer: first pinch on a menu: ray %s%.3f %.3f %.3f toward %.3f %.3f %.3f, hand "
			"%s%.3f %.3f %.3f; surface %s at %.3f %.3f %.3f, half extents %.3f %.3f %.3f and %.3f %.3f %.3f, eyes at "
			"%.3f %.3f %.3f, noted %.3f s before; %s %.3f, %.3f", has_ray ? "" : "(none) ", has_ray ? ray[0] : 0.0f,
			has_ray ? ray[1] : 0.0f, has_ray ? ray[2] : 0.0f, has_ray ? ray[3] : 0.0f, has_ray ? ray[4] : 0.0f,
			has_ray ? ray[5] : 0.0f, has_hand ? "" : "(none) ", has_hand ? hand[0] : 0.0f, has_hand ? hand[1] : 0.0f,
			has_hand ? hand[2] : 0.0f, surface ? "drawn" : "not drawn", gaze_surface.center[0],
			gaze_surface.center[1], gaze_surface.center[2], gaze_surface.x_axis[0], gaze_surface.x_axis[1],
			gaze_surface.x_axis[2], gaze_surface.y_axis[0], gaze_surface.y_axis[1], gaze_surface.y_axis[2],
			gaze_surface.eye[0], gaze_surface.eye[1], gaze_surface.eye[2], gaze_now() - gaze_surface.drawn_at,
			hit ? "it hits at the picture's" : "it misses;", u, v);
	}
	clicks = menu_pointer.left_clicks;
	taken = host_menu_gaze_event(&gaze, &menu_pointer, surface, id, phase, has_ray ? ray : NULL,
		has_hand ? hand : NULL);
	/* each pinch the menus take, as it begins and ends (the move between is the hand's travel) */
	if (taken && !tracking)
		host_logf(HOST_LOG_INFO, "menu pointer: a pinch at %.0f, %.0f of %.0f by %.0f points on the menus",
			gaze.down_x, gaze.down_y, host_pointer_geometry_snapshot(&menu_pointer.geometry).surface_width,
			host_pointer_geometry_snapshot(&menu_pointer.geometry).surface_height);
	else if (tracking && !gaze.tracking)
		host_logf(HOST_LOG_INFO, "menu pointer: the pinch %s", phase == HOST_MENU_GAZE_CANCELLED ? "was canceled" :
			menu_pointer.left_clicks > clicks ? "let go without travel: a press" : "let go after a drag");
}

/* HALO_MENU_POINTER_SCRIPT, for runs with no finger: ops separated by ';', each "FRAME KIND ARGS", where FRAME counts
the frames a menu has been up (reads), and positions are fractions of the window: "60 tap 0.5 0.4", "90 drag 0.5 0.7
0.5 0.3" (or "90 drag 0.5 0.7 0.5 0.3 600" to hold the finger down 600 frames at the end), "120 click 0.5 0.4", "130 right 0.5 0.4", "135 move 0.5 0.4" (hover, no click), "140 wheel 2". A tap is a finger down, then up on the next frame;
a drag moves in six steps. On the Vision Pro, "150 pinch 0.5 0.4" looks at that fraction of the menus' surface in
the room (from where the eyes were when it was drawn) and pinches, letting go on the next frame or after a count of
frames given after the position ("150 pinch 0.5 0.4 90"), and "160 pinchdrag 0.5 0.4 0 6" pinches there and
moves the hand 0 cm right and 6 cm down in six steps before letting go: synthetic spatial events through the same
path as the headset's (host_menu_gaze_spatial_event), because the simulator cannot make them. With no surface drawn
in the room (the game in its window) a pinch is a tap on the window. Each op is logged, so a journey can be checked
against the log and the screenshots. */
static struct
{
	int loaded;
	const char *cursor;
	unsigned long frame;
	/* the op running */
	int kind, step, steps, hold;
	unsigned long start;
	float x0, y0, x1, y1;
} menu_script;

static void menu_script_next(void)
{
	char kind[16];
	unsigned long frame;
	int used = 0;

	menu_script.kind = 0;
	while (menu_script.cursor && *menu_script.cursor == ';')
		menu_script.cursor++;
	if (!menu_script.cursor || !*menu_script.cursor)
		return;
	menu_script.x0 = menu_script.y0 = menu_script.x1 = menu_script.y1 = 0.0f;
	if (sscanf(menu_script.cursor, "%lu %15s%n", &frame, kind, &used) < 2)
	{
		menu_script.cursor = NULL;
		return;
	}
	menu_script.cursor += used;
	menu_script.start = frame;
	menu_script.step = 0;
	menu_script.steps = 1;
	menu_script.hold = 0;
	if (!strcmp(kind, "tap") || !strcmp(kind, "click") || !strcmp(kind, "right"))
	{
		menu_script.kind = !strcmp(kind, "tap") ? 1 : !strcmp(kind, "click") ? 3 : 4;
		sscanf(menu_script.cursor, "%f %f%n", &menu_script.x0, &menu_script.y0, &used);
	}
	else if (!strcmp(kind, "move"))
	{
		/* "move x y": the mouse pointer moves there and stays (a hover, no click) */
		menu_script.kind = 9;
		sscanf(menu_script.cursor, "%f %f%n", &menu_script.x0, &menu_script.y0, &used);
	}
	else if (!strcmp(kind, "hold"))
	{
		/* "hold x y frames": touch down, stay still for the frames, lift (a drag that does not move) */
		int frames = 30;

		menu_script.kind = 2;
		sscanf(menu_script.cursor, "%f %f %d%n", &menu_script.x0, &menu_script.y0, &frames, &used);
		menu_script.x1 = menu_script.x0;
		menu_script.y1 = menu_script.y0;
		menu_script.steps = frames > 2 ? frames : 2;
	}
	else if (!strcmp(kind, "drag"))
	{
		menu_script.kind = 2;
		menu_script.steps = 8;
		sscanf(menu_script.cursor, "%f %f %f %f%n", &menu_script.x0, &menu_script.y0, &menu_script.x1, &menu_script.y1,
			&used);
		menu_script.cursor += used;
		used = 0;
		if (sscanf(menu_script.cursor, " %d%n", &menu_script.hold, &used) < 1 || menu_script.hold < 0)
			menu_script.hold = 0;
	}
	else if (!strcmp(kind, "hold"))
	{
		int hold = 0;

		menu_script.kind = 8;
		sscanf(menu_script.cursor, "%f %f %f %f %d%n", &menu_script.x0, &menu_script.y0, &menu_script.x1,
			&menu_script.y1, &hold, &used);
		menu_script.steps = 7 + (hold > 0 ? hold : 0);
	}
	else if (!strcmp(kind, "wheel"))
	{
		menu_script.kind = 5;
		sscanf(menu_script.cursor, "%f%n", &menu_script.x0, &used);
	}
	else if (!strcmp(kind, "pinch"))
	{
		int hold = 0, held = 0;

		menu_script.kind = 6;
		sscanf(menu_script.cursor, "%f %f%n", &menu_script.x0, &menu_script.y0, &used);
		/* (an optional count of frames to hold the pinch before letting go) */
		if (sscanf(menu_script.cursor + used, " %d%n", &hold, &held) == 1 && hold > 1)
		{
			menu_script.steps = hold;
			used += held;
		}
	}
	else if (!strcmp(kind, "pinchdrag"))
	{
		menu_script.kind = 7;
		menu_script.steps = 8;
		sscanf(menu_script.cursor, "%f %f %f %f%n", &menu_script.x0, &menu_script.y0, &menu_script.x1, &menu_script.y1,
			&used);
	}
	menu_script.cursor += used;
	host_logf(HOST_LOG_INFO, "menu pointer script: frame %lu %s %.3f %.3f %.3f %.3f", frame, kind, menu_script.x0,
		menu_script.y0, menu_script.x1, menu_script.y1);
}

/* a scripted pinch's step on the menus' surface in the room; 0 when none is drawn (the op is then the window's) */
static int menu_script_pinch(void)
{
	const struct host_menu_gaze_surface *surface = gaze_surface_drawn();
	const intptr_t pinch = MENU_SCRIPT_PINCH;
	float ray[6], hand[3], t;
	int phase = HOST_MENU_GAZE_ACTIVE, last = menu_script.steps;

	if (!surface && menu_script.step == 0)
	{
		host_logf(HOST_LOG_INFO, "menu pointer script: no menu surface in the room; the pinch is a tap on the window");
		menu_script.kind = menu_script.kind == 6 ? 1 : 2;
		/* (a drag on the window from the point to the point plus the travel, as fractions: a centimeter for 2%) */
		menu_script.x1 = menu_script.x0 + menu_script.x1 * 0.02f;
		menu_script.y1 = menu_script.y0 + menu_script.y1 * 0.02f;
		return 0;
	}
	if (menu_script.step == last)
		phase = HOST_MENU_GAZE_ENDED;
	if (!surface)
	{
		/* (the surface went away mid-pinch: its end still arrives) */
		host_menu_gaze_spatial_event(pinch, phase, 0, NULL, 0, NULL);
		menu_script.step++;
		if (menu_script.step > last)
			menu_script_next();
		return 1;
	}
	/* the eyes look at the fraction of the surface from where they were; the hand rests 30 cm below them and 30 cm
	along the look, and moves along the surface's width and height */
	{
		float width = sqrtf(host_menu_gaze_dot(surface->x_axis, surface->x_axis));
		float height = sqrtf(host_menu_gaze_dot(surface->y_axis, surface->y_axis)), length;

		for (int i = 0; i < 3; i++)
		{
			ray[i] = surface->eye[i];
			ray[3 + i] = surface->center[i] + (2.0f * menu_script.x0 - 1.0f) * surface->x_axis[i] +
				(1.0f - 2.0f * menu_script.y0) * surface->y_axis[i] - ray[i];
		}
		length = sqrtf(host_menu_gaze_dot(ray + 3, ray + 3));
		t = menu_script.kind == 7 && menu_script.step > 0 ?
			fminf(1.0f, (float)menu_script.step / (float)(last - 2)) : 0.0f;
		for (int i = 0; i < 3; i++)
			hand[i] = ray[i] + (i == 1 ? -0.3f : 0.0f) + (length > 0.0f ? 0.3f * ray[3 + i] / length : 0.0f) +
				t * 0.01f * (menu_script.x1 * surface->x_axis[i] / width - menu_script.y1 * surface->y_axis[i] / height);
	}
	host_menu_gaze_spatial_event(pinch, phase, 1, ray, 1, hand);
	menu_script.step++;
	if (menu_script.step > last)
		menu_script_next();
	return 1;
}

static void menu_script_run(void)
{
	SDL_Window *window = host_sdl_window();
	int width = 0, height = 0;
	float x, y, t;

	if (!menu_script.loaded)
	{
		menu_script.loaded = 1;
		menu_script.cursor = host_development_getenv("HALO_MENU_POINTER_SCRIPT");
		menu_script_next();
	}
	menu_script.frame++;
	if (!menu_script.kind || !window || !window_size(window, &width, &height) ||
		menu_script.frame < menu_script.start + (unsigned long)menu_script.step)
		return;
	if ((menu_script.kind == 6 || menu_script.kind == 7) && menu_script_pinch())
		return;
	host_menu_pointer_note_window((float)width, (float)height);
	t = menu_script.kind == 8 ? fminf(1.0f, (float)menu_script.step / 6.0f) :
		menu_script.steps > 1 ? (float)menu_script.step / (float)(menu_script.steps - 1) : 0.0f;
	x = (menu_script.x0 + (menu_script.x1 - menu_script.x0) * t) * (float)width;
	y = (menu_script.y0 + (menu_script.y1 - menu_script.y0) * t) * (float)height;
	switch (menu_script.kind)
	{
	case 1:
	case 2:
	case 8:
		if (menu_script.step == 0)
			host_menu_pointer_touch_begin(&menu_pointer, 9000, x, y);
		else if (menu_script.step < menu_script.steps)
			host_menu_pointer_touch_move(&menu_pointer, 9000, x, y);
		if (menu_script.kind == 1 && menu_script.step == 1)
			host_menu_pointer_touch_end(&menu_pointer, 9000);
		if (menu_script.kind == 2 && menu_script.step == menu_script.steps + menu_script.hold)
			host_menu_pointer_touch_end(&menu_pointer, 9000);
		menu_script.step++;
		if (menu_script.kind == 1 ? menu_script.step > 1 : menu_script.step > menu_script.steps + menu_script.hold)
			menu_script_next();
		return;
	case 3:
	case 4:
		host_menu_pointer_device_move(&menu_pointer, x, y);
		host_menu_pointer_device_click(&menu_pointer, menu_script.kind == 4, x, y);
		break;
	case 9:
		host_menu_pointer_device_move(&menu_pointer, x, y);
		break;
	default:
		host_menu_pointer_device_wheel(&menu_pointer, (int)menu_script.x0);
		break;
	}
	menu_script_next();
}

/* HALO_MENU_EVENT_SCRIPT: real SDL events pushed into SDL's queue, so they take every path a user's do (the pointer
gate, the legend's classifier, the guest's key and mouse state, the menu pointer), where HALO_MENU_POINTER_SCRIPT
calls the menu pointer directly. Ops separated by ';', each "FRAME KIND ARGS", FRAME counting the frames a menu has
been up: "60 move 0.5 0.4" (the mouse moves there in six steps from where it was), "90 key down" (pressed, released
on the next frame; up, down, left, right, return, escape, space, backspace), "120 focus" (the window loses focus and
gets it back on the next frame, then the system reports the cursor where it already is: what Cmd-Tab away and back
does), "130 leave" and "140 enter" (the pointer leaves or enters the window, then a position report). Each op is
logged. */
static struct
{
	int loaded;
	const char *cursor;
	unsigned long frame, start;
	int kind, step;
	float x0, y0, x1, y1;
	int known;
	float x, y;
	SDL_Scancode scancode;
} event_script;

static void event_script_next(void)
{
	char kind[16], name[16];
	unsigned long frame;
	int used = 0;

	event_script.kind = 0;
	while (event_script.cursor && (*event_script.cursor == ';' || *event_script.cursor == ' '))
		event_script.cursor++;
	if (!event_script.cursor || !*event_script.cursor)
		return;
	/* (a word ends at the ';' that ends its op as well as at a space: "90 key down;120 focus;130 leave") */
	if (sscanf(event_script.cursor, "%lu %15[^; \t]%n", &frame, kind, &used) < 2)
	{
		host_logf(HOST_LOG_INFO, "menu event script: no frame number and op at \"%.24s\"; the script stops",
			event_script.cursor);
		event_script.cursor = NULL;
		return;
	}
	event_script.cursor += used;
	used = 0;
	event_script.start = frame;
	event_script.step = 0;
	event_script.x1 = event_script.y1 = 0.0f;
	if (!strcmp(kind, "move"))
	{
		if (sscanf(event_script.cursor, "%f %f%n", &event_script.x1, &event_script.y1, &used) < 2)
		{
			host_logf(HOST_LOG_INFO, "menu event script: frame %lu move needs x and y; the script stops", frame);
			event_script.cursor = NULL;
			return;
		}
		event_script.kind = 1;
	}
	else if (!strcmp(kind, "key"))
	{
		static const struct { const char *name; SDL_Scancode scancode; } keys[] = {
			{"up", SDL_SCANCODE_UP}, {"down", SDL_SCANCODE_DOWN}, {"left", SDL_SCANCODE_LEFT},
			{"right", SDL_SCANCODE_RIGHT}, {"return", SDL_SCANCODE_RETURN}, {"escape", SDL_SCANCODE_ESCAPE},
			{"space", SDL_SCANCODE_SPACE}, {"backspace", SDL_SCANCODE_BACKSPACE}};

		event_script.kind = 2;
		event_script.scancode = SDL_SCANCODE_UNKNOWN;
		name[0] = 0;
		sscanf(event_script.cursor, " %15[^; \t]%n", name, &used);
		for (unsigned i = 0; i < sizeof(keys) / sizeof(keys[0]); i++)
			if (!strcmp(name, keys[i].name))
				event_script.scancode = keys[i].scancode;
		if (event_script.scancode == SDL_SCANCODE_UNKNOWN)
		{
			host_logf(HOST_LOG_INFO, "menu event script: unknown key %s; the script stops", name);
			event_script.kind = 0;
			event_script.cursor = NULL;
			return;
		}
	}
	else if (!strcmp(kind, "focus"))
		event_script.kind = 3;
	else if (!strcmp(kind, "leave"))
		event_script.kind = 4;
	else if (!strcmp(kind, "enter"))
		event_script.kind = 5;
	else
	{
		host_logf(HOST_LOG_INFO, "menu event script: unknown op %s; the script stops", kind);
		event_script.cursor = NULL;
		return;
	}
	event_script.cursor += used;
	host_logf(HOST_LOG_INFO, "menu event script: frame %lu %s %.3f %.3f", frame, kind, event_script.x1,
		event_script.y1);
}

static void event_script_push_motion(SDL_Window *window, float x, float y)
{
	SDL_Event event;

	memset(&event, 0, sizeof(event));
	event.type = SDL_EVENT_MOUSE_MOTION;
	event.motion.windowID = SDL_GetWindowID(window);
	event.motion.which = 0; /* (SDL's global mouse ID, which every pointer event outside relative mode carries) */
	event.motion.x = x;
	event.motion.y = y;
	event.motion.xrel = event_script.known ? x - event_script.x : 0.0f;
	event.motion.yrel = event_script.known ? y - event_script.y : 0.0f;
	event_script.known = 1;
	event_script.x = x;
	event_script.y = y;
	SDL_PushEvent(&event);
}

static void event_script_push_window(SDL_Window *window, SDL_EventType type)
{
	SDL_Event event;

	memset(&event, 0, sizeof(event));
	event.type = type;
	event.window.windowID = SDL_GetWindowID(window);
	SDL_PushEvent(&event);
}

static void event_script_run(void)
{
	SDL_Window *window = host_sdl_window();
	int width = 0, height = 0;

	if (!event_script.loaded)
	{
		event_script.loaded = 1;
		event_script.cursor = host_development_getenv("HALO_MENU_EVENT_SCRIPT");
		event_script_next();
	}
	event_script.frame++;
	if (!event_script.kind || !window || !window_size(window, &width, &height) ||
		event_script.frame < event_script.start + (unsigned long)event_script.step)
		return;
	switch (event_script.kind)
	{
	case 1:
	{
		/* six steps from where the mouse was (from the target itself the first time) */
		float t = (float)(event_script.step + 1) / 6.0f;

		if (event_script.step == 0)
		{
			event_script.x0 = event_script.known ? event_script.x / (float)width : event_script.x1;
			event_script.y0 = event_script.known ? event_script.y / (float)height : event_script.y1;
		}
		event_script_push_motion(window, (event_script.x0 + (event_script.x1 - event_script.x0) * t) * (float)width,
			(event_script.y0 + (event_script.y1 - event_script.y0) * t) * (float)height);
		if (++event_script.step < 6)
			return;
		break;
	}
	case 2:
	{
		SDL_Event event;

		memset(&event, 0, sizeof(event));
		event.type = event_script.step == 0 ? SDL_EVENT_KEY_DOWN : SDL_EVENT_KEY_UP;
		event.key.windowID = SDL_GetWindowID(window);
		event.key.which = 0;
		event.key.scancode = event_script.scancode;
		event.key.key = SDL_GetKeyFromScancode(event_script.scancode, SDL_KMOD_NONE, false);
		event.key.down = event_script.step == 0;
		SDL_PushEvent(&event);
		if (++event_script.step < 2)
			return;
		break;
	}
	default:
		/* focus: lost, then gained on the next frame; leave and enter: one event. Each ends with the system's
		position report where the cursor already is (a motion with no delta) */
		if (event_script.kind == 3 && event_script.step == 0)
		{
			event_script_push_window(window, SDL_EVENT_WINDOW_FOCUS_LOST);
			event_script.step++;
			return;
		}
		event_script_push_window(window, event_script.kind == 3 ? SDL_EVENT_WINDOW_FOCUS_GAINED :
			event_script.kind == 4 ? SDL_EVENT_WINDOW_MOUSE_LEAVE : SDL_EVENT_WINDOW_MOUSE_ENTER);
		if (event_script.known)
		{
			float x = event_script.x, y = event_script.y;

			event_script.known = 0; /* (the report carries no delta) */
			event_script_push_motion(window, x, y);
		}
		break;
	}
	event_script_next();
}

int host_menu_touch(void)
{
#if !TARGET_OS_TV && !TARGET_OS_VISION && !HALO_NATIVE_MAC
	int host_menu_keyboard(void);
	return host_menu_pointer_auto_keyboard(&menu_pointer, host_menu_keyboard());
#else
	return 0;
#endif
}

void host_ui_pointer_read(struct host_ui_pointer *pointer)
{
	memset(pointer, 0, sizeof(*pointer));
	menu_pointer_sync();
#if !TARGET_OS_TV
	menu_script_run();
	event_script_run();
	host_menu_pointer_read(&menu_pointer, pointer);
#endif
}

void host_ui_pointer_feedback(int kind)
{
	if (pointer_feedback)
		pointer_feedback(kind);
}

int host_sdl_text_result(char *buffer, uint32_t size)
{
#if TARGET_OS_TV
	return host_tv_text_result(buffer, size);
#elif !TARGET_OS_VISION && !HALO_NATIVE_MAC
	return text_input_touch ? host_menu_text_result(buffer, size) : 0;
#else
	(void)buffer;
	(void)size;
	return 0;
#endif
}

#if !TARGET_OS_TV
static void text_input_start_main(void *window)
{
	SDL_StartTextInput((SDL_Window *)window);
}

static void text_input_stop_main(void *window)
{
	SDL_StopTextInput((SDL_Window *)window);
}
#endif

static void text_input_update(void)
{
	SDL_Window *window;

#if TARGET_OS_TV
	host_tv_text_prompt_tick();
#endif
	if (!(window = host_sdl_window())) return;
#if !TARGET_OS_TV
	if (text_input_applied != text_input_revision)
	{
#if !TARGET_OS_VISION && !HALO_NATIVE_MAC
		if (text_input_touch) host_menu_text_prompt(0, NULL, NULL, 0);
#endif
		/* (on the main thread, like every stop and start: SDL removes a UIKit text view, and UIKit's keyboard
		queue asserts when that comes from the game thread while the keyboard is still coming up) */
		/* (host_main_poll_hop_f: waited for, except on visionOS, where the poll runs inside the Compositor's open
		frame and a wait would hold the head-tracked picture still while UIKit builds or removes the text view; the
		stop and the start below reach main in the order they are made) */
		if (text_input_on && !text_input_touch) host_main_poll_hop_f(window, text_input_stop_main);
		text_input_on = 0;
		text_input_applied = text_input_revision;
	}
#endif
	if (text_input_wanted == text_input_on) return;
#if TARGET_OS_TV
	if (host_tv_text_prompt(text_input_wanted, text_input_title, text_input_text, text_input_masked))
		text_input_on = text_input_wanted;
#else
#if !TARGET_OS_VISION && !HALO_NATIVE_MAC
	if (text_input_wanted && !text_input_on)
		text_input_touch = text_input_touch_wanted;
	if (text_input_touch)
	{
		if (host_menu_text_prompt(text_input_wanted, text_input_title, text_input_text, text_input_masked))
			text_input_on = text_input_wanted;
		return;
	}
#endif
	text_input_on = text_input_wanted;
	/* SDL builds and removes a Cocoa or UIKit text view here, so it runs on the
	   main thread when the game thread owns this loop */
	host_main_poll_hop_f(window, text_input_on ? text_input_start_main : text_input_stop_main);
	if (text_input_on)
		host_logf(HOST_LOG_INFO, "keyboard: up for a text field");
#endif
}

/* the guest's window (host_sdl_create_window makes one), for the GPU backend's
present in the host (gpu_gl.c, host_gpu.c) */
SDL_Window *host_sdl_window(void)
{
	unsigned index;

	for (index = 1; index < HANDLE_COUNT; index++)
	{
		SDL_Window *window = handle_get(index, _handle_window);
		if (window)
			return window;
	}
	return NULL;
}

/* UIKit renders to a view framebuffer, rather than framebuffer zero. */
uint32_t host_ios_default_framebuffer(void)
{
	SDL_Window *window = host_sdl_window();

	if (!window)
		return 0;
	/* Property values are thread-safe; obtaining the window's property group
	   is main-only and can lazily allocate it (SDL_video.c). Keep the GL value
	   live, since creating or resizing its view can replace the framebuffer. */
	struct window_cache *cache = window_cache_for(window);
	SDL_PropertiesID properties = host_on_main_thread() ? SDL_GetWindowProperties(window) :
		(cache ? atomic_load(&cache->properties) : 0);
	return (uint32_t)SDL_GetNumberProperty(properties,
		SDL_PROP_WINDOW_UIKIT_OPENGL_FRAMEBUFFER_NUMBER, 0);
}

/* ---------- messages for the player (sdl_platform.c, guest_sdl.c) */

/* Android's short toast; iOS has none, so the message isn't shown */
int host_sdl_show_toast(const char *message, int duration, int gravity, int x, int y)
{
	(void)message;
	(void)duration;
	(void)gravity;
	(void)x;
	(void)y;
	return 0;
}

int host_sdl_show_simple_message_box(unsigned int flags, const char *title, const char *message)
{
	/* (one that went away unanswered was shown: nothing waits on an OK, so it is not shown again) */
	if (host_alert(title, message, "OK", NULL) != -1)
		return 1;
	return SDL_ShowSimpleMessageBox((SDL_MessageBoxFlags)flags, title, message, host_sdl_window());
}

int host_sdl_show_message_box(unsigned int flags, const char *title, const char *message, const char *first,
	const char *second)
{
	int shown = host_alert(title, message, first, second);
	SDL_MessageBoxButtonData buttons[2] = {
		{ SDL_MESSAGEBOX_BUTTON_RETURNKEY_DEFAULT, 0, first },
		{ SDL_MESSAGEBOX_BUTTON_ESCAPEKEY_DEFAULT, 1, second },
	};
	SDL_MessageBoxData data = { (SDL_MessageBoxFlags)flags, host_sdl_window(), title, message, second ? 2 : 1,
		buttons, NULL };
	int answer = -1;

	/* unanswered: no button, as when no box could be shown. Every question the game asks takes that for its no
	(platform_ask: a link is not joined, internet play stays off) */
	if (shown == HOST_ALERT_UNANSWERED)
		return -1;
	if (shown >= 0)
		return shown;
	return SDL_ShowMessageBox(&data, &answer) ? answer : -1;
}

/* Settings use the same preference as Settings.bundle on every Apple host. */
int host_sdl_cloud_saves_enabled(void)
{
    return host_cloud_saves_enabled();
}

void host_sdl_cloud_saves_set_enabled(int enabled)
{
    host_cloud_saves_set_enabled(enabled);
}

/* the menus' SEND LOG row (host_log_send.m) */
void host_sdl_open_website(int page)
{
    host_open_website(page);
}

void host_sdl_send_log_start(void)
{
    host_log_send_start();
}

void host_sdl_send_log_status(char *buffer, unsigned int size)
{
    host_log_send_status(buffer, size);
}

void host_sdl_cloud_saves_status(char *buffer, unsigned int size)
{
    if (!size) return;
    strncpy(buffer, host_cloud_saves_status(), size - 1);
    buffer[size - 1] = 0;
}

int host_sdl_is_phone(void)
{
    return host_startup_get()->phone ? 1 : 0;
}

void host_sdl_app_build(char *buffer, unsigned int size)
{
    CFTypeRef build = CFBundleGetValueForInfoDictionaryKey(CFBundleGetMainBundle(), CFSTR("CFBundleVersion"));

    if (!size) return;
    buffer[0] = 0;
    if (build && CFGetTypeID(build) == CFStringGetTypeID())
        CFStringGetCString((CFStringRef)build, buffer, (CFIndex)size, kCFStringEncodingUTF8);
    buffer[size - 1] = 0;
}

void host_sdl_app_version(char *buffer, unsigned int size)
{
    CFTypeRef version = host_app_version_string(CFBundleGetMainBundle());

    if (!size) return;
    buffer[0] = 0;
    if (version && CFGetTypeID(version) == CFStringGetTypeID())
        CFStringGetCString((CFStringRef)version, buffer, (CFIndex)size, kCFStringEncodingUTF8);
    buffer[size - 1] = 0;
}
