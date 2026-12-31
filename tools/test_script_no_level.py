#!/usr/bin/env python3
"""A script call that reads the game's clock ends its script when no level is loaded, instead of ending the game.

The class: `init.txt` and a console run script calls before any level is loaded, and the game's clock exists only while
one is. `sleep`, `sleep_until` and `game_time` read it with `game_time_get`, whose assertion then stopped the program.

The probe runs the real thread loop, evaluators and stack functions of `source/hs/hs_runtime.c`, and the evaluators of
`source/hs/hs.c`, on a console command's thread. Its `game_time_get` exits as the assertion does.
"""
import subprocess
import tempfile
from pathlib import Path

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc, source as probe_source

RUNTIME = "source/hs/hs_runtime.c"
HS = "source/hs/hs.c"
HS_HEADER = "source/hs/hs.h"
NODES = "source/hs/hs_scenario_definitions.h"

PRELUDE = r'''
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef unsigned char byte;
typedef unsigned char boolean;
typedef float real;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define MIN(a, b) ((a)<(b) ? (a) : (b))
#define MAX(a, b) ((a)>(b) ? (a) : (b))
#define FLAG(bit) (1<<(bit))
#define TEST_FLAG(flags, bit) (((flags)&FLAG(bit))!=0)
#define SET_FLAG(flags, bit, value) ((value) ? ((flags) |= FLAG(bit)) : ((flags) &= ~FLAG(bit)))
#define match_assert(file, line, expression) assert(expression)
#define match_hs_assert(file, line, thread_index, expression, reason) assert(expression)
#define TAG_BLOCK_GET_ELEMENT(block, index, type) ((type *)(block)->address+(index))
enum { _error_silent };
struct data_array { long count; long size; void *data; };
struct tag_block { long count; void *address; };
struct scenario { struct tag_block hs_scripts; };
static struct scenario scenario;
static struct scenario *global_scenario_get(void) { return &scenario; }
static int messages;
#define error(priority, ...) ((void)(priority), printf(__VA_ARGS__), puts(""), messages++)
typedef boolean (*hs_function_parse_proc)(short function_index, long expression_index);
typedef void (*hs_evaluate_procedure)(short function_index, long thread_index, boolean initialize);

/* the clock: a level's, or none */
static boolean clock_exists;
static long clock_time;
boolean game_time_initialized(void) { return clock_exists; }
static long game_time_get(void)
{
    if (!clock_exists)
    {
        fputs("game_time_get without a clock\n", stderr);
        exit(3);
    }
    return clock_time;
}
static boolean game_in_progress(void) { return clock_exists; }
'''

STORE = r'''
enum { NODE_COUNT = 512, CALL_SLEEP = 0, CALL_SLEEP_UNTIL, CALL_TIME, CALL_COUNT };
static struct hs_runtime_globals hs_runtime_globals = { TRUE, NONE };
static struct hs_thread_datum threads[2];
static struct data_array thread_array = { 2, sizeof(struct hs_thread_datum), threads };
static struct data_array *hs_thread_data = &thread_array;
static struct hs_syntax_node nodes[NODE_COUNT];
static boolean thread_deleted;
#define hs_thread_get(thread_index) (&threads[thread_index])
#define hs_syntax_get(expression_index) (&nodes[expression_index])
static struct hs_function_definition functions[CALL_COUNT];
static const long hs_function_table_count = CALL_COUNT;
#define hs_function_get(function_index) (&functions[function_index])
static boolean hs_type_valid(short type) { return type >= 0; }
static long hs_cast(long thread_index, short actual, short desired, long value)
{ (void)thread_index; (void)actual; (void)desired; return value; }
static short hs_global_get_type(short designator) { (void)designator; return 0; }
static long hs_global_evaluate(short designator) { (void)designator; return 0; }
static boolean hs_scenario_script_disabled(short script_index) { (void)script_index; return FALSE; }
static void hs_script_evaluate(short index, long thread_index, boolean initialize)
{ (void)index; (void)thread_index; (void)initialize; abort(); }
static long hs_find_thread_by_script(short script_index) { (void)script_index; return NONE; }
static const char *hs_thread_format(long thread_index) { (void)thread_index; return "console"; }
static void hs_thread_delete(long thread_index) { (void)thread_index; thread_deleted = TRUE; }
static void hs_evaluate(long thread_index, long expression_index, long *destination);
static void *hs_stack_allocate(long thread_index, long size);
static boolean hs_stack_push(long thread_index);
void hs_return(long thread_index, long value);
'''

TESTS = r'''
static long node_count;

static long node_new(short flags, short index, long data)
{
    assert(node_count < NODE_COUNT);
    memset(&nodes[node_count], 0, sizeof(nodes[node_count]));
    nodes[node_count].flags = flags;
    nodes[node_count].index = index;
    nodes[node_count].next_node_index = NONE;
    nodes[node_count].data = data;
    return node_count++;
}

static long constant(long value) { return node_new(FLAG(_hs_syntax_node_primitive_bit), 0, value); }

static long call(short function_index, long first, long second)
{
    long name = constant(0);

    nodes[name].next_node_index = first;
    if (first != NONE)
        nodes[first].next_node_index = second;
    return node_new(0, function_index, name);
}

/* hs_runtime_evaluate's console thread */
static struct hs_thread_datum *run(long expression)
{
    struct hs_thread_datum *thread = &threads[1];

    memset(threads, 0, sizeof(threads));
    thread_deleted = FALSE;
    messages = 0;
    thread->stack = (struct hs_stack_frame *)thread->stack_data;
    thread->stack->expression_index = NONE;
    thread->type = _hs_thread_type_console_command;
    thread->script_index = NONE;
    hs_evaluate(1, expression, &thread->result);
    hs_thread_main(1);
    return thread;
}

int main(int argc, char **argv)
{
    long expression;
    struct hs_thread_datum *thread;
    boolean waits;

    assert(argc == 3);
    clock_exists = !strcmp(argv[2], "level");
    clock_time = 100;
    functions[CALL_SLEEP].evaluate = hs_evaluate_sleep;
    functions[CALL_SLEEP_UNTIL].evaluate = hs_evaluate_sleep_until;
    functions[CALL_TIME].evaluate = game_time_get_evaluate;
    waits = !strncmp(argv[1], "sleep_until", 11);
    if (!strcmp(argv[1], "sleep"))
        expression = call(CALL_SLEEP, constant(30), NONE);
    else if (!strcmp(argv[1], "sleep_until"))
        expression = call(CALL_SLEEP_UNTIL, constant(FALSE), NONE);
    else if (!strcmp(argv[1], "sleep_until-options"))
    {
        long ticks = constant(5);

        expression = call(CALL_SLEEP_UNTIL, constant(FALSE), ticks);
        nodes[ticks].next_node_index = constant(30);
    }
    else if (!strcmp(argv[1], "game_time"))
        expression = call(CALL_TIME, NONE, NONE);
    else if (!strcmp(argv[1], "deep"))
    {
        /* calls nested further than a thread's stack holds, as a map's scripts may be */
        long depth;

        expression = call(CALL_TIME, NONE, NONE);
        for (depth = 0; depth < 200; depth++)
            expression = call(CALL_SLEEP, expression, NONE);
    }
    else
    {
        /* the call is another's argument, so its caller's frame waits on it */
        assert(!strcmp(argv[1], "nested"));
        expression = call(CALL_SLEEP, call(CALL_TIME, NONE, NONE), NONE);
    }

    thread = run(expression);
    if (!strcmp(argv[1], "deep"))
    {
        /* the thread is ended and its frames let go; nothing is written past its stack and the game goes on */
        assert(thread_deleted && messages == 1);
        assert(thread->stack == (struct hs_stack_frame *)thread->stack_data && !thread->flags);
        assert(!thread->sleep_until);
        return 0;
    }
    if (!clock_exists)
    {
        assert(thread_deleted && messages == 1);
        assert(thread->stack == (struct hs_stack_frame *)thread->stack_data && !thread->flags);
        return 0;
    }
    /* a console command's thread ends with its last call, so only an unfinished sleep_until keeps it */
    assert(!messages && thread_deleted == !waits);
    if (!strcmp(argv[1], "game_time"))
        assert(thread->result == 100);
    else
        assert(thread->sleep_until == (!strcmp(argv[1], "nested") ? 200 :
            !strcmp(argv[1], "sleep_until-options") ? 105 : 130));
    if (waits)
    {
        /* it goes on once the time comes, and ends at its limit when it has one */
        for (; !thread_deleted && clock_time < 400; clock_time++)
            hs_thread_main(1);
        assert(thread_deleted == !strcmp(argv[1], "sleep_until-options"));
    }
    return 0;
}
'''

DEFINED = ("hs_stack_push", "hs_stack_allocate", "hs_stack_overflow", "hs_syntax_error", "hs_return", "hs_evaluate",
           "hs_evaluate_sleep_until", "hs_evaluate_sleep", "hs_thread_main")


def probe() -> str:
    runtime = probe_source.read(RUNTIME)
    hs = probe_source.read(HS)
    # helpers the evaluators share, when there are some
    shared = [name for name in ("hs_thread_stop", "hs_thread_has_game_time") if probe_source.defined_in(runtime, name)]
    time_evaluator = probe_source.function(HS, "game_time_get_evaluate") \
        if probe_source.defined_in(hs, "game_time_get_evaluate") else \
        probe_source.macro(HS, "HS_EVALUATE_RETURN_LONG") + "\nHS_EVALUATE_RETURN_LONG(game_time_get_evaluate, game_time_get)"
    definitions = "".join(text + ";\n" for text in (
        probe_source.enumeration(RUNTIME, "_hs_thread_type_console_command"),
        probe_source.enumeration(RUNTIME, "HS_THREAD_STACK_SIZE"),
        probe_source.enumeration(RUNTIME, "_hs_syntax_node_primitive_bit"),
        probe_source.enumeration(RUNTIME, "_hs_thread_stack_overflow_bit"),
        "enum { _hs_function_sleep = 0, _hs_function_sleep_until = 1, _hs_script_startup = 0, _hs_script_dormant, "
        "_hs_script_static, _hs_script_stub }",
        probe_source.structure(NODES, "hs_syntax_node"),
        probe_source.structure(NODES, "hs_script"),
        probe_source.structure(HS_HEADER, "hs_function_definition"),
        probe_source.structure(RUNTIME, "hs_runtime_globals"),
        probe_source.structure(RUNTIME, "hs_stack_frame"),
        probe_source.structure(RUNTIME, "hs_thread_datum"),
    ))
    functions = "\n".join(probe_source.function(RUNTIME, name) for name in (*shared, *DEFINED))
    prototypes = "static void hs_stack_overflow(long thread_index);\nstatic void hs_syntax_error(long thread_index);\n" \
        "boolean hs_thread_has_game_time(long thread_index);\n"
    return "\n".join((PRELUDE, definitions, probe_source.macro(RUNTIME, "valid_thread"), STORE, prototypes, functions,
                      time_evaluator, TESTS))


@pytest.fixture(scope="module")
def binary():
    with tempfile.TemporaryDirectory(prefix="script-no-level-") as tmp:
        path = Path(tmp) / "test.c"
        output = Path(tmp) / "test"
        path.write_text(probe(), encoding="latin-1")
        # a frame's locals are packed as the game packs them, at any alignment; the evaluators share one signature
        cc.build([path], output=output, std="c11", extra_warnings=True, sanitize=True, relaxed=["unused-parameter"],
                 options=["-fno-sanitize=alignment"])
        yield output


@pytest.mark.parametrize("clock", ("menu-less", "level"))
@pytest.mark.parametrize("script", ("sleep", "sleep_until", "sleep_until-options", "game_time", "nested"))
def test_script_that_reads_the_clock(binary, script, clock):
    result = subprocess.run([str(binary), script, clock], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)
    assert result.returncode == 0, result.stdout + result.stderr


def test_script_nested_past_its_stack_ends(binary):
    """Calls nested deeper than a thread's stack end the thread; the original halted the game ("stack overflow.")."""
    result = subprocess.run([str(binary), "deep", "level"], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)
    assert result.returncode == 0, result.stdout + result.stderr
