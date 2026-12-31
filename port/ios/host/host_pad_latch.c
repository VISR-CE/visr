#include "host_pad_latch.h"
#include "host_touch_latch.h"
#include <SDL3/SDL_events.h>
#include <SDL3/SDL_gamepad.h>
#include <SDL3/SDL_timer.h>
#include <stdint.h>

#define PADS 16
#define TRIGGERS 2
#define TRIGGER_DOWN 8000

struct press {
    struct host_touch_latch latch;
    _Atomic uint64_t at_ns;
};
/* Written by the event watch, whose calls SDL serializes; read by whichever thread reads the pad. */
struct pad {
    _Atomic SDL_JoystickID id; /* 0: free */
    struct press buttons[SDL_GAMEPAD_BUTTON_COUNT];
    struct press triggers[TRIGGERS];
    atomic_int trigger_peak[TRIGGERS];
    int trigger_down[TRIGGERS];
    atomic_int used; /* anything pressed or pushed over since host_pad_used last asked */
};
static struct pad pads[PADS];

static void press(struct press *press) {
    atomic_store(&press->at_ns, SDL_GetTicksNS());
    host_touch_latch_press(&press->latch);
}
static int press_read(struct press *press) {
    /* (the usual case, without a clock read) */
    if (!atomic_load(&press->latch.state)) return 0;
    if (SDL_GetTicksNS() - atomic_load(&press->at_ns) > HOST_PAD_LATCH_MAX_NS) {
        atomic_store(&press->latch.state, 0);
        return 0;
    }
    return host_touch_latch_read(&press->latch);
}
static void pad_clear(struct pad *pad) {
    for (int i = 0; i < SDL_GAMEPAD_BUTTON_COUNT; i++) atomic_store(&pad->buttons[i].latch.state, 0);
    for (int i = 0; i < TRIGGERS; i++) atomic_store(&pad->triggers[i].latch.state, 0);
}
static struct pad *pad_find(SDL_JoystickID id) {
    for (int i = 0; id && i < PADS; i++)
        if (atomic_load(&pads[i].id) == id) return &pads[i];
    return NULL;
}
static struct pad *pad_claim(SDL_JoystickID id) {
    struct pad *pad = pad_find(id);
    for (int i = 0; id && !pad && i < PADS; i++)
        if (!atomic_load(&pads[i].id)) {
            pad = &pads[i];
            pad_clear(pad);
            for (int t = 0; t < TRIGGERS; t++) pad->trigger_down[t] = 0;
            atomic_store(&pad->used, 0);
            atomic_store(&pad->id, id);
        }
    return pad;
}

/* Runs on the thread that pumps SDL, with SDL's event and joystick locks held: atomics only. */
static bool SDLCALL pad_event(void *context, SDL_Event *event) {
    (void)context;
    if (event->type == SDL_EVENT_GAMEPAD_BUTTON_DOWN) {
        struct pad *pad = event->gbutton.button < SDL_GAMEPAD_BUTTON_COUNT ? pad_claim(event->gbutton.which) : NULL;
        if (pad) {
            press(&pad->buttons[event->gbutton.button]);
            atomic_store(&pad->used, 1);
        }
    } else if (event->type == SDL_EVENT_GAMEPAD_AXIS_MOTION) {
        if (event->gaxis.value > TRIGGER_DOWN || event->gaxis.value < -TRIGGER_DOWN) {
            struct pad *moved = pad_claim(event->gaxis.which);
            if (moved) atomic_store(&moved->used, 1);
        }
        int trigger = (int)event->gaxis.axis - SDL_GAMEPAD_AXIS_LEFT_TRIGGER, value = event->gaxis.value;
        struct pad *pad = trigger >= 0 && trigger < TRIGGERS ? pad_claim(event->gaxis.which) : NULL;
        if (pad && value <= TRIGGER_DOWN) pad->trigger_down[trigger] = 0;
        else if (pad && !pad->trigger_down[trigger]) {
            pad->trigger_down[trigger] = 1;
            atomic_store(&pad->trigger_peak[trigger], value);
            press(&pad->triggers[trigger]);
        } else if (pad && value > atomic_load(&pad->trigger_peak[trigger]))
            atomic_store(&pad->trigger_peak[trigger], value);
    } else if (event->type == SDL_EVENT_GAMEPAD_REMOVED) {
        struct pad *pad = pad_find(event->gdevice.which);
        if (pad) {
            pad_clear(pad);
            atomic_store(&pad->id, 0);
        }
    }
    return true;
}

int host_pad_button(SDL_Gamepad *gamepad, int button) {
    if (!gamepad || button < 0 || button >= SDL_GAMEPAD_BUTTON_COUNT) return 0;
    struct pad *pad = pad_find(SDL_GetGamepadID(gamepad));
    /* (both read: the press must be marked as seen while the button is still down) */
    int latched = pad && press_read(&pad->buttons[button]);
    return SDL_GetGamepadButton(gamepad, (SDL_GamepadButton)button) || latched;
}
int host_pad_axis(SDL_Gamepad *gamepad, int axis) {
    int value = gamepad ? SDL_GetGamepadAxis(gamepad, (SDL_GamepadAxis)axis) : 0;
    int trigger = axis - SDL_GAMEPAD_AXIS_LEFT_TRIGGER;
    if (!gamepad || trigger < 0 || trigger >= TRIGGERS) return value;
    struct pad *pad = pad_find(SDL_GetGamepadID(gamepad));
    if (pad && press_read(&pad->triggers[trigger])) {
        int peak = atomic_load(&pad->trigger_peak[trigger]);
        if (peak > value) value = peak;
    }
    return value;
}
void host_pad_latch_reset(void) {
    for (int i = 0; i < PADS; i++) pad_clear(&pads[i]);
}
void host_pad_latch_frame(int blocked) {
    static atomic_int watched;
    if (!atomic_exchange(&watched, 1)) SDL_AddEventWatch(pad_event, NULL);
    if (blocked) {
        host_pad_latch_reset();
        return;
    }
    for (int i = 0; i < PADS; i++) {
        if (!atomic_load(&pads[i].id)) continue;
        for (int b = 0; b < SDL_GAMEPAD_BUTTON_COUNT; b++) host_touch_latch_frame(&pads[i].buttons[b].latch);
        for (int t = 0; t < TRIGGERS; t++) host_touch_latch_frame(&pads[i].triggers[t].latch);
    }
}

int host_pad_used(uint32_t id)
{
    struct pad *pad = pad_find(id);
    return pad ? atomic_exchange(&pad->used, 0) : 0;
}
