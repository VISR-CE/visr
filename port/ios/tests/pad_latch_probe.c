/* A press shorter than a guest input frame reaches the game once, from a hardware controller (host_pad_latch.h), on
   real SDL gamepads. Run with `plain` it reads SDL directly, as the hosts did, and passes only if every tap is missed. */
#include "../host/host_pad_latch.h"
#include <SDL3/SDL.h>
#include <stdio.h>
#include <string.h>

static int plain, failures, missed;
#define CHECK(expression, ...) do { if (!(expression)) { failures++; if (!plain) { \
    printf("line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } } while (0)

static int button(SDL_Gamepad *pad, int which) {
    return plain ? SDL_GetGamepadButton(pad, (SDL_GamepadButton)which) : host_pad_button(pad, which);
}
static int axis(SDL_Gamepad *pad, int which) {
    return plain ? SDL_GetGamepadAxis(pad, (SDL_GamepadAxis)which) : host_pad_axis(pad, which);
}
static SDL_Gamepad *attach(SDL_JoystickID *id) {
    SDL_VirtualJoystickDesc desc;
    SDL_INIT_INTERFACE(&desc);
    desc.type = SDL_JOYSTICK_TYPE_GAMEPAD;
    desc.naxes = SDL_GAMEPAD_AXIS_COUNT;
    desc.nbuttons = SDL_GAMEPAD_BUTTON_COUNT;
    desc.button_mask = (1u << SDL_GAMEPAD_BUTTON_COUNT) - 1;
    desc.axis_mask = (1u << SDL_GAMEPAD_AXIS_COUNT) - 1;
    *id = SDL_AttachVirtualJoystick(&desc);
    SDL_PumpEvents();
    SDL_Gamepad *pad = SDL_OpenGamepad(*id);
    if (!pad) printf("no virtual gamepad: %s\n", SDL_GetError());
    /* (a virtual trigger rests at the middle until it is set) */
    for (int trigger = SDL_GAMEPAD_AXIS_LEFT_TRIGGER; pad && trigger <= SDL_GAMEPAD_AXIS_RIGHT_TRIGGER; trigger++)
        SDL_SetJoystickVirtualAxis(SDL_GetGamepadJoystick(pad), trigger, -32768);
    SDL_PumpEvents();
    return pad;
}
static void set(SDL_Gamepad *pad, int which, bool down) {
    SDL_SetJoystickVirtualButton(SDL_GetGamepadJoystick(pad), which, down);
    SDL_PumpEvents();
}
static void pull(SDL_Gamepad *pad, int which, int value) {
    SDL_SetJoystickVirtualAxis(SDL_GetGamepadJoystick(pad), which, (Sint16)value);
    SDL_PumpEvents();
}
/* One guest input frame, reading every button twice as the port scan and the menu both do. Returns the presses seen,
   and requires the two readers to agree. */
static int frame(SDL_Gamepad *pad, int which) {
    host_pad_latch_frame(0);
    int first = button(pad, which), second = button(pad, which);
    CHECK(first == second, "button %d: two readers in one frame disagree", which);
    return first;
}

int main(int argc, char **argv) {
    plain = argc > 1 && !strcmp(argv[1], "plain");
    if (!SDL_Init(SDL_INIT_GAMEPAD)) { printf("SDL: %s\n", SDL_GetError()); return 2; }
    host_pad_latch_frame(0);
    SDL_JoystickID id, other_id;
    SDL_Gamepad *pad = attach(&id), *other = attach(&other_id);
    if (!pad || !other) return 2;

    for (int which = 0; which < SDL_GAMEPAD_BUTTON_COUNT; which++) {
        /* a tap that starts and ends between two frames is one press, on that pad only */
        set(pad, which, true);
        set(pad, which, false);
        int tapped = frame(pad, which);
        missed += !tapped;
        CHECK(tapped == 1, "button %d: the tap was missed", which);
        CHECK(!button(other, which), "button %d: the tap reached the other controller", which);
        CHECK(!frame(pad, which), "button %d: the tap was held after its frame", which);
        /* a held button is down in every frame and up in the first one after it */
        set(pad, which, true);
        for (int i = 0; i < 3; i++) CHECK(frame(pad, which) == 1, "button %d: hold frame %d", which, i);
        set(pad, which, false);
        CHECK(!frame(pad, which), "button %d: still down after its release", which);
    }
    for (int which = SDL_GAMEPAD_AXIS_LEFT_TRIGGER; which <= SDL_GAMEPAD_AXIS_RIGHT_TRIGGER; which++) {
        host_pad_latch_frame(0);
        CHECK(axis(pad, which) == 0, "trigger %d rests at %d", which, axis(pad, which));
        pull(pad, which, 0);
        pull(pad, which, 32767);
        pull(pad, which, -32768);
        host_pad_latch_frame(0);
        CHECK(axis(pad, which) > 32000, "trigger %d: the pull was missed (%d)", which, axis(pad, which));
        CHECK(!axis(other, which), "trigger %d: the pull reached the other controller", which);
        host_pad_latch_frame(0);
        CHECK(!axis(pad, which), "trigger %d: held after its frame", which);
    }
    /* a stick is only ever where it is */
    pull(pad, SDL_GAMEPAD_AXIS_LEFTX, 32767);
    pull(pad, SDL_GAMEPAD_AXIS_LEFTX, 0);
    host_pad_latch_frame(0);
    CHECK(!axis(pad, SDL_GAMEPAD_AXIS_LEFTX), "a stick was latched");

    /* presses under a system sheet, before a reset, and ones nothing read for a quarter second never act */
    set(pad, SDL_GAMEPAD_BUTTON_SOUTH, true), set(pad, SDL_GAMEPAD_BUTTON_SOUTH, false);
    host_pad_latch_frame(1);
    CHECK(!frame(pad, SDL_GAMEPAD_BUTTON_SOUTH), "a press under a sheet acted after it");
    set(pad, SDL_GAMEPAD_BUTTON_SOUTH, true), set(pad, SDL_GAMEPAD_BUTTON_SOUTH, false);
    host_pad_latch_reset();
    CHECK(!frame(pad, SDL_GAMEPAD_BUTTON_SOUTH), "a press survived a reset");
    set(pad, SDL_GAMEPAD_BUTTON_SOUTH, true), set(pad, SDL_GAMEPAD_BUTTON_SOUTH, false);
    SDL_DelayNS(HOST_PAD_LATCH_MAX_NS + 20000000);
    CHECK(!frame(pad, SDL_GAMEPAD_BUTTON_SOUTH), "a stale press acted");

    /* a controller that goes with a button and a trigger held lets both go, however often it comes back */
    for (int i = 0; i < 40; i++) {
        set(pad, SDL_GAMEPAD_BUTTON_SOUTH, true);
        pull(pad, SDL_GAMEPAD_AXIS_RIGHT_TRIGGER, 32767);
        CHECK(frame(pad, SDL_GAMEPAD_BUTTON_SOUTH) == 1, "reconnect %d: the press is missing", i);
        set(pad, SDL_GAMEPAD_BUTTON_EAST, true);
        SDL_DetachVirtualJoystick(id);
        SDL_PumpEvents();
        CHECK(!frame(pad, SDL_GAMEPAD_BUTTON_SOUTH) && !button(pad, SDL_GAMEPAD_BUTTON_EAST) &&
              !axis(pad, SDL_GAMEPAD_AXIS_RIGHT_TRIGGER), "reconnect %d: held after the controller went", i);
        SDL_CloseGamepad(pad);
        if (!(pad = attach(&id))) return 2;
        CHECK(!frame(pad, SDL_GAMEPAD_BUTTON_SOUTH), "reconnect %d: came back pressed", i);
        set(pad, SDL_GAMEPAD_BUTTON_NORTH, true), set(pad, SDL_GAMEPAD_BUTTON_NORTH, false);
        CHECK(frame(pad, SDL_GAMEPAD_BUTTON_NORTH) == 1, "reconnect %d: the tap was missed", i);
    }
    CHECK(!host_pad_button(NULL, 0) && !host_pad_button(pad, -1) && !host_pad_button(pad, 99) &&
          !host_pad_axis(NULL, 0), "no controller");
    printf("%s: %d failures, %d taps missed\n", plain ? "plain" : "latched", failures, missed);
    SDL_Quit();
    return plain ? missed != SDL_GAMEPAD_BUTTON_COUNT : failures != 0;
}
