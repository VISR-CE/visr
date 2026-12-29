/* Which controller is which player's. A port used to be a controller's place in SDL's list of connected ones, so one
   that dropped out moved every later controller down a player, and one that came back took the last place, not its
   own. Here a controller sits in a seat (its place in the list the game gets) and keeps it:
   - with two or more local players (hold), a seat whose controller goes away stays empty for the one that comes back:
     the same id, else the first of the same type, else the first new controller;
   - otherwise the seats close up, in their order, and new controllers follow.
   SDL's generic gamepads (a few input devices with buttons are listed as such) sit after the recognized ones, and never
   in a seat kept for a player's controller. Two controllers of one type that both dropped cannot be told apart: they
   take the kept seats in the order they return. */
#ifndef HALO_HOST_GAMEPAD_SEATS_H
#define HALO_HOST_GAMEPAD_SEATS_H
#include <stdbool.h>
#include <stdint.h>

enum { HOST_GAMEPAD_SEATS = 16 };

struct host_gamepad_seat {
    uint32_t id;     /* the controller's, or the last one's when it is not here; 0: never used */
    int type;        /* SDL_GamepadType */
    bool generic, here;
};

struct host_gamepad_seats {
    struct host_gamepad_seat seat[HOST_GAMEPAD_SEATS];
    int count;       /* one past the last seat in use or kept */
    bool held;
};

static inline void host_gamepad_seats_take(struct host_gamepad_seats *seats, int at, struct host_gamepad_seat pad) {
    if (at >= HOST_GAMEPAD_SEATS) return;
    pad.here = true;
    seats->seat[at] = pad;
    if (at >= seats->count) seats->count = at + 1;
}

/* The connected controllers, in SDL's order (their `here` is not read). hold: two or more local players. at_rest: no
   controller has a button held or a stick over, read only when hold ends: the seats close up then, and a button held
   across the change would be pressed again as another player. */
static inline void host_gamepad_seats_update(struct host_gamepad_seats *seats, const struct host_gamepad_seat *pads,
    int count, bool hold, bool at_rest) {
    bool seated[HOST_GAMEPAD_SEATS] = { false };

    if (count > HOST_GAMEPAD_SEATS) count = HOST_GAMEPAD_SEATS;
    if (hold) seats->held = true;
    else if (at_rest) seats->held = false;

    /* who is still here, or here again under the same id */
    for (int at = 0; at < seats->count; at++) {
        seats->seat[at].here = false;
        for (int i = 0; i < count; i++) {
            if (seated[i] || pads[i].id != seats->seat[at].id) continue;
            host_gamepad_seats_take(seats, at, pads[i]);
            seated[i] = true;
            break;
        }
    }
    if (!seats->held) {
        struct host_gamepad_seats closed = { 0 };

        for (int generic = 0; generic < 2; generic++) {
            for (int at = 0; at < seats->count; at++)
                if (seats->seat[at].here && seats->seat[at].generic == (generic != 0))
                    host_gamepad_seats_take(&closed, closed.count, seats->seat[at]);
            for (int i = 0; i < count; i++)
                if (!seated[i] && pads[i].generic == (generic != 0))
                    host_gamepad_seats_take(&closed, closed.count, pads[i]);
        }
        *seats = closed;
        return;
    }
    /* same type first for every newcomer, so that one of another type cannot take the seat before it. A generic device
       takes only a generic one's seat: it may be no controller at all */
    for (int any = 0; any < 2; any++) {
        for (int i = 0; i < count; i++) {
            if (seated[i] || (any && pads[i].generic)) continue;
            for (int at = 0; at < seats->count; at++) {
                if (seats->seat[at].here || (!any && seats->seat[at].type != pads[i].type)) continue;
                host_gamepad_seats_take(seats, at, pads[i]);
                seated[i] = true;
                break;
            }
        }
    }
    for (int i = 0; i < count; i++)
        if (!seated[i]) host_gamepad_seats_take(seats, seats->count, pads[i]);
}

/* the controller in a seat, or 0 */
static inline uint32_t host_gamepad_seats_at(const struct host_gamepad_seats *seats, int at) {
    return at >= 0 && at < seats->count && seats->seat[at].here ? seats->seat[at].id : 0;
}
#endif
