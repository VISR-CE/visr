/* visibility_ring.h's rules, natively (tools/ios_test.py): a made-up renderer that takes entries for tests, commits
   command buffers at any point (between tests or inside one) and runs their completion handlers in any order. An
   entry must never be handed out while the handler that reads it has not run, a full ring must refuse instead of
   lapping, and every entry must come back. */
#include "visibility_ring.h"

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int failures, checks;
#define CHECK(condition) do { checks++; if (!(condition)) { failures++; \
    fprintf(stderr, "visibility_ring_probe: line %d: %s\n", __LINE__, #condition); } } while (0)

/* the rule the ring replaced: an entry was free once any command buffer at or after its own had completed */
static int old_rule_busy(uint64_t entry_serial, uint64_t latest_completed) {
    return entry_serial > latest_completed;
}

static struct visibility_ring ring;

/* ---------- the made-up renderer */

struct test_record { unsigned long first, count; uint32_t id; };
struct commit_record {
    struct test_record tests[64]; int test_count;
    unsigned long ring_first, ring_count;
    int live;
};

/* each entry's test, and whether a handler has read it since it was taken */
static uint32_t owner[VISIBILITY_ENTRIES];
static unsigned char unread[VISIBILITY_ENTRIES];

static struct commit_record commits[32];
/* the open command buffer's tests, and the open test */
static struct test_record open_tests[64]; static int open_test_count;
static int test_active; static unsigned long test_first, test_count; static uint32_t test_id, next_id = 1;
static unsigned long refused;

static void test_begin(void) { test_active = 1; test_count = 0; test_id = next_id++; }

/* a pass of the open test: an entry, unless the ring is full */
static void test_pass(void) {
    long entry = visibility_ring_take(&ring);

    if (entry == VISIBILITY_RING_FULL) { refused++; return; }
    CHECK(entry >= 0 && entry < VISIBILITY_ENTRIES);
    /* never an entry a handler still has to read */
    CHECK(!unread[entry]);
    if (!test_count) test_first = (unsigned long)entry;
    /* a test's entries are consecutive: its handler reads first to first + count - 1 */
    CHECK((unsigned long)entry == (test_first + test_count) % VISIBILITY_ENTRIES);
    test_count++;
    owner[entry] = test_id; unread[entry] = 1;
}

static void test_end(void) {
    test_active = 0;
    if (test_count && open_test_count < 64) {
        struct test_record record = { test_first, test_count, test_id };
        open_tests[open_test_count++] = record;
    }
    else if (test_count) {
        /* (the probe's list is full: read at once, as a handler would) */
        unsigned long entry;
        for (entry = 0; entry < test_count; entry++) unread[(test_first + entry) % VISIBILITY_ENTRIES] = 0;
    }
}

/* commits the open command buffer; -1 when the probe has no room for another in flight */
static int commit(void) {
    int at;

    for (at = 0; at < 32 && commits[at].live; at++) ;
    if (at == 32) return -1;
    memcpy(commits[at].tests, open_tests, sizeof(open_tests)); commits[at].test_count = open_test_count;
    open_test_count = 0;
    visibility_ring_hand(&ring, test_active ? test_count : 0, &commits[at].ring_first, &commits[at].ring_count);
    commits[at].live = 1;
    return at;
}

/* a command buffer's completion handler: adds up its tests, then releases what its commit handed it */
static void handler(int at) {
    int test; unsigned long entry;

    CHECK(commits[at].live);
    for (test = 0; test < commits[at].test_count; test++)
        for (entry = 0; entry < commits[at].tests[test].count; entry++) {
            unsigned long index = (commits[at].tests[test].first + entry) % VISIBILITY_ENTRIES;
            /* still the test's own entry: nothing took it in between */
            CHECK(owner[index] == commits[at].tests[test].id);
            CHECK(unread[index]);
            unread[index] = 0;
        }
    visibility_ring_release(&ring, commits[at].ring_first, commits[at].ring_count);
    commits[at].live = 0;
}

static void reset(void) {
    memset(&ring, 0, sizeof(ring)); memset(owner, 0, sizeof(owner)); memset(unread, 0, sizeof(unread));
    memset(commits, 0, sizeof(commits)); open_test_count = 0; test_active = 0; test_count = 0; refused = 0;
}

static unsigned long busy_count(void) {
    unsigned long entry, count = 0;
    for (entry = 0; entry < VISIBILITY_ENTRIES; entry++) count += atomic_load(&ring.busy[entry]);
    return count;
}

/* ---------- the cases */

/* handlers out of commit order: buffer 2's runs before buffer 1's, and the ring comes around to buffer 1's entry */
static void out_of_order(void) {
    int first, second; unsigned long entry;

    reset();
    test_begin(); test_pass(); test_end(); first = commit();     /* entry 0, command buffer 1 */
    test_begin(); test_pass(); test_end(); second = commit();    /* entry 1, command buffer 2 */
    handler(second);
    /* the old rule calls entry 0 free here (buffer 2 completed), though buffer 1's handler has not read it */
    CHECK(!old_rule_busy(1, 2));
    CHECK(atomic_load(&ring.busy[0]) && !atomic_load(&ring.busy[1]));
    /* around the ring to entry 0, each test resolved at once */
    for (entry = 2; entry < VISIBILITY_ENTRIES; entry++) {
        int at;
        test_begin(); test_pass(); test_end(); at = commit(); handler(at);
    }
    CHECK(ring.next == 0 && refused == 0);
    test_begin(); test_pass();
    CHECK(refused == 1 && test_count == 0);
    handler(first);
    test_pass();
    CHECK(refused == 1 && test_count == 1 && test_first == 0);
    test_end(); handler(commit());
    CHECK(busy_count() == 0 && ring.taken == 0);
}

/* one test that takes the whole ring: the next pass is refused, a commit inside the test frees nothing, and the
   commit after its end frees all of it */
static void whole_ring(void) {
    unsigned long entry; int inside, after;

    reset();
    /* (started off entry 0, so the full ring's range wraps) */
    test_begin(); test_pass(); test_end(); handler(commit());
    test_begin();
    for (entry = 0; entry < VISIBILITY_ENTRIES; entry++) test_pass();
    CHECK(refused == 0 && test_count == VISIBILITY_ENTRIES && busy_count() == VISIBILITY_ENTRIES);
    test_pass();
    CHECK(refused == 1);
    inside = commit();
    CHECK(commits[inside].ring_count == 0);
    handler(inside);
    CHECK(busy_count() == VISIBILITY_ENTRIES);
    test_pass();
    CHECK(refused == 2);
    test_end(); after = commit();
    CHECK(commits[after].ring_count == VISIBILITY_ENTRIES && commits[after].ring_first == 1);
    handler(after);
    CHECK(busy_count() == 0 && ring.taken == 0);
    test_begin(); test_pass(); CHECK(refused == 2 && test_count == 1);
    test_end(); handler(commit());
}

/* a test begun again without ending: the first one's entries go with the next commit */
static void abandoned(void) {
    int at;

    reset();
    test_begin(); test_pass(); test_pass(); test_pass();
    /* (nothing will read them) */
    unread[0] = unread[1] = unread[2] = 0;
    test_begin();
    at = commit();
    CHECK(commits[at].ring_first == 0 && commits[at].ring_count == 3);
    handler(at);
    CHECK(busy_count() == 0);
    test_end();
}

/* tests of random lengths, commits between and inside them, handlers in random order, with up to `flight` command
   buffers in flight, so that the ring fills and refuses when the handlers fall behind */
static void random_play(unsigned seed, int flight, unsigned long steps, unsigned long longest) {
    unsigned long step; int at, live;

    reset();
    srand(seed);
    for (step = 0; step < steps; step++) {
        unsigned long passes = (unsigned long)rand() % longest, pass;

        test_begin();
        for (pass = 0; pass < passes; pass++) {
            test_pass();
            if (rand() % 16 == 0 && (at = commit()) < 0) handler(rand() % 32);
        }
        test_end();
        if (rand() % 3 == 0) commit();
        for (live = 0, at = 0; at < 32; at++) live += commits[at].live;
        while (live > flight || (live && rand() % 4 == 0)) {
            at = rand() % 32;
            if (commits[at].live) { handler(at); live--; }
        }
    }
    commit();
    for (at = 0; at < 32; at++) if (commits[at].live) handler(at);
    CHECK(busy_count() == 0 && ring.taken == 0);
    for (at = 0; at < VISIBILITY_ENTRIES; at++) CHECK(!unread[at]);
}

int main(void) {
    unsigned seed;

    out_of_order();
    whole_ring();
    abandoned();
    for (seed = 1; seed <= 12; seed++) {
        /* short tests, as lens flares are: the ring never fills */
        random_play(seed, 3, 20000, 4);
        CHECK(refused == 0);
        /* long tests with many buffers in flight: it fills, and refuses */
        random_play(seed, 24, 3000, 900);
    }
    random_play(99, 31, 3000, 3000);
    CHECK(refused > 0);
    if (failures) { fprintf(stderr, "visibility_ring_probe: %d of %d checks failed\n", failures, checks); return 1; }
    printf("visibility_ring_probe: %d checks passed\n", checks);
    return 0;
}
