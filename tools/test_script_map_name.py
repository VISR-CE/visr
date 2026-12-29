"""A map's script may name the next mission of its campaign, and no other map.

Bug class: a script function that reaches the whole game is either refused to a map, so that a Custom Edition campaign
that calls it stops there, or handed to the map with the console's powers. `map_name` and `multiplayer_map_name` do
less for a map's script than for the console, which their evaluators decide from the kind of the calling thread.

The probe compiles the game's own evaluators and calls each from every kind of thread, with its argument still being
evaluated, and with a string and without one. What the game does with the named mission is in
`test_coop_level_progress.py`.
"""
from __future__ import annotations

import re
import subprocess

from probekit import cc
from probekit import source as probe_source

HS = "source/hs/hs.c"
RUNTIME = "source/hs/hs_runtime.c"
EVALUATORS = ("main_set_map_name_evaluate", "main_set_multiplayer_map_name_evaluate")

# functions that restart the map, change the player's own settings, or stop the game: never a map's to call
CONSOLE_ONLY = ("game_variant", "map_reset", "game_difficulty_set", "crash")

PRELUDE = r"""
#include <stdio.h>
#include <string.h>

typedef unsigned char boolean;
#define TRUE 1
#define FALSE 0

struct hs_thread_datum
{
	char type;
};

static struct hs_thread_datum threads[8];
static struct hs_thread_datum *hs_thread_get(long thread_index)
{
	return &threads[thread_index];
}

static char const *argument;
static boolean pending;
static long *hs_macro_function_evaluate(short function_index, long thread_index, boolean initialize)
{
	(void)function_index; (void)thread_index; (void)initialize;
	return pending ? NULL : (long *)(void *)&argument;
}

static char calls[256];
static void called(char const *what, char const *name)
{
	size_t used = strlen(calls);

	snprintf(calls + used, sizeof(calls) - used, "%s(%s) ", what, name ? name : "none");
}
static void hs_return(long thread_index, long value)
{
	(void)thread_index; (void)value;
	called("return", "0");
}
static void main_set_map_name(char const *name) { called("switch", name); }
static void main_set_multiplayer_map_name(char const *name) { called("lobby", name); }
static void main_won_map_to_level(char const *name) { called("won", name); }
"""

TESTS = r"""
typedef void (*evaluator)(short function_index, long thread_index, boolean initialize);

static int failures;
static void check(evaluator evaluate, int type, char const *name, boolean waits, char const *expected, int line)
{
	calls[0] = 0;
	threads[3].type = (char)type;
	argument = name;
	pending = waits;
	evaluate(0, 3, FALSE);
	if (strcmp(calls, expected))
	{
		printf("line %d: \"%s\", not \"%s\"\n", line, calls, expected);
		failures++;
	}
}
#define CHECK(evaluate, type, name, waits, expected) check(evaluate, type, name, waits, expected, __LINE__)

int main(void)
{
	int const map_threads[] = { _hs_thread_type_script, _hs_thread_type_global_initialize };
	unsigned index;

	CHECK(main_set_map_name_evaluate, _hs_thread_type_console_command, "a30", FALSE, "switch(a30) return(0) ");
	CHECK(main_set_multiplayer_map_name_evaluate, _hs_thread_type_console_command, "beavercreek", FALSE, "lobby(beavercreek) return(0) ");
	for (index = 0; index < sizeof(map_threads) / sizeof(map_threads[0]); index++)
	{
		CHECK(main_set_map_name_evaluate, map_threads[index], "mission2", FALSE, "won(mission2) return(0) ");
		CHECK(main_set_map_name_evaluate, map_threads[index], NULL, FALSE, "won(none) return(0) ");
		CHECK(main_set_multiplayer_map_name_evaluate, map_threads[index], "beavercreek", FALSE, "return(0) ");
		CHECK(main_set_multiplayer_map_name_evaluate, map_threads[index], NULL, FALSE, "return(0) ");
	}
	for (index = _hs_thread_type_script; index <= _hs_thread_type_console_command; index++)
	{
		CHECK(main_set_map_name_evaluate, (int)index, "a30", TRUE, "");
		CHECK(main_set_multiplayer_map_name_evaluate, (int)index, "a30", TRUE, "");
	}
	return failures != 0;
}
"""


def _program(evaluators: str) -> str:
    return "\n".join((
        PRELUDE,
        probe_source.enumeration(RUNTIME, "_hs_thread_type_console_command") + ";",
        probe_source.structure(HS, "hs_arguments_string") + ";",
        probe_source.function(RUNTIME, "hs_runtime_thread_is_console_command"),
        evaluators,
        TESTS,
    ))


def _run(tmp_path, evaluators: str) -> subprocess.CompletedProcess:
    path = tmp_path / "test.c"
    binary = tmp_path / "test"
    path.write_text(_program(evaluators), encoding="latin-1")
    cc.build([path], output=binary, std="c11", extra_warnings=True, sanitize=True)
    return subprocess.run([str(binary)], capture_output=True, text=True, check=False)


def _evaluators() -> str:
    return "\n".join(probe_source.function(HS, name) for name in EVALUATORS)


def _table() -> list[tuple[str, bool]]:
    """each script function with whether a map may call it, in the table's order"""
    text = probe_source.read(HS)
    functions = text[text.index("struct hs_function_table_storage hs_function_table="):]
    names = re.findall(r"&(\w+)_definition\b", functions[:functions.index("};")])
    allowed = text[text.index("hs_function_allowed_in_maps[]="):]
    entries = re.findall(r"^\t(TRUE|FALSE), /\* ([^\s:]+)", allowed[:allowed.index("};")], re.MULTILINE)
    assert len(names) == len(entries) > 300
    # (a definition's own name is not always its script name: compare where the two are the same)
    listed = {name for _, name in entries}
    assert not [(name, entry) for name, (_, entry) in zip(names, entries) if name in listed and name != entry]
    return [(name, answer == "TRUE") for answer, name in entries]


def test_the_console_switches_maps_and_a_script_only_names_the_next_mission(tmp_path):
    result = _run(tmp_path, _evaluators())
    assert result.returncode == 0, result.stdout + result.stderr


def test_the_probe_sees_a_script_with_the_consoles_powers(tmp_path):
    evaluators = _evaluators()
    asked = "hs_runtime_thread_is_console_command(thread_index)"
    assert evaluators.count(asked) == len(EVALUATORS)
    result = _run(tmp_path, evaluators.replace(asked, "thread_index >= 0"))
    assert result.returncode == 1, result.stdout + result.stderr
    assert "switch(mission2)" in result.stdout and "lobby(beavercreek)" in result.stdout, result.stdout


def test_a_map_may_call_both_names_and_nothing_that_restarts_or_stops_the_game():
    allowed = dict(_table())
    assert allowed["map_name"] and allowed["multiplayer_map_name"]
    assert not [name for name in CONSOLE_ONLY if allowed[name]]
