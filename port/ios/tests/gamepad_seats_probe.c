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

/* The list the host passes: `connected` in SDL's order, `pressed` (0: none) the one used since the last update. */
static struct host_gamepad_seats ports;
static bool order(const struct host_gamepad_seat *connected, int count, uint32_t pressed, bool hold,
    const uint32_t expected[3]) {
    struct host_gamepad_seat pads[HOST_GAMEPAD_SEATS];
    for (int i = 0; i < count; i++) {
        pads[i] = connected[i];
        pads[i].used = pads[i].id == pressed;
    }
    host_gamepad_seats_update(&ports, pads, count, hold, true);
    return host_gamepad_seats_at(&ports, 0) == expected[0] && host_gamepad_seats_at(&ports, 1) == expected[1]
        && host_gamepad_seats_at(&ports, 2) == expected[2];
}
#define PADS(...) (struct host_gamepad_seat[]){ __VA_ARGS__ }, \
    (int)(sizeof((struct host_gamepad_seat[]){ __VA_ARGS__ }) / sizeof(struct host_gamepad_seat))
#define ORDER(...) (const uint32_t[3]){ __VA_ARGS__ }

/* One local player: the controller being used is player one's, whatever its type and whenever it connected. */
static void who_is_player_one(void) {
    /* two recognized controllers, and one that SDL has no type for */
    struct host_gamepad_seat a = { .id = 1, .type = 3 }, b = { .id = 2, .type = 4 },
        plain = { .id = 3, .type = 1, .generic = true };

    for (int plain_first = 0; plain_first < 2; plain_first++) {
        ports = (struct host_gamepad_seats){ 0 };
        struct host_gamepad_seat one = plain_first ? plain : a, two = plain_first ? a : plain;
        /* nobody has pressed anything: the generic one may be a key device */
        CHECK(order(PADS(one, two), 0, false, ORDER(1, 3)));
        CHECK(order(PADS(one, two), 3, false, ORDER(3, 1)));
        /* still player one's once it is at rest, when another connects, and when another is used */
        CHECK(order(PADS(one, two), 0, false, ORDER(3, 1)));
        CHECK(order(PADS(one, two, b), 0, false, ORDER(3, 1, 2)));
        CHECK(order(PADS(one, two, b), 2, false, ORDER(3, 2, 1)));
        CHECK(order(PADS(one, two, b), 1, false, ORDER(3, 2, 1)));
        CHECK(order(PADS(one, two, b), 0, false, ORDER(3, 2, 1)));
    }

    /* a recognized player one keeps the port the same way */
    ports = (struct host_gamepad_seats){ 0 };
    CHECK(order(PADS(plain, b, a), 1, false, ORDER(1, 2, 3)));
    CHECK(order(PADS(plain, b, a), 3, false, ORDER(1, 3, 2)));

    /* the first press comes with the connection */
    ports = (struct host_gamepad_seats){ 0 };
    CHECK(order(PADS(a), 0, false, ORDER(1)));
    CHECK(order(PADS(a, plain), 3, false, ORDER(3, 1)));

    /* player one's drops out, with another controller used before: that one is player one's from then on, also when
       its player presses nothing new before the first one is back and used */
    CHECK(order(PADS(a, plain), 1, false, ORDER(3, 1)));
    CHECK(order(PADS(a), 0, false, ORDER(1)));
    plain.id = 30;
    CHECK(order(PADS(a, plain), 0, false, ORDER(1, 30)));
    CHECK(order(PADS(a, plain), 30, false, ORDER(1, 30)));

    /* the same with the types the other way around: the recognized one that wakes up stays behind */
    ports = (struct host_gamepad_seats){ 0 };
    CHECK(order(PADS(a, plain), 1, false, ORDER(1, 30)));
    CHECK(order(PADS(a, plain), 30, false, ORDER(1, 30)));
    CHECK(order(PADS(plain), 0, false, ORDER(30)));
    a.id = 10;
    CHECK(order(PADS(a, plain), 0, false, ORDER(30, 10)));
    CHECK(order(PADS(a, plain), 10, false, ORDER(30, 10)));

    /* player one's drops out for good and nobody used the others: the next one used takes over */
    ports = (struct host_gamepad_seats){ 0 };
    CHECK(order(PADS(plain, a, b), 30, false, ORDER(30, 10, 2)));
    CHECK(order(PADS(a, b), 0, false, ORDER(10, 2)));
    CHECK(order(PADS(a, b), 2, false, ORDER(2, 10)));
}

/* Three used controllers, and one of them leaves and returns: the two that stay keep their order, and the one that
   returns is behind them, used or not. */
static void one_of_three_leaves(void) {
    const struct host_gamepad_seat three[3] = { { .id = 1, .type = 3 }, { .id = 2, .type = 1, .generic = true },
        { .id = 3, .type = 4 } };

    for (int gone = 0; gone < 3; gone++) {
        struct host_gamepad_seat first = three[gone == 0], second = three[gone == 2 ? 1 : 2], back = three[gone];
        ports = (struct host_gamepad_seats){ 0 };
        for (uint32_t id = 1; id <= 3; id++) order(three, 3, id, false, ORDER(0));
        CHECK(order(three, 3, 0, false, ORDER(1, 2, 3)));
        CHECK(order(PADS(first, second), 0, false, ORDER(first.id, second.id)));
        back.id = 40;
        CHECK(order(PADS(back, first, second), 0, false, ORDER(first.id, second.id, 40)));
        CHECK(order(PADS(back, first, second), 40, false, ORDER(first.id, second.id, 40)));
        CHECK(order(PADS(back, first, second), second.id, false, ORDER(first.id, second.id, 40)));
    }
}

/* Two or more: nobody moves, and a generic gamepad takes a player's kept seat only once it is used. */
static void first_press_in_split_screen(void) {
    struct host_gamepad_seat a = { .id = 1, .type = 3 }, b = { .id = 2, .type = 4 },
        plain = { .id = 3, .type = 1, .generic = true };

    ports = (struct host_gamepad_seats){ 0 };
    CHECK(order(PADS(a, b), 2, true, ORDER(1, 2)));
    CHECK(order(PADS(a, b), 1, true, ORDER(1, 2)));
    CHECK(order(PADS(b, plain), 0, true, ORDER(0, 2, 3)));
    CHECK(order(PADS(b, plain), 2, true, ORDER(0, 2, 3)));
    CHECK(order(PADS(b, plain), 3, true, ORDER(3, 2)) && ports.count == 2);
    /* used as it connects */
    CHECK(order(PADS(b), 0, true, ORDER(0, 2)));
    plain.id = 31;
    CHECK(order(PADS(b, plain), 31, true, ORDER(31, 2)) && ports.count == 2);
    /* player two's own controller, used again, stays while player one's is away */
    CHECK(order(PADS(b), 2, true, ORDER(0, 2)));
    /* player two's generic one drops out and comes back; with player one's away too, its press moves nobody */
    ports = (struct host_gamepad_seats){ 0 };
    CHECK(order(PADS(a, plain), 31, true, ORDER(1, 31)));
    CHECK(order(PADS(a), 0, true, ORDER(1)) && ports.count == 2);
    plain.id = 32;
    CHECK(order(PADS(a, plain), 0, true, ORDER(1, 32)));
    CHECK(order(PADS(plain), 0, true, ORDER(0, 32)));
    CHECK(order(PADS(plain), 32, true, ORDER(0, 32)));
    plain.id = 31;
    /* its seat between two others is left empty, not closed up */
    ports = (struct host_gamepad_seats){ 0 };
    CHECK(order(PADS(a, plain, b), 0, true, ORDER(1, 31, 2)));
    CHECK(order(PADS(plain, b), 31, true, ORDER(31, 0, 2)));
    a.id = 10;
    CHECK(order(PADS(plain, b, a), 0, true, ORDER(31, 10, 2)));
    /* the shared game over: the ports keep their order */
    CHECK(order(PADS(a, b, plain), 0, false, ORDER(31, 10, 2)));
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

    who_is_player_one();
    one_of_three_leaves();
    first_press_in_split_screen();

    /* more devices than seats: no write past the end */
    struct host_gamepad_seat many[HOST_GAMEPAD_SEATS + 4];
    for (int i = 0; i < HOST_GAMEPAD_SEATS + 4; i++) many[i] = (struct host_gamepad_seat){ .id = 200 + i, .type = 3 };
    host_gamepad_seats_update(&seats, many, HOST_GAMEPAD_SEATS + 4, true, true);
    host_gamepad_seats_update(&seats, many + 4, HOST_GAMEPAD_SEATS, true, true);
    CHECK(seats.count == HOST_GAMEPAD_SEATS && !host_gamepad_seats_at(&seats, HOST_GAMEPAD_SEATS));
    printf("PASS: %ld orders of controllers dropping out and coming back keep every player's port\n", checked);
    return 0;
}
