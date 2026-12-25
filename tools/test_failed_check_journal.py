"""The journal of failed checks (port/linux/game/failed_check.c, failed_check_journal.h): the record of a failed
check is in the file before the game stops for it, a check the game carries on past gets one a minute at most and a
run 64, and a run with more places than the table holds still counts them.

The real code, built as it is, against a game the probe fakes (a map, a tick, a data folder).
"""
import json
import re
import subprocess
from pathlib import Path

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc, source

ROOT = Path(__file__).resolve().parents[1]
GAME = ROOT / "port/linux/game"

# what failed_check.c includes of the game, as little as it uses
HEADERS = {
    "cseries.h": r'''
typedef unsigned char boolean;
#define TRUE 1
#define FALSE 0
#define NONE -1
#define NUMBEROF(array) ((int)(sizeof(array) / sizeof((array)[0])))
''',
    "cseries_windows.h": "short stack_walk_addresses(unsigned long *addresses, short maximum_count, short levels_to_ignore);\n",
    "errors.h": "enum { _error_silent = 2 };\nvoid error(int priority, char const *format, ...);\n",
    "game/game.h": r'''
enum { _game_connection_local, _game_connection_network_client, _game_connection_network_server,
	_game_connection_film_playback };
char const *game_loaded_map_name(void);
short game_connection(void);
boolean game_time_initialized(void);
long game_time_get(void);
''',
    "game/game_engine.h": "boolean game_engine_running(void);\n",
}

FAKES = r'''
#include <assert.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static const char *folder, *map = "levels\\b30\\b30";
static int connection = 2, engine, ticking = 1, fail_inside, errors, stops_inside = -1;
static char last_error[512];

boolean failed_check(char const *file, long line, char const *expression, char const *check);

/* fake: the game's file calls take an Xbox path and put the data folder before it, whatever it is
(platform_translate_path in port/linux/src/xbox_files.c) */
static const char *translated(const char *path, char *host_path, size_t size)
{
	char *cursor;

	if (path[0] && path[1] == ':')
		path += 2;
	snprintf(host_path, size, "%s/%s", folder, path + strspn(path, "\\/"));
	for (cursor = host_path; *cursor; cursor++)
		if (*cursor == '\\')
			*cursor = '/';
	return host_path;
}
static FILE *halo_linux_fopen(const char *path, const char *mode)
{
	char host_path[1024];

	return fopen(translated(path, host_path, sizeof(host_path)), mode);
}
static int halo_linux_remove(const char *path)
{
	char host_path[1024];

	return remove(translated(path, host_path, sizeof(host_path)));
}
static int halo_linux_rename(const char *old_path, const char *new_path)
{
	char old_host_path[1024], new_host_path[1024];

	return rename(translated(old_path, old_host_path, sizeof(old_host_path)),
		translated(new_path, new_host_path, sizeof(new_host_path)));
}
void error(int priority, char const *format, ...) /* fake: keeps the last line for the probe to read */
{
	va_list arguments;

	(void)priority;
	va_start(arguments, format);
	vsnprintf(last_error, sizeof(last_error), format, arguments);
	va_end(arguments);
	errors++;
}
char const *game_loaded_map_name(void) /* fake: the probe's map, and a check that fails while a record is written */
{
	if (fail_inside)
	{
		fail_inside = 0;
		stops_inside = failed_check("c:\\halo\\SOURCE\\game\\game.c", 1, "inside", "inside");
	}
	return map;
}
short game_connection(void) { return (short)connection; } /* fake: the probe's part in the game */
boolean game_engine_running(void) { return (boolean)engine; } /* fake: multiplayer or not, as the probe says */
boolean game_time_initialized(void) { return (boolean)ticking; } /* fake: a game time or none */
long game_time_get(void) { assert(ticking); return 5121; } /* fake: asked only when there is a game time */
short stack_walk_addresses(unsigned long *addresses, short maximum_count, short levels_to_ignore) /* fake: three frames */
{
	assert(maximum_count >= 3 && levels_to_ignore == 0);
	addresses[0] = 0x12ab34; addresses[1] = 0x12cd56; addresses[2] = 0xdeadbeef;
	return 3;
}

static long file_size(const char *name)
{
	char path[600];
	FILE *file;
	long size = -1;

	snprintf(path, sizeof(path), "%s/%s", folder, name);
	file = fopen(path, "rb");
	if (file) { fseek(file, 0, SEEK_END); size = ftell(file); fclose(file); }
	return size;
}
'''

# port/linux/include/stdio.h renames the file calls of the game's code; the probe's own stay the system's
GAME_FILE_CALLS = "".join("#define %s halo_linux_%s\n" % (name, name) for name in ("fopen", "remove", "rename"))
OWN_FILE_CALLS = "#undef fopen\n#undef remove\n#undef rename\n"

CASES = {
    # the record is whole in the file when failed_check returns, which is before the game stops
    "stop": r'''
	long before = file_size("failed_checks.jsonl");
	assert(before == -1);
	assert(failed_check("c:\\halo\\SOURCE\\ai\\actors.c", 1414, "index<swarm->unit_count", "swarm \"x\" is short\n") == TRUE);
	assert(file_size("failed_checks.jsonl") > 100);
	assert(errors == 1 && strstr(last_error, "noted in failed_checks.jsonl") && strncmp(last_error, "EXCEPTION", 9));
	/* a second failure of the same place in the same second is recorded too: each may be the run's last */
	engine = 1; connection = 1; ticking = 0;
	assert(failed_check("c:\\halo\\SOURCE\\ai\\actors.c", 1414, "index<swarm->unit_count", "again") == TRUE);
	map = ""; connection = 0;
	assert(failed_check("c:\\halo\\SOURCE\\interface\\hud.c", 20, "a == b", NULL) == TRUE);
	assert(failed_check("c:\\halo\\SOURCE\\interface\\hud.c", 21, "widget", "widget") == TRUE);
	assert(failed_check(NULL, 0, NULL, NULL) == TRUE);
''',
    # a check that fails while a record is being written stops as before, without a record or a hang
    "inside": r'''
	fail_inside = 1;
	assert(failed_check("c:\\halo\\SOURCE\\ai\\actors.c", 1414, "a", "outside") == TRUE);
	assert(stops_inside == TRUE);
	assert(failed_check("c:\\halo\\SOURCE\\ai\\actors.c", 1414, "a", "after") == TRUE);
''',
    # a data folder that cannot be written: the game stops all the same, and the log says the record is missing
    "unwritable": r'''
	folder = "/nonexistent/failed-check-probe";
	assert(failed_check("c:\\halo\\SOURCE\\ai\\actors.c", 1414, "a", "x") == TRUE);
	assert(errors == 1 && strstr(last_error, "could not be noted"));
''',
    # a journal grown past its size is set aside as the one older copy
    "large": r'''
	char path[600];
	FILE *file;
	int index;

	snprintf(path, sizeof(path), "%s/failed_checks.jsonl", folder);
	file = fopen(path, "wb");
	for (index = 0; index <= FAILED_CHECK_MAXIMUM_FILE_BYTES; index += 64)
		fprintf(file, "%063d\n", 0);
	fclose(file);
	snprintf(path, sizeof(path), "%s/failed_checks.old.jsonl", folder);
	file = fopen(path, "wb"); fputs("older\n", file); fclose(file);
	assert(failed_check("c:\\halo\\SOURCE\\ai\\actors.c", 1414, "a", "x") == TRUE);
	assert(file_size("failed_checks.old.jsonl") > FAILED_CHECK_MAXIMUM_FILE_BYTES);
	assert(file_size("failed_checks.jsonl") > 100 && file_size("failed_checks.jsonl") < FAILED_CHECK_RECORD_SIZE);
''',
    # the rules for a check the game carries on past (none does yet): one a minute a place, 64 a run, and a stop
    # record whatever came before
    "limits": r'''
	static struct failed_check_journal journal;
	int record, index, records = 0;
	char name[FAILED_CHECK_MAXIMUM_RECORDS + 8][16];

	assert(failed_check_note(&journal, "a.c", 1, 1000, 0, &record) == 1 && record);
	assert(failed_check_note(&journal, "a.c", 1, 1059, 0, &record) == 2 && !record);
	assert(failed_check_note(&journal, "a.c", 2, 1059, 0, &record) == 1 && record);
	assert(failed_check_note(&journal, "a.c", 1, 1060, 0, &record) == 3 && record);
	assert(failed_check_note(&journal, "a.c", 1, 1119, 0, &record) == 4 && !record);
	/* a clock set back does not silence a place */
	assert(failed_check_note(&journal, "a.c", 1, 500, 0, &record) == 5 && record);
	/* the same file under another pointer is the same place */
	strcpy(name[0], "a.c");
	assert(failed_check_note(&journal, name[0], 1, 501, 0, &record) == 6 && !record);
	assert(failed_check_note(&journal, "a.c", 1, 502, 1, &record) == 7 && record);

	memset(&journal, 0, sizeof(journal));
	for (index = 0; index < FAILED_CHECK_MAXIMUM_RECORDS + 8; index++)
	{
		snprintf(name[index], sizeof(name[index]), "f%d.c", index);
		failed_check_note(&journal, name[index], 7, 2000, 0, &record);
		records += record;
	}
	assert(records == FAILED_CHECK_MAXIMUM_RECORDS);
	assert(failed_check_note(&journal, name[0], 7, 9000, 0, &record) == 2 && !record);
	assert(failed_check_note(&journal, name[0], 7, 9000, 1, &record) == 3 && record);
''',
    # more places than the table holds: the rest share one count, and each of the first keeps its own
    "places": r'''
	static struct failed_check_journal journal;
	int record, index;

	for (index = 0; index < FAILED_CHECK_MAXIMUM_PLACES + 40; index++)
		assert(failed_check_note(&journal, "many.c", index, 0, 1, &record)
			== (unsigned long)(index < FAILED_CHECK_MAXIMUM_PLACES ? 1 : index - FAILED_CHECK_MAXIMUM_PLACES + 1) && record);
	assert(journal.place_count == FAILED_CHECK_MAXIMUM_PLACES);
	for (index = 0; index < FAILED_CHECK_MAXIMUM_PLACES; index++)
		assert(failed_check_note(&journal, "many.c", index, 0, 1, &record) == 2);
	assert(failed_check_note(&journal, "other.c", 3, 0, 1, &record) == 41);
	assert(failed_check_note(&journal, NULL, 3, 0, 1, &record) == 42);
''',
    # the longest record: every text at its limit and made of bytes that are escaped
    "longest": r'''
	static char text[FAILED_CHECK_RECORD_SIZE], long_text[1024];
	struct failed_check_record record;
	int index, length;

	memset(long_text, '\x01', sizeof(long_text) - 1);
	memset(&record, 0, sizeof(record));
	record.build = record.file = record.expression = record.check = record.shape = record.kind = record.map = record.game = record.role = long_text;
	record.time = 0x7fffffffffffffffLL; record.line = -2147483647L; record.tick = -2147483647L;
	record.count = 0xffffffffUL; record.call_count = FAILED_CHECK_MAXIMUM_CALLS + 5;
	for (index = 0; index < FAILED_CHECK_MAXIMUM_CALLS; index++) record.calls[index] = 0xffffffffUL;
	length = failed_check_record_format(text, sizeof(text), &record);
	assert(length == (int)strlen(text) && length < FAILED_CHECK_RECORD_SIZE - 16 && text[length - 1] == '\n');
	fputs(text, stdout);
''',
}


def build(work, case):
    if not cc.available():
        pytest.skip("clang is needed")
    include = work / "include"
    for name, text in HEADERS.items():
        (include / name).parent.mkdir(parents=True, exist_ok=True)
        (include / name).write_text(text)
    probe = work / ("journal_%s.c" % case)
    probe.write_text('#include "cseries.h"\n%s\n%s\n#include "%s"\n%s\nint main(int argc, char **argv)\n{\n\tassert(argc == 2);'
                      '\n\tfolder = argv[1];\n\t(void)file_size;\n\t{%s\t}\n\treturn 0;\n}\n' % (FAKES, GAME_FILE_CALLS, GAME / "failed_check.c", OWN_FILE_CALLS, CASES[case]))
    return cc.build([probe], output=work / ("journal_%s" % case), includes=[include, GAME], sanitize=True)


def run(tmp_path, case):
    folder = tmp_path / "data"
    folder.mkdir()
    result = subprocess.run([str(build(tmp_path, case)), str(folder)], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)
    assert result.returncode == 0, result.stderr
    journal = folder / "failed_checks.jsonl"
    return result.stdout, [json.loads(line) for line in journal.read_text().splitlines()] if journal.exists() else []


def test_a_stop_record_is_in_the_file_before_the_game_stops(tmp_path):
    _, records = run(tmp_path, "stop")
    assert len(records) == 5
    first, again, menu, pointer, nowhere = records
    assert first["time"] > 1_700_000_000
    del first["time"]
    assert first == {
        "build": "", "file": "c:\\halo\\SOURCE\\ai\\actors.c", "line": 1414, "expression": "index<swarm->unit_count",
        "check": 'swarm "x" is short\n', "shape": "range", "kind": "stop", "stopped": True, "count": 1, "map": "levels\\b30\\b30", "game": "campaign", "role": "host",
        "tick": 5121, "calls": ["0012ab34", "0012cd56", "deadbeef"]}
    assert (again["count"], again["game"], again["role"], again["tick"]) == (2, "multiplayer", "client", -1)
    # a check of a value in a folder whose kind is "continue" says so, and stops like the rest
    assert (menu["shape"], menu["kind"], menu["stopped"], menu["game"], menu["role"], menu["map"], menu["check"]) == (
        "value", "continue", True, "none", "local", "", "")
    assert (pointer["shape"], pointer["kind"], pointer["stopped"]) == ("pointer", "stop", True)
    assert (nowhere["file"], nowhere["expression"], nowhere["shape"], nowhere["kind"], nowhere["stopped"]) == (
        "", "", "unreachable", "stop", True)


def test_a_record_holds_only_the_fields_the_header_names(tmp_path):
    """the journal says what the game was doing, and nothing about the player or the device"""
    _, records = run(tmp_path, "stop")
    for record in records:
        assert sorted(record) == ["build", "calls", "check", "count", "expression", "file", "game", "kind", "line", "map",
                                  "role", "shape", "stopped", "tick", "time"]


def test_a_check_failing_while_a_record_is_written_stops_without_one(tmp_path):
    _, records = run(tmp_path, "inside")
    assert [record["check"] for record in records] == ["outside", "after"]
    # counted all the same
    assert [record["count"] for record in records] == [1, 2]


def test_the_game_stops_when_the_journal_cannot_be_written(tmp_path):
    assert run(tmp_path, "unwritable")[1] == []


def test_a_large_journal_is_set_aside_once(tmp_path):
    _, records = run(tmp_path, "large")
    assert len(records) == 1
    assert sorted(path.name for path in (tmp_path / "data").iterdir()) == ["failed_checks.jsonl",
                                                                          "failed_checks.old.jsonl"]


@pytest.mark.parametrize("case", ["limits", "places"])
def test_the_rules_for_which_failures_get_a_record(tmp_path, case):
    run(tmp_path, case)


def test_the_longest_record_is_one_whole_line(tmp_path):
    text, _ = run(tmp_path, "longest")
    assert text.count("\n") == 1
    record = json.loads(text)
    assert record["check"] == record["expression"] == "\x01" * 300 and len(record["calls"]) == 16 and record["tick"] == -2147483647


def test_no_game_code_gives_its_file_calls_the_data_folder():
    """the class of fault: a path built from platform_data_root() and handed to a file call that puts that folder before
    it again. The game's own code names its files d:\\name; no file of it needs both"""
    call = re.compile(r"\b(?:fopen|freopen|remove|rename|CreateFileA)\s*\(")
    both = [path.relative_to(ROOT).as_posix() for folder in ("port/linux/game", "source")
            for path in sorted((ROOT / folder).rglob("*.c"))
            for code in [source.mask(path.read_text(errors="replace"))]
            if re.search(r"\bplatform_data_root\s*\(\s*\)", code) and call.search(code)]
    assert both == []
