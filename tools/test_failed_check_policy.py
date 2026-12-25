"""Every check in the game's source has exactly one kind (port/linux/game/failed_check_policy.h).

The class: what a failed check does is decided by the shape of its expression and by where it is, from one table of
shapes and folders and a short list of exceptions. A check in a folder the table does not name, an exception that
names a check that is not there, or a check of a pointer or an index taken for a check of a value would get a kind
nobody chose. The real header answers for every check found in source/, through a probe built from it.
"""
import re
import subprocess
from pathlib import Path

import pytest

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc

ROOT = Path(__file__).resolve().parents[1]
HEADER = ROOT / "port/linux/game/failed_check_policy.h"
KINDS = ("stop", "continue", "continue-and-mark")

SHAPES = ("unreachable", "pointer", "call", "range", "value")
STRING = r'"((?:[^"\\]|\\.)*)"'
# a check that names its own file and line: match_assert("c:\\halo\\SOURCE\\ai\\actors.c", 1414, expression, ...)
NAMED = re.compile(r'\b(match_d?assert|match_vassert|match_[vd]?halt)\(\s*' + STRING + r'\s*,\s*(0x[0-9a-fA-F]+|\d+)\s*([,)])', re.S)
# display_assert(text, file, line, fatal): no expression reaches the journal from one written out
DISPLAYED = re.compile(r'\b(display_assert)\(\s*(?:NULL|"(?:[^"\\]|\\.)*")\s*,\s*' + STRING + r'\s*,\s*(0x[0-9a-fA-F]+|\d+)()', re.S)
# a check that takes the compiler's file and line: assert(expression), vassert(expression, text), halt()
UNNAMED = re.compile(r'(?<![\w.>])(d?assert|vassert|v?halt|cseries_assert)\(')

PROBE = r'''
#include <stdio.h>
#include <string.h>
#include "failed_check_policy.h"

/* stdin: one check a line, "<line number>\t<file>\t<expression>", the expression "-" for none; stdout: its kind
from the tables (-1 for none), the kind the game uses, whether the game stops for it, the exception that chose it
(-1 for none), and its shape */
int main(void)
{
	static char text[8192];
	int kind;

	for (kind = 0; kind < NUMBER_OF_FAILED_CHECK_KINDS; kind++)
		printf("kind %d %s %d\n", kind, failed_check_kind_name((short)kind), failed_check_stops((short)kind));
	for (kind = 0; kind < NUMBER_OF_FAILED_CHECK_SHAPES; kind++)
		printf("shape %d %s %d\n", kind, failed_check_shape_name((short)kind), failed_check_shape_takes_folder_kind[kind]);
	for (kind = 0; kind < FAILED_CHECK_NUMBER_OF_FOLDERS; kind++)
		printf("folder %d %s\n", failed_check_folders[kind].kind, failed_check_folders[kind].folder);
	for (kind = 0; kind < FAILED_CHECK_NUMBER_OF_EXCEPTIONS; kind++)
		printf("exception %ld %d %s\n", failed_check_exceptions[kind].line, failed_check_exceptions[kind].kind,
			failed_check_exceptions[kind].file);
	while (fgets(text, sizeof(text), stdin))
	{
		char *file = strchr(text, '\t');
		char *expression = file ? strchr(file + 1, '\t') : NULL;
		long line;

		text[strcspn(text, "\n")] = 0;
		if (!expression || sscanf(text, "%ld", &line) != 1)
			return 2;
		*file++ = 0;
		*expression++ = 0;
		if (!strcmp(expression, "-"))
			expression = NULL;
		printf("check %d %d %d %d %d\n", failed_check_listed_kind(file, line, expression),
			failed_check_kind(file, line, expression), failed_check_stops(failed_check_kind(file, line, expression)),
			failed_check_exception_index(file, line), failed_check_shape(expression));
	}
	return 0;
}
'''


def unescaped(literal):
    """a C string literal's text, for the escapes these paths use"""
    return literal.replace("\\\\", "\\")


def argument(text, start):
    """the macro argument of `text` that starts at `start`, as the compiler writes it out for #expression (spaces
    run together), or None where there is none"""
    depth, index, quote = 0, start, None
    while index < len(text):
        character = text[index]
        if quote:
            if character == "\\":
                index += 1
            elif character == quote:
                quote = None
        elif character in "\"'":
            quote = character
        elif character in "([{":
            depth += 1
        elif character in ")]}":
            if depth == 0:
                break
            depth -= 1
        elif character == "," and depth == 0:
            break
        index += 1
    return " ".join(text[start:index].split()) or None


def checks_in(root):
    """every check under `root` as (file as the check gives it, line as the check gives it, where it is, its
    expression or None for a halt)"""
    found = []
    for path in sorted(root.rglob("*")):
        if path.suffix not in (".c", ".h"):
            continue
        text = path.read_text(errors="replace")
        where = path.relative_to(root.parent).as_posix()
        for pattern in (NAMED, DISPLAYED):
            for match in pattern.finditer(text):
                asserts = "assert" in match.group(1) and match.group(1) != "display_assert"
                assert not asserts or match.group(4) == ",", (where, match.group(0))
                found.append((unescaped(match.group(2)), int(match.group(3), 0), where,
                              argument(text, match.end()) if asserts else None))
        for match in UNNAMED.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            if text.splitlines()[line - 1].lstrip().startswith("#define"):
                continue
            found.append((where, line, where, argument(text, match.end()) if "assert" in match.group(1) else None))
    return found


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    if not cc.available():
        pytest.skip("clang is needed")
    work = tmp_path_factory.mktemp("failed_check_policy")
    source = work / "policy_probe.c"
    source.write_text(PROBE)
    return cc.build([source], output=work / "policy_probe", includes=[HEADER.parent])


def answers(probe, checks):
    """the probe's answers for `checks`: (kinds, folders, exceptions, one (listed, kind, stops, exception) a check)"""
    result = subprocess.run([str(probe)], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS, input="".join(
        "%d\t%s\t%s\n" % (line, file, "-" if expression is None else expression)
        for file, line, _, expression in checks))
    assert result.returncode == 0, result.stderr
    kinds, folders, exceptions, rows = {}, [], [], []
    for row in result.stdout.splitlines():
        what, _, rest = row.partition(" ")
        if what == "kind":
            index, name, stops = rest.split(" ")
            kinds[int(index)] = (name, int(stops))
        elif what == "shape":
            index, name, takes = rest.split(" ")
            assert SHAPES[int(index)] == name
            assert int(takes) == (name == "value"), "only a check of a value takes its folder's kind"
        elif what == "folder":
            folders.append(rest.split(" ", 1)[1])
        elif what == "exception":
            line, kind, file = rest.split(" ", 2)
            exceptions.append((file, int(line), int(kind)))
        else:
            rows.append(tuple(int(value) for value in rest.split(" ")))
    assert len(rows) == len(checks)
    return kinds, folders, exceptions, rows


def without_a_kind(checks, rows):
    """the checks whose folder the tables do not name, but for those whose file has no folder at all"""
    return sorted({(file, where) for (file, _, where, _), row in zip(checks, rows)
                   if row[0] == -1 and ("\\" in file or "/" in file)})


def check(file, line=1, expression="a == b"):
    """a check made up for a test, of a value unless the test says otherwise"""
    return (file, line, "", expression)


@pytest.fixture(scope="module")
def source_checks():
    return checks_in(ROOT / "source")


def test_the_search_finds_the_game_s_checks(source_checks):
    # about 4,900 when this was written; a search that finds few has stopped matching, and proves nothing
    assert len(source_checks) > 4000
    assert any((file, line) == ("c:\\halo\\SOURCE\\ai\\actors.c", 1414) and expression
               for file, line, _, expression in source_checks)
    # a line written in hexadecimal is read whole
    assert any(line == 0x206 and file.endswith("collision_bsp.c") for file, line, _, _ in source_checks)
    # every assertion has an expression, and only a halt has none
    assert sum(expression is None for _, _, _, expression in source_checks) < 120


def test_every_check_has_one_kind(probe, source_checks):
    kinds, _, _, rows = answers(probe, source_checks)
    assert [kinds[index][0] for index in sorted(kinds)] == list(KINDS)
    assert without_a_kind(source_checks, rows) == []
    assert all(kind in kinds and 0 <= shape < len(SHAPES) for _, kind, _, _, shape in rows)


def test_a_check_in_a_folder_without_a_kind_is_found(probe):
    """the control for the test above: a folder nobody listed"""
    added = [check("c:\\halo\\SOURCE\\vehicles\\tank.c", 12), check("source/vehicles/tank.c", 40)]
    _, _, _, rows = answers(probe, added)
    assert len(without_a_kind(added, rows)) == 2
    # and the game stops for it
    assert [row[1] for row in rows] == [0, 0]


def test_a_check_outside_the_game_s_folders_stops(probe):
    outside = [check("game_state.c", 77), check("port/linux/game/map_share.c", 10), check("", 0),
               check("/build/port/linux/src/ai/thing.c", 5)]
    _, _, _, rows = answers(probe, outside)
    assert [row[:2] for row in rows] == [(-1, 0)] * 4


def test_a_path_names_its_folder_however_it_is_written(probe):
    same = [check("c:\\halo\\SOURCE\\ai\\actors.c"), check("C:\\HALO\\source\\AI\\ACTORS.C"),
            check("c:\\halo\\source\\ai\\actors.h"), check("source/ai/actors.c"),
            check("/somewhere/source/ai/actors.c"), check("..\\ai\\actors.h"),
            check("c:\\halo\\SOURCE\\rasterizer\\xbox\\rasterizer_xbox.c"), check("..\\bitmaps\\bitmaps_inlines.h")]
    _, _, _, rows = answers(probe, same)
    assert [KINDS[row[0]] for row in rows] == ["continue-and-mark"] * 6 + ["continue"] * 2


SHAPE_EXAMPLES = {
    "unreachable": [None, "", "FALSE", "0", '!"unreachable"', '!"what key is this?"', "( FALSE )", "false"],
    "pointer": ["widget", "group->shader", "dest && src", "!state->busy", "a || b", "table[index].name", "(long)x",
                "globals.initialized", "TRUE"],
    "call": ["valid_real(x)", "bitmap_verify(bitmap)", "TEST_FLAG(flags, _bit)", "widget && is_spinner (widget)",
             "!valid_polygon(points, count)"],
    "range": ["index>=0 && index<count", "depth < 32", "x<=MAXIMUM && valid_real(x)", "a > b", "count >= 0",
              "string_length(name) < 32", 'x < 3 && "a > b is text"'],
    "value": ["a == b", "index != NONE", "!(size&3)", "flags & mask", "width == 1 << bits", "count - 1", "a ? b : c",
              "x == sizeof(y)", '"a < b" == text', "x != '<'", "size % 4 == 0", "!((long)base_address&3)", "*pointer"],
}


def test_the_shape_of_an_expression_comes_from_its_operators(probe):
    made = [check("c:\\halo\\SOURCE\\ai\\actors.c", 1, expression)
            for shape in SHAPES for expression in SHAPE_EXAMPLES[shape]]
    wanted = [shape for shape in SHAPES for _ in SHAPE_EXAMPLES[shape]]
    _, _, _, rows = answers(probe, made)
    assert [(expression, SHAPES[row[4]]) for (_, _, _, expression), row in zip(made, rows)] == [
        (expression, shape) for (_, _, _, expression), shape in zip(made, wanted)]
    # and only the checks of a value take the folder's kind
    assert [KINDS[row[0]] for row in rows] == [
        "continue-and-mark" if shape == "value" else "stop" for shape in wanted]


def test_a_check_of_a_pointer_an_index_or_an_unreachable_place_stops_in_every_folder(probe, source_checks):
    """the class: carrying on past one of these reads through NULL, goes outside an array, or runs code that was
    never written to run"""
    _, _, _, rows = answers(probe, source_checks)
    counts = {}
    for (file, line, where, expression), (listed, kind, _, exception, shape) in zip(source_checks, rows):
        counts[SHAPES[shape]] = counts.get(SHAPES[shape], 0) + 1
        if SHAPES[shape] != "value" and exception == -1:
            assert kind == 0, (file, line, expression)
        if expression is None:
            assert SHAPES[shape] == "unreachable"
    # every shape is found in numbers, so none of the rules is vacuous (in all of source/ when this was written:
    # see the test's output with --verbose)
    assert all(counts.get(shape, 0) >= 100 for shape in SHAPES), counts


# checks that reading has shown to guard a write, each of which must stop whatever the tables become
GUARDS_A_WRITE = [
    ("draw_string.c", 495), ("draw_string.c", 496), ("bitmap_drawing.c", 481), ("bitmap_drawing.c", 484),
    ("bitmap_drawing.c", 487), ("unicode.c", 97), ("unicode.c", 134), ("unicode.c", 311), ("glow.c", 1079),
    ("actors.c", 1414), ("actors.c", 1436),
]


def test_the_checks_known_to_guard_a_write_stop(probe, source_checks):
    _, _, _, rows = answers(probe, source_checks)
    kinds, pushes, stacks = {}, 0, 0
    for (file, line, _, expression), row in zip(source_checks, rows):
        name = file.replace("\\", "/").rsplit("/", 1)[-1].lower()
        kinds.setdefault((name, line), set()).add(row[1])
        # the push onto the 32 collision users, in every file that has one, and the BSP's plane stack
        if expression and "global_current_collision_user_depth" in expression:
            pushes += 1
            assert row[1] == 0, (file, line)
        if expression and "stack_depth" in expression and name == "collision_bsp.c":
            stacks += 1
            assert row[1] == 0, (file, line)
    assert pushes >= 34 and stacks >= 3
    assert {place: kinds.get(place) for place in GUARDS_A_WRITE} == {place: {0} for place in GUARDS_A_WRITE}


def test_every_folder_in_the_table_holds_a_check_and_is_there_once(probe, source_checks):
    _, folders, _, _ = answers(probe, [])
    assert len(set(folders)) == len(folders)
    assert folders == [folder.lower() for folder in folders]
    used = set()
    for file, _, _, _ in source_checks:
        parts = file.replace("\\", "/").lower().split("/")[:-1]
        if "source" in parts[:-1]:
            used.add(parts[parts.index("source") + 1])
        else:
            used.update(part for part in parts[:1] if part not in ("..", "."))
            used.update(part for part in parts[1:2] if parts[0] in ("..", "."))
    assert sorted(set(folders) - used) == []


def test_every_exception_names_a_check_that_exists_and_changes_its_kind(probe, source_checks):
    """an exception names one check by file and line, or with line 0 every check in a file"""
    _, _, exceptions, _ = answers(probe, [])
    assert len({(file, line) for file, line, _ in exceptions}) == len(exceptions)
    for index, (file, line, kind) in enumerate(exceptions):
        covered = [(given, given_line, "", expression) for given, given_line, _, expression in source_checks
                   if given.replace("\\", "/").rsplit("/", 1)[-1].lower() == file and line in (0, given_line)]
        assert covered, "%s #%d is not a check in source/" % (file, line)
        _, _, _, rows = answers(probe, covered)
        assert all((row[0], row[3]) == (kind, index) for row in rows)
        # the kinds their shapes and folders give them, asked under another line of a file like theirs
        twins = [(given.replace(file, "x_" + file).replace(file.upper(), "x_" + file), given_line, "", expression)
                 for given, given_line, _, expression in covered]
        _, _, _, rows = answers(probe, twins)
        assert all(row[3] == -1 for row in rows)
        assert any(row[0] != kind for row in rows), "%s #%d: every check has that kind without it" % (file, line)


def test_an_exception_naming_no_check_is_found(source_checks):
    """the control for the test above"""
    named = {(file.replace("\\", "/").rsplit("/", 1)[-1].lower(), line) for file, line, _, _ in source_checks}
    assert ("actors.c", 1414) in named
    assert ("actors.c", 1415) not in named
    assert ("no_such_file.c", 1414) not in named


def test_every_kind_stops_the_game_in_this_build(probe, source_checks):
    """nothing carries on past a failed check yet: the kinds are written to the journal and change nothing"""
    kinds, _, _, rows = answers(probe, source_checks)
    assert [stops for _, stops in kinds.values()] == [1] * len(KINDS)
    assert all(row[2] == 1 for row in rows)
    # the tables are not "stop" throughout, so the test above is about the policy and not the tables
    assert {row[0] for row in rows} >= {0, 1, 2}
