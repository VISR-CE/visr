#!/usr/bin/env python3
"""A loaded game state's console script threads whose expressions are gone are ended, not run.

The class: a game state holds the script threads, and a thread's stack frames name script nodes that the state does
not hold. The scenario's nodes last as long as the map. A console command's nodes (the console, init.txt, a cheat
button, the telnet console) are deleted by `hs_node_gc` once no console thread is left. So a state saved while a
console command slept, and loaded after that command finished and its nodes were deleted, brings back a thread whose
frames name nodes that are gone, and `hs_thread_main` halted the game on the first of them ("script node index is
unused or changed"). Any load does it: a checkpoint revert, a skipped cinematic, a saved game, a core.

The probes run the real functions from `source/hs/hs_runtime.c` against a small node and thread store:

- the bug's own sequence (save while a command sleeps, the command ends, the nodes are collected, load);
- the sequences that must keep working (a load before the nodes are collected, which scripted runs rely on; the
  scenario's own threads; a command with an empty stack);
- damaged frames (a link that leaves the stack or does not go down), which end the thread instead of walking on;
- a frame whose node is not one its caller's frame evaluates (another expression compiled into the same slots with
  the same identifiers after a map reload), which ends the thread; one of the same shape is not told apart;
- the wiring: `game_state.c`'s after-load procedures, called as the game calls them, end the thread, and every
  function there that reads a state calls them after it.
"""
import re
import subprocess
import tempfile
from pathlib import Path

from probekit import cc, source as probe_source

ROOT = Path(__file__).resolve().parent.parent
RUNTIME = "source/hs/hs_runtime.c"
GAME_STATE = "source/saved games/game_state.c"
SWEEP = "hs_runtime_port_end_threads_without_nodes"
AFTER_LOAD = "hs_runtime_port_game_state_loaded"
NODES = "source/hs/hs_scenario_definitions.h"
# game_state.c's functions that replace the game's state with a stored one
READERS = ("game_state_read_from_file", "game_state_read_from_persistent_storage", "game_state_read_core")

PRELUDE = r'''
#include <assert.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
typedef unsigned char byte;
typedef int boolean;
typedef float real;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define DATUM_INDEX_TO_ABSOLUTE_INDEX(datum_index) ((datum_index)&0xFFFF)
#define DATUM_INDEX_TO_IDENTIFIER(datum_index) ((datum_index)>>16)
#define DATUM(identifier, absolute_index) (((long)(identifier)<<16)|(absolute_index))
#define FLAG(bit) (1<<(bit))
#define TEST_FLAG(flags, bit) (((flags)&FLAG(bit))!=0)
enum { _error_silent };
enum { NODE_COUNT = 64, THREAD_COUNT = 8 };
struct data_array { long count; };
static struct data_array syntax_array = { NODE_COUNT };
static struct data_array thread_array = { THREAD_COUNT };
static struct data_array *hs_syntax_data = &syntax_array;
static struct data_array *hs_thread_data = &thread_array;
static int messages;

'''

NODE_STORE = r'''
/* the node store: a slot's datum_header is its identifier, 0 when it is free; a deleted slot's next node gets a new
identifier, counted on from FIRST_NODE_IDENTIFIER as a map's are from its tag's */
enum { FIRST_NODE_IDENTIFIER = 0x1c00 };
static struct hs_syntax_node nodes[NODE_COUNT];
static short next_node_identifier = FIRST_NODE_IDENTIFIER;

static void *datum_try_and_get(struct data_array *data, long index)
{
    long absolute_index = DATUM_INDEX_TO_ABSOLUTE_INDEX(index);

    assert(data == hs_syntax_data);
    if (index == NONE || absolute_index >= NODE_COUNT || !nodes[absolute_index].datum_header ||
        nodes[absolute_index].datum_header != (short)DATUM_INDEX_TO_IDENTIFIER(index))
        return NULL;
    return &nodes[absolute_index];
}
'''

STORE = r'''
static struct hs_runtime_globals hs_runtime_globals = { TRUE, NONE };
static struct hs_thread_datum threads[THREAD_COUNT];
#define hs_thread_get(thread_index) (&threads[DATUM_INDEX_TO_ABSOLUTE_INDEX(thread_index)])

static long data_next_index(struct data_array *data, long index)
{
    long absolute_index = index == NONE ? 0 : DATUM_INDEX_TO_ABSOLUTE_INDEX(index) + 1;

    assert(data == hs_thread_data);
    for (; absolute_index < THREAD_COUNT; absolute_index++)
        if (threads[absolute_index].identifier)
            return DATUM(threads[absolute_index].identifier, absolute_index);
    return NONE;
}

static void hs_thread_delete(long thread_index)
{
    assert(hs_thread_get(thread_index)->type != _hs_thread_type_script);
    hs_thread_get(thread_index)->identifier = 0;
}

static void error(int priority, const char *format, ...) { (void)priority; (void)format; messages++; }
/* fake: counts the log line the after-load procedure writes */
void platform_log(const char *format, ...) { (void)format; messages++; }
'''

TESTS = r'''
#define node_get(index) (&nodes[DATUM_INDEX_TO_ABSOLUTE_INDEX(index)])

/* a console expression's node, as hs_compile_expression makes one: a constant */
static long node_new(void)
{
    long absolute_index;

    for (absolute_index = 0; nodes[absolute_index].datum_header; absolute_index++)
        assert(absolute_index + 1 < NODE_COUNT);
    memset(&nodes[absolute_index], 0, sizeof(nodes[absolute_index]));
    nodes[absolute_index].datum_header = next_node_identifier++;
    nodes[absolute_index].flags = FLAG(_hs_syntax_node_primitive_bit);
    nodes[absolute_index].next_node_index = NONE;
    return DATUM(nodes[absolute_index].datum_header, absolute_index);
}

/* a call: its node, whose data is its first node (the function's name) */
static long call_new(void)
{
    long call = node_new();
    long name = node_new();

    node_get(call)->flags = 0;
    node_get(call)->data = name;
    return call;
}

/* a call as the last argument of another */
static long call_new_in(long caller)
{
    long call = call_new();
    long last = node_get(caller)->data;

    while (node_get(last)->next_node_index != NONE)
        last = node_get(last)->next_node_index;
    node_get(last)->next_node_index = call;
    return call;
}

/* hs_node_gc: every console node goes at once */
static void nodes_collect(void)
{
    memset(nodes, 0, sizeof(nodes));
}

static struct hs_thread_datum *thread_new(long absolute_index, int type)
{
    struct hs_thread_datum *thread = &threads[absolute_index];

    memset(thread, 0, sizeof(*thread));
    thread->identifier = (short)(0x7000 + absolute_index);
    thread->type = (byte)type;
    thread->stack = (struct hs_stack_frame *)thread->stack_data;
    thread->stack->expression_index = NONE;
    return thread;
}

/* hs_stack_push, then the call's node */
static void frame_push(struct hs_thread_datum *thread, long expression_index)
{
    struct hs_stack_frame *frame =
        (struct hs_stack_frame *)((byte *)thread->stack + thread->stack->size + sizeof(struct hs_stack_frame));

    frame->previous = thread->stack;
    frame->size = 8;
    frame->expression_index = expression_index;
    thread->stack = frame;
}

static void reset(void)
{
    memset(threads, 0, sizeof(threads));
    memset(nodes, 0, sizeof(nodes));
    next_node_identifier = FIRST_NODE_IDENTIFIER;
    hs_runtime_globals.initialized = TRUE;
    hs_syntax_data = &syntax_array;
    syntax_array.count = NODE_COUNT;
    messages = 0;
}

static int alive(long absolute_index) { return threads[absolute_index].identifier != 0; }

int main(void)
{
    struct hs_thread_datum saved[THREAD_COUNT];
    struct hs_thread_datum *thread;
    long begin, sleep_until, other;

    /* the bug: (begin (sleep_until ...) ...) from init.txt sleeps; the state is saved; the command ends and its nodes
    are collected; the state is loaded */
    reset();
    begin = call_new();
    sleep_until = call_new_in(begin);
    thread = thread_new(0, _hs_thread_type_console_command);
    frame_push(thread, begin);
    frame_push(thread, sleep_until);
    thread_new(1, _hs_thread_type_script);
    memcpy(saved, threads, sizeof(threads));
    hs_thread_delete(DATUM(threads[0].identifier, 0));
    nodes_collect();
    call_new(); /* a later command takes the first slots, with other identifiers */
    memcpy(threads, saved, sizeof(threads));
    assert(hs_runtime_port_end_threads_without_nodes() == 1);
    assert(!alive(0) && alive(1));
    assert(hs_runtime_port_end_threads_without_nodes() == 0);

    /* a load before the command ended (a cutscene skipped at the level's start, with init.txt's timed lines still
    waiting): the nodes are there and the thread carries on */
    reset();
    begin = call_new();
    call_new_in(begin);
    sleep_until = call_new_in(begin);
    thread = thread_new(0, _hs_thread_type_console_command);
    frame_push(thread, begin);
    frame_push(thread, sleep_until);
    memcpy(saved, threads, sizeof(threads));
    memcpy(threads, saved, sizeof(threads));
    assert(hs_runtime_port_end_threads_without_nodes() == 0 && alive(0));

    /* only the lower frame's node is gone: ended all the same */
    node_get(begin)->datum_header = 0;
    assert(hs_runtime_port_end_threads_without_nodes() == 1 && !alive(0));

    /* the map was loaded again, so the identifiers start over, and other commands were compiled into the same
    slots: one whose calls nest another way is told apart (the frame's node is no argument of its caller's), one of
    the same shape is not */
    reset();
    begin = call_new();
    sleep_until = call_new_in(begin);
    thread = thread_new(0, _hs_thread_type_console_command);
    frame_push(thread, begin);
    frame_push(thread, sleep_until);
    memcpy(saved, threads, sizeof(threads));
    reset();
    other = call_new();
    assert(call_new() == sleep_until && other == begin); /* two commands, one after the other, not one in the other */
    memcpy(threads, saved, sizeof(threads));
    assert(hs_runtime_port_end_threads_without_nodes() == 1 && !alive(0));
    reset();
    other = call_new();
    assert(call_new_in(other) == sleep_until && other == begin);
    memcpy(threads, saved, sizeof(threads));
    assert(hs_runtime_port_end_threads_without_nodes() == 0 && alive(0));

    /* a script's call runs the script's own nodes, the map's, which are no arguments of it; a call's frame runs
    only its arguments; a caller that is a constant calls nothing, whatever its data says */
    reset();
    begin = call_new();
    sleep_until = call_new_in(begin);
    other = call_new();
    thread = thread_new(0, _hs_thread_type_console_command);
    frame_push(thread, begin);
    frame_push(thread, sleep_until);
    thread = thread_new(1, _hs_thread_type_console_command);
    frame_push(thread, begin);
    frame_push(thread, other);
    frame_push(thread, call_new_in(other));
    memcpy(saved, threads, sizeof(threads));
    node_get(begin)->flags = FLAG(_hs_syntax_node_script_bit);
    assert(hs_runtime_port_end_threads_without_nodes() == 0 && alive(0) && alive(1));
    node_get(begin)->flags = 0;
    assert(hs_runtime_port_end_threads_without_nodes() == 1 && alive(0) && !alive(1));
    memcpy(threads, saved, sizeof(threads));
    node_get(begin)->flags = FLAG(_hs_syntax_node_primitive_bit);
    assert(hs_runtime_port_end_threads_without_nodes() == 2 && !alive(0) && !alive(1));

    /* an argument list that loops is walked once around, not forever */
    reset();
    begin = call_new();
    other = call_new();
    node_get(node_get(begin)->data)->next_node_index = node_get(begin)->data;
    thread = thread_new(0, _hs_thread_type_console_command);
    frame_push(thread, begin);
    frame_push(thread, other);
    assert(hs_runtime_port_end_threads_without_nodes() == 1 && !alive(0));

    /* a node past the array's count, an index with no identifier, and none at all */
    reset();
    frame_push(thread_new(0, _hs_thread_type_console_command), node_new());
    frame_push(thread_new(1, _hs_thread_type_console_command), node_new());
    frame_push(thread_new(2, _hs_thread_type_console_command), 5);
    frame_push(thread_new(3, _hs_thread_type_console_command), NONE);
    syntax_array.count = 1;
    assert(hs_runtime_port_end_threads_without_nodes() == 3);
    assert(alive(0) && !alive(1) && !alive(2) && !alive(3));

    /* a command with no call in hand has no frame to check; the scenario's threads are not this function's (their
    nodes are the map's), whatever their frames say */
    reset();
    thread_new(0, _hs_thread_type_console_command);
    frame_push(thread_new(1, _hs_thread_type_script), DATUM(0x1234, 3));
    frame_push(thread_new(2, _hs_thread_type_global_initialize), DATUM(0x1234, 3));
    assert(hs_runtime_port_end_threads_without_nodes() == 0);
    assert(alive(0) && alive(1) && alive(2));

    /* damaged links: a frame that names itself, one that goes up, one outside the stack; each ends, none loops */
    reset();
    begin = call_new();
    thread = thread_new(0, _hs_thread_type_console_command);
    frame_push(thread, begin);
    thread->stack->previous = thread->stack;
    thread = thread_new(1, _hs_thread_type_console_command);
    frame_push(thread, begin);
    thread->stack->previous = thread->stack + 2;
    thread = thread_new(2, _hs_thread_type_console_command);
    thread->stack = (struct hs_stack_frame *)(thread->stack_data + HS_THREAD_STACK_SIZE);
    thread = thread_new(3, _hs_thread_type_console_command);
    thread->stack = (struct hs_stack_frame *)(threads[4].stack_data);
    thread = thread_new(5, _hs_thread_type_console_command);
    thread->stack = NULL;
    thread = thread_new(6, _hs_thread_type_console_command);
    frame_push(thread, begin);
    thread->stack->previous = (struct hs_stack_frame *)threads[5].stack_data;
    assert(hs_runtime_port_end_threads_without_nodes() == 6);

    /* before a map's scripts are set up there is nothing to check */
    reset();
    frame_push(thread_new(0, _hs_thread_type_console_command), DATUM(0x1234, 3));
    hs_runtime_globals.initialized = FALSE;
    assert(hs_runtime_port_end_threads_without_nodes() == 0 && alive(0));
    hs_runtime_globals.initialized = TRUE;
    hs_syntax_data = NULL;
    assert(hs_runtime_port_end_threads_without_nodes() == 0 && alive(0));

    /* the wiring: game_state.c's after-load procedures, each called once as game_state_call_after_load_procs does,
    end the thread and say so; a load that ends none says nothing */
    reset();
    frame_push(thread_new(0, _hs_thread_type_console_command), DATUM(0x1234, 3));
    after_load_procs_call();
    assert(!alive(0) && messages == 2 && others_called == OTHER_PROCS);
    after_load_procs_call();
    assert(messages == 2);

    puts("PASS: a loaded game state's console threads without nodes are ended");
    return 0;
}
'''


def after_load_wiring() -> str:
    """game_state.c's after-load procedure list as the game has it, with every procedure but the script runtime's
    replaced by a counter, and a caller that walks it as game_state_call_after_load_procs does"""
    marker = "static game_state_after_load_proc after_load_procs[] ="
    block = probe_source.block(GAME_STATE, marker)
    names = [name for name in re.findall(r"[A-Za-z_]\w*", probe_source.mask(block[block.index("{"):])) if name != AFTER_LOAD]
    others = "".join(f"static void {name}(void) {{ others_called++; }}\n" for name in names)
    return (f"enum {{ OTHER_PROCS = {len(names)} }};\nstatic int others_called;\n{others}"
            f"typedef void (*game_state_after_load_proc)(void);\n{block};\n"
            "static void after_load_procs_call(void)\n{\n"
            "    unsigned long index;\n\n    others_called = 0;\n"
            "    for (index = 0; index < sizeof(after_load_procs) / sizeof(after_load_procs[0]); index++)\n"
            "        after_load_procs[index]();\n}\n")


def probe() -> str:
    definitions = "".join(text + ";\n" for text in (
        probe_source.enumeration(RUNTIME, "_hs_thread_type_console_command"),
        probe_source.enumeration(RUNTIME, "HS_THREAD_STACK_SIZE"),
        probe_source.enumeration(RUNTIME, "_hs_syntax_node_primitive_bit"),
        probe_source.structure(NODES, "hs_syntax_node"),
        probe_source.structure(RUNTIME, "hs_runtime_globals"),
        probe_source.structure(RUNTIME, "hs_stack_frame"),
        probe_source.structure(RUNTIME, "hs_thread_datum"),
    ))
    functions = "\n".join(probe_source.function(RUNTIME, name)
                          for name in ("hs_stack_frame_node_exists", "hs_stack_frame_node_called_from",
                                       "hs_thread_frames_have_nodes", SWEEP, AFTER_LOAD))
    return PRELUDE + definitions + NODE_STORE + STORE + functions + "\n" + after_load_wiring() + TESTS


def check_loaders():
    """every function of game_state.c that reads a stored state over the game's calls the after-load procedures after
    it, so the state's console threads are checked whichever way it was loaded"""
    text = probe_source.read(GAME_STATE)
    loaders = []
    for name, start, _, end in probe_source.definitions(text, GAME_STATE):
        definition = text[start:end]
        for reader in READERS:
            if name != reader and reader in probe_source.called_names(definition):
                loaders.append(name)
                assert probe_source.calls_in_order(definition, reader, "game_state_call_after_load_procs"), \
                    f"{name} loads a state ({reader}) without the after-load procedures after it"
    assert len(set(loaders)) >= len(READERS), f"{GAME_STATE}: found only {loaders} reading a state; were the readers renamed?"


def test_loaded_console_threads_without_nodes_end():
    check_loaders()
    assert probe_source.reach_contains(RUNTIME, AFTER_LOAD, SWEEP)
    with tempfile.TemporaryDirectory(prefix="hs-loaded-threads-") as tmp:
        path = Path(tmp) / "test.c"
        binary = Path(tmp) / "test"
        path.write_text(probe(), encoding="latin-1")
        cc.build([path], output=binary, std="c11", extra_warnings=True, sanitize=True)
        subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    test_loaded_console_threads_without_nodes_end()
