/* Player one's merged pad (host_touch.m, host_tv.m): a virtual pad (the touch controls, the Siri
   Remote, visionOS's keyboard) owns the first port and merges in the first hardware controller;
   further controllers take the next ports. Enumerations and pad reads run on any thread: main's
   event pump, the game thread and the guest's own threads all make them. So the primary
   controller is an atomic, written whole by each enumeration and loaded once per use; a read
   never sees an enumeration half done. The virtual pad's id is set once on main before any other
   thread starts. */
#ifndef HALO_HOST_GAMEPAD_MERGE_H
#define HALO_HOST_GAMEPAD_MERGE_H
#include "host_gamepad_seats.h"
#include "host_pad_latch.h"
#include <SDL3/SDL.h>
#include <stdatomic.h>
#include <stdint.h>
#include "host_axis_merge.h"

struct host_gamepad_merge {
    SDL_JoystickID virtual_id;       /* 0: none (the Mac), every controller has a port of its own */
    _Atomic SDL_JoystickID primary;
    struct host_gamepad_seats seats; /* under SDL's joystick lock */
};

/* The guest's word that two or more players share this device: their controllers keep their ports (host_gamepad_seats.h).
   d3d8_device.c's halo_ui_pointer_update publishes it. */
#define HOST_LOCAL_PLAYERS_HINT "VISR_LOCAL_PLAYERS"

/* No button of the connected controllers held and no stick or trigger over. SDL's own state, never the latched one
   (host_pad_latch.h), whose reads use the presses up. */
static inline bool host_gamepad_merge_at_rest(const struct host_gamepad_seat *pads, int count) {
    for (int i = 0; i < count; i++) {
        SDL_Gamepad *pad = SDL_GetGamepadFromID(pads[i].id);
        if (!pad) continue;
        for (int button = 0; button < SDL_GAMEPAD_BUTTON_COUNT; button++)
            if (SDL_GetGamepadButton(pad, (SDL_GamepadButton)button)) return false;
        for (int axis = 0; axis < SDL_GAMEPAD_AXIS_COUNT; axis++) {
            int value = SDL_GetGamepadAxis(pad, (SDL_GamepadAxis)axis);
            if (value > HOST_PAD_AXIS_OVER || value < -HOST_PAD_AXIS_OVER) return false;
        }
    }
    return true;
}

/* The ports, virtual pad first, into out; the count. A 0 is the port of a controller that went away while its player
   plays on (host_gamepad_seats.h). skip (or NULL) leaves a controller out of the ports altogether, and gives it its
   place back after. *primary_out and *previous (each may be NULL) get the primary this enumeration found and the one
   before it. SDL's joystick lock covers the list and the seats together, so of two threads' enumerations the later
   list always wins. */
static inline int host_gamepad_merge_enumerate(struct host_gamepad_merge *merge, uint32_t *out, int capacity,
    int (*skip)(uint32_t id), SDL_JoystickID *primary_out, SDL_JoystickID *previous) {
    bool hold = SDL_GetHintBoolean(HOST_LOCAL_PLAYERS_HINT, false);
    struct host_gamepad_seat pads[HOST_GAMEPAD_SEATS];
    int count = 0, connected = 0, used = 0;
    SDL_JoystickID primary = 0;
    bool primary_seen = !merge->virtual_id;

    if (capacity > 0 && merge->virtual_id) out[used++] = merge->virtual_id;
    SDL_LockJoysticks();
    SDL_JoystickID *ids = SDL_GetGamepads(&count);
    for (int i = 0; ids && i < count && connected < HOST_GAMEPAD_SEATS; i++) {
        if (ids[i] == merge->virtual_id) continue;
        SDL_GamepadType type = SDL_GetGamepadTypeForID(ids[i]);
        pads[connected++] = (struct host_gamepad_seat){ .id = ids[i], .type = (int)type,
            .generic = type == SDL_GAMEPAD_TYPE_UNKNOWN || type == SDL_GAMEPAD_TYPE_STANDARD,
            .used = host_pad_used(ids[i]) };
    }
    SDL_free(ids);
    host_gamepad_seats_update(&merge->seats, pads, connected, hold,
        !merge->seats.held || hold || host_gamepad_merge_at_rest(pads, connected));
    for (int at = 0; at < merge->seats.count; at++) {
        SDL_JoystickID id = host_gamepad_seats_at(&merge->seats, at);
        if (id && skip && skip((uint32_t)id)) continue;
        if (!primary_seen) {
            primary_seen = true;
            primary = id;
            if (id && !SDL_GetGamepadFromID(id)) SDL_OpenGamepad(id);
        } else if (used < capacity) out[used++] = id;
    }
    SDL_JoystickID before = atomic_exchange(&merge->primary, primary);
    SDL_UnlockJoysticks();
    if (primary_out) *primary_out = primary;
    if (previous) *previous = before;
    return used;
}

static inline int host_gamepad_merge_is_virtual(struct host_gamepad_merge *merge, SDL_Gamepad *pad) {
    return merge->virtual_id && SDL_GetGamepadID(pad) == merge->virtual_id;
}

/* The primary controller as of the last enumeration, or NULL */
static inline SDL_Gamepad *host_gamepad_merge_primary(struct host_gamepad_merge *merge) {
    SDL_JoystickID primary = atomic_load(&merge->primary);
    return primary ? SDL_GetGamepadFromID(primary) : NULL;
}

/* The hardware controller a pad stands for, so a controller keeps one id when it moves between the shared first
 * port and a port of its own. 0 for the virtual pad alone. */
static inline SDL_JoystickID host_gamepad_merge_hardware_id(struct host_gamepad_merge *merge, SDL_Gamepad *pad) {
    return host_gamepad_merge_is_virtual(merge, pad) ? atomic_load(&merge->primary) : SDL_GetGamepadID(pad);
}
#endif
