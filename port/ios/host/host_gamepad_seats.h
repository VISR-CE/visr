/* Which controller is which player's. A controller sits in a seat (its place in the list the game gets) and keeps it.
   A controller is "used" once its player has pressed something on it since it connected.
   With one local player:
   - used controllers come first, in the order they were first used, so the one in the player's hands is player 1 and
     no other controller takes that from it, whatever its type or when it connected;
   - the unused ones follow in the order they connected, SDL's generic gamepads last: iOS lists some key devices as
     generic gamepads, and so are many real controllers, so only a press tells them apart;
   - when a controller goes away the seats close up, and whoever presses next is first of those behind it. A player
     whose controller dropped out is player 1 again with the first press after it returns.
   With two or more (hold), nobody moves: a seat whose controller goes away stays empty for the one that comes back (the
   same id, else the first of the same type, else the first new controller). An unused generic gamepad takes only a
   generic one's seat; it may take any empty one with its first press. Two controllers of one type that both dropped
   cannot be told apart: they take the kept seats in the order they return. */
#ifndef HALO_HOST_GAMEPAD_SEATS_H
#define HALO_HOST_GAMEPAD_SEATS_H
#include <stdbool.h>
#include <stdint.h>

enum { HOST_GAMEPAD_SEATS = 16 };

struct host_gamepad_seat {
    uint32_t id;     /* the controller's, or the last one's when it is not here; 0: never used */
    int type;        /* SDL_GamepadType */
    bool generic, here;
    bool used; /* in the update's list: used since the last update; in a seat: since it connected */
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

/* Who comes first with one local player: used, used for the first time now, recognized, generic. */
enum { HOST_GAMEPAD_RANKS = 4 };
static inline int host_gamepad_seats_rank(struct host_gamepad_seat pad, bool first_use)
{
    return pad.used ? (first_use ? 1 : 0) : pad.generic ? 3 : 2;
}

/* The connected controllers, in SDL's order (their `here` is not read). hold: two or more local players. at_rest: no
   controller has a button held or a stick over, read only when hold ends: the seats close up then, and a button held
   across the change would be pressed again as another player. */
static inline void host_gamepad_seats_update(struct host_gamepad_seats *seats, const struct host_gamepad_seat *pads,
    int count, bool hold, bool at_rest) {
    bool seated[HOST_GAMEPAD_SEATS] = { false };
    bool first_use[HOST_GAMEPAD_SEATS] = { false }; /* by seat */
    if (count > HOST_GAMEPAD_SEATS) count = HOST_GAMEPAD_SEATS;
    if (hold) seats->held = true;
    else if (at_rest) seats->held = false;
    /* who is still here, or here again under the same id */
    bool left = false;
    for (int at = 0; at < seats->count; at++) {
        bool used = seats->seat[at].used && (seats->held || !left);
        seats->seat[at].here = false;
        for (int i = 0; i < count; i++) {
            if (seated[i] || pads[i].id != seats->seat[at].id) continue;
            host_gamepad_seats_take(seats, at, pads[i]);
            first_use[at] = pads[i].used && !used;
            seats->seat[at].used = used || pads[i].used;
            seated[i] = true;
            break;
        }
        if (!seats->seat[at].here) left = true;
    }
    if (!seats->held) {
        struct host_gamepad_seats closed = { 0 };
        for (int rank = 0; rank < HOST_GAMEPAD_RANKS; rank++) {
            for (int at = 0; at < seats->count; at++)
                if (seats->seat[at].here && host_gamepad_seats_rank(seats->seat[at], first_use[at]) == rank)
                    host_gamepad_seats_take(&closed, closed.count, seats->seat[at]);
            for (int i = 0; i < count; i++)
                if (!seated[i] && host_gamepad_seats_rank(pads[i], pads[i].used) == rank)
                    host_gamepad_seats_take(&closed, closed.count, pads[i]);
        }
        *seats = closed;
        return;
    }
    /* same type first for every newcomer, so one player's controller is not given the seat of another's that is also
       away */
    for (int any = 0; any < 2; any++) {
        /* a generic gamepad that sat behind the kept seats and turns out to be a player's */
        for (int from = 1; any && from < seats->count; from++) {
            if (!first_use[from] || !seats->seat[from].generic) continue;
            for (int at = 0; at < from; at++) {
                if (seats->seat[at].here) continue;
                host_gamepad_seats_take(seats, at, seats->seat[from]);
                seats->seat[from] = (struct host_gamepad_seat){ 0 };
                break;
            }
        }
        for (int i = 0; i < count; i++) {
            if (seated[i] || (any && pads[i].generic && !pads[i].used)) continue;
            for (int at = 0; at < seats->count; at++) {
                if (seats->seat[at].here || (!any && seats->seat[at].type != pads[i].type)) continue;
                /* back in a player's seat is in use already: its next press must not move it to another empty seat */
                bool used = seats->seat[at].used;
                host_gamepad_seats_take(seats, at, pads[i]);
                seats->seat[at].used |= used;
                seated[i] = true;
                break;
            }
        }
    }
    while (seats->count && !seats->seat[seats->count - 1].id) seats->count--;
    for (int i = 0; i < count; i++)
        if (!seated[i]) host_gamepad_seats_take(seats, seats->count, pads[i]);
}

/* the controller in a seat, or 0 */
static inline uint32_t host_gamepad_seats_at(const struct host_gamepad_seats *seats, int at) {
    return at >= 0 && at < seats->count && seats->seat[at].here ? seats->seat[at].id : 0;
}
#endif
