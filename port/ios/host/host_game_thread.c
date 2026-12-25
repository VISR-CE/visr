#include "host_game_thread.h"
#include "ios_host.h"
#include "host_config.h"
#include "host_main_thread.h"
#include "host_controller_age.h"
#include <SDL3/SDL_events.h>
#include <assert.h>
#include <stdatomic.h>
#include <string.h>
#if defined(__APPLE__)
#include <TargetConditionals.h>
#endif

/* The Apple Vision Pro has a setting of its own, off until headset runs show the thread adds no latency (the
   visionOS game thread design). It cannot share debug.game_thread: every device's config.toml holds that one at its
   default, true, so a headset would start the thread without anyone asking. A probe sets HOST_GAME_THREAD_HEADSET
   to walk the headset's branch on the build host. */
#ifndef HOST_GAME_THREAD_HEADSET
#define HOST_GAME_THREAD_HEADSET TARGET_OS_VISION
#endif
#if HOST_GAME_THREAD_HEADSET
#define HOST_GAME_THREAD_SETTING "debug.visionos_game_thread"
#define HOST_GAME_THREAD_DEFAULT 0
#else
#define HOST_GAME_THREAD_SETTING "debug.game_thread"
#define HOST_GAME_THREAD_DEFAULT 1
#endif

int host_game_thread_enabled(void) {
#if TARGET_OS_MACCATALYST
    /* host_main does not start the game thread on the Catalyst test host. */
    return 0;
#else
    /* (-1 until read; controller reads ask it on any thread, host_sdl_update_joysticks) */
    static atomic_int cached = -1;
    int enabled = atomic_load(&cached);
    if (enabled < 0) {
        enabled = host_config_boolean(HOST_GAME_THREAD_SETTING, HOST_GAME_THREAD_DEFAULT);
        atomic_store(&cached, enabled);
    }
    return enabled;
#endif
}

void host_event_pump(void) {
    assert(host_on_main_thread());
    SDL_PumpEvents();
    host_controller_refreshed();
    host_sdl_refresh_window_cache();
#if TARGET_OS_TV
    /* tvOS's text dialog gate, decided here on main so the game thread's pad reads only load it (host_tv.m) */
    host_tv_text_prompt_tick();
#endif
}
