/* Every order in which players' controllers can drop out and come back (host_gamepad_seats.h). The class: a player's
   controller goes by a place in a list that changes under it. */
#include "host_gamepad_seats.h"
#include <stdio.h>
#include <stdlib.h>

#define CHECK(condition) do { if (!(condition)) { \
    printf("FAIL line %d: %s\n", __LINE__, #condition); exit(1); } } while (0)

enum { PLAYERS = 4 };
static uint32_t next_id;
static long checked;

struct world {
    struct host_gamepad_seats seats;
    struct host_gamepad_seat player[PLAYERS]; /* here: connected */
    uint32_t order[PLAYERS];                  /* SDL's list: the ids by connection */
    int players;
};

static void update(struct world *world, bool hold, bool at_rest) {
    struct host_gamepad_seat list[PLAYERS];
    int count = 0;
    /* ids only grow, so SDL's order is theirs */
    for (int i = 0; i < world->players; i++) {
        if (!world->player[i].here) continue;
        int at = count++;
        for (; at > 0 && list[at - 1].id > world->player[i].id; at--) list[at] = list[at - 1];
        list[at] = world->player[i];
    }
    host_gamepad_seats_update(&world->seats, list, count, hold, at_rest);
}

/* each step drops or returns one player's controller; every connected controller must sit at its player's port */
static void walk(struct world world, int steps) {
    for (int i = 0; i < world.players; i++)
        CHECK(host_gamepad_seats_at(&world.seats, i) == (world.player[i].here ? world.player[i].id : 0));
    checked++;
    if (!steps) return;
    for (int i = 0; i < world.players; i++) {
        struct world after = world;
        after.player[i].here = !after.player[i].here;
        if (after.player[i].here) after.player[i].id = ++next_id;
        update(&after, true, true);
        update(&after, true, true); /* a second look changes nothing */
        walk(after, steps - 1);
    }
}

int main(void) {
    /* controllers of different types: every order. (Of one type: one away at a time, below) */
    for (int players = 2; players <= PLAYERS; players++) {
        struct world world = { .players = players };
        for (int i = 0; i < players; i++)
            world.player[i] = (struct host_gamepad_seat){ .id = ++next_id, .type = 2 + i, .here = true };
        update(&world, false, true);
        walk(world, 6);
    }
    for (int away = 0; away < PLAYERS; away++) {
        struct world world = { .players = PLAYERS };
        for (int i = 0; i < PLAYERS; i++)
            world.player[i] = (struct host_gamepad_seat){ .id = ++next_id, .type = 3, .here = true };
        update(&world, true, true);
        for (int round = 0; round < 2; round++) {
            world.player[away].here = false;
            update(&world, true, true);
            CHECK(!host_gamepad_seats_at(&world.seats, away) && world.seats.count == PLAYERS);
            world.player[away].id = ++next_id;
            world.player[away].here = true;
            update(&world, true, true);
            walk(world, 0);
        }
    }

    /* another type takes the kept seat (a player picks up a spare); a generic device
       takes only a generic one's */
    struct host_gamepad_seats seats = { 0 };
    struct host_gamepad_seat a = { .id = 101, .type = 3 }, b = { .id = 102, .type = 4 },
        spare = { .id = 103, .type = 5 }, generic = { .id = 100, .type = 1, .generic = true };
    host_gamepad_seats_update(&seats, (struct host_gamepad_seat[]){ generic, a, b }, 3, false, true);
    CHECK(host_gamepad_seats_at(&seats, 0) == 101 && host_gamepad_seats_at(&seats, 1) == 102);
    CHECK(host_gamepad_seats_at(&seats, 2) == 100);
    seats = (struct host_gamepad_seats){ 0 };
    host_gamepad_seats_update(&seats, (struct host_gamepad_seat[]){ a, b }, 2, true, true);
    host_gamepad_seats_update(&seats, (struct host_gamepad_seat[]){ generic, b }, 2, true, true);
    CHECK(!host_gamepad_seats_at(&seats, 0) && host_gamepad_seats_at(&seats, 1) == 102);
    CHECK(host_gamepad_seats_at(&seats, 2) == 100);
    host_gamepad_seats_update(&seats, (struct host_gamepad_seat[]){ generic, b, spare }, 3, true, true);
    CHECK(host_gamepad_seats_at(&seats, 0) == 103 && host_gamepad_seats_at(&seats, 1) == 102);

    seats = (struct host_gamepad_seats){ 0 };
    host_gamepad_seats_update(&seats, (struct host_gamepad_seat[]){ generic, b }, 2, true, true);
    host_gamepad_seats_update(&seats, (struct host_gamepad_seat[]){ b }, 1, true, true);
    generic.id = 110;
    host_gamepad_seats_update(&seats, (struct host_gamepad_seat[]){ b, generic }, 2, true, true);
    CHECK(host_gamepad_seats_at(&seats, 0) == 110 && host_gamepad_seats_at(&seats, 1) == 102 && seats.count == 2);

    /* one player: the seats close up at once; after a shared game, once nothing is held */
    host_gamepad_seats_update(&seats, (struct host_gamepad_seat[]){ b }, 1, false, false);
    CHECK(!host_gamepad_seats_at(&seats, 0) && host_gamepad_seats_at(&seats, 1) == 102);
    host_gamepad_seats_update(&seats, (struct host_gamepad_seat[]){ b }, 1, false, true);
    CHECK(host_gamepad_seats_at(&seats, 0) == 102 && seats.count == 1);
    host_gamepad_seats_update(&seats, (struct host_gamepad_seat[]){ a, b }, 2, false, false);
    CHECK(host_gamepad_seats_at(&seats, 0) == 102 && host_gamepad_seats_at(&seats, 1) == 101);

    /* more devices than seats: no write past the end */
    struct host_gamepad_seat many[HOST_GAMEPAD_SEATS + 4];
    for (int i = 0; i < HOST_GAMEPAD_SEATS + 4; i++) many[i] = (struct host_gamepad_seat){ .id = 200 + i, .type = 3 };
    host_gamepad_seats_update(&seats, many, HOST_GAMEPAD_SEATS + 4, true, true);
    host_gamepad_seats_update(&seats, many + 4, HOST_GAMEPAD_SEATS, true, true);
    CHECK(seats.count == HOST_GAMEPAD_SEATS && !host_gamepad_seats_at(&seats, HOST_GAMEPAD_SEATS));
    printf("PASS: %ld orders of controllers dropping out and coming back keep every player's port\n", checked);
    return 0;
}
