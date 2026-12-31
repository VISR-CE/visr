#!/usr/bin/env python3
"""tools/probekit/source.py: finding production source by name, on fixture C and Objective-C text."""
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from probekit import source

C = r'''/* present_frame() is described here; a { in a comment does not count */
#define LOOP(x) for (;;) { x }
static int helper(int value);

static int helper(int value)
{
	const char *text = "{ not a brace }";
	char brace = '}';
	return value + 1;
}

// wrapped(void) { in a line comment }
int present_frame(int value)
{
	return helper(value) + present_inner(value);
}

static int present_inner(int value)
{
	if (value)
		return deep(value);
	return 0;
}

static int deep(int value)
{
	return value * 2;
}

void annotated(void) API_AVAILABLE(ios(16.0), visionos(1.0))
{
	first();
	second();
}

__attribute__((unused)) static int attributed(void)
{
	return 1;
}

API_AVAILABLE(ios(26.0)) static void finish(void)
{
	attributed();
}

#if PLATFORM_A
static int variant(void)
{
	return 1; /* a */
}
#else
static int variant(void)
{
	return 2; /* b */
}
#endif

static int uses_variant(void)
{
	/* was: retired(); */
	return variant() + attributed();
}

struct pair {
	struct { int a; } inner;
	int b;
};

/*
int commented_out(void)
{
	return 0;
}
*/
'''

OBJC = '''@implementation Thing
- (void)drawFrame:(int)frame withScale:(float)scale {
    [self other];
}
- (void)drawFrame:(int)frame {
    [self single];
}
+ (instancetype)shared {
    return nil;
}
@end
'''


def test_a_function_is_found_by_name_with_braces_in_strings_and_comments():
    text = source.function_in(C, 'helper')
    assert text.startswith('static int helper(int value)\n{') and text.endswith('return value + 1;\n}')
    assert source.body_in(C, 'helper').startswith('\tconst char *text') and source.body_in(C, 'helper').endswith('+ 1;')


def test_annotations_between_signature_and_body_are_skipped():
    assert source.function_in(C, 'annotated').startswith('void annotated(void) API_AVAILABLE')


def test_prototypes_comments_and_macros_are_not_definitions():
    names = [name for name, *_ in source.definitions(C)]
    assert names == ['helper', 'present_frame', 'present_inner', 'deep', 'annotated', 'attributed', 'finish',
                     'variant', 'variant', 'uses_variant']
    assert source.defined_in(C, 'helper') and not source.defined_in(C, 'commented_out')


OLD_STYLE = '''
int deflate_init(strm, level)
    z_stream *strm;
    int level;
{
    return level;
}
int prototype(int value);
static int not_a_definition(value) int value; int other = 1; {
'''


def test_old_style_definitions_are_found_only_when_asked_for():
    assert [name for name, *_ in source.definitions(OLD_STYLE)] == []
    names = [name for name, *_ in source.definitions(OLD_STYLE, old_style=True)]
    assert names == ['deflate_init']


def test_a_missing_name_says_renamed_wrapped_or_split_with_the_closest_names():
    with pytest.raises(LookupError, match='renamed, wrapped or split') as failure:
        source.function_in(C, 'present_frames', 'port/x.c')
    assert '`present_frame`' in str(failure.value) and 'port/x.c' in str(failure.value)


def test_objective_c_methods_are_found_by_their_first_selector_part():
    assert source.function_in(OBJC, 'drawFrame:withScale:').startswith('- (void)drawFrame:(int)frame withScale')
    assert '[self single]' in source.function_in(OBJC, 'drawFrame:')
    with pytest.raises(LookupError, match='defined 2 times'):
        source.function_in(OBJC, 'drawFrame')
    assert source.body_in(OBJC, 'shared').strip() == 'return nil;'


def test_reach_follows_same_file_calls_so_a_wrap_keeps_a_wiring_test_green():
    reached = source.reach_in(C, 'present_frame')
    assert list(reached) == ['present_frame', 'helper', 'present_inner', 'deep']
    assert any('value * 2' in body for body in reached.values())
    assert list(source.reach_in(C, 'present_frame', depth=1)) == ['present_frame', 'helper', 'present_inner']
    wrapped = C.replace('int present_frame(int value)\n{\n\treturn helper(value) + present_inner(value);\n}',
                        'int present_frame(int value)\n{\n\treturn present_frame_inner(value);\n}\n\n'
                        'static int present_frame_inner(int value)\n{\n\treturn helper(value) + present_inner(value);\n}')
    assert any('present_inner(value)' in body for body in source.reach_in(wrapped, 'present_frame').values())


def test_calls_in_order_within_one_body():
    body = source.body_in(C, 'annotated')
    assert source.calls_in_order(body, 'first();', 'second();')
    assert not source.calls_in_order(body, 'second();', 'first();')
    assert not source.calls_in_order(body, 'first();', 'third();')


def test_structure_takes_nested_braces_through_the_semicolon():
    assert source.structure_in(C, 'pair').endswith('int b;\n};')
    with pytest.raises(LookupError, match='renamed, wrapped or split'):
        source.structure_in(C, 'pairs')


def test_region_markers_and_files_outside_port_are_refused(tmp_path):
    text = 'a\n/* probe-region: setup */\nint x;\n/* probe-region-end: setup */\nb\n'
    assert source.region_in(text, 'setup') == '\nint x;\n'
    with pytest.raises(LookupError):
        source.region_in(text, 'other')
    with pytest.raises(ValueError, match='only in files under port/'):
        source.region('source/main/main.c', 'setup')


def test_mutating_applies_one_substitution_to_every_helper_and_restores_it(tmp_path):
    path = tmp_path / 'fixture.c'
    path.write_text(C, encoding='latin-1')
    original = source.read(path)
    name = 'helper'
    before = source.function(path, name)
    with source.mutating(path, before, before + '\n/* mutated */') as text:
        assert '/* mutated */' in text and '/* mutated */' in source.read(path)
    assert source.read(path) == original
    with pytest.raises(LookupError, match='no longer applies'):
        source.mutated(original, 'text that is not there', 'x')


def test_a_leading_attribute_on_the_same_line_does_not_hide_a_definition():
    assert source.body_in(C, 'attributed').strip() == 'return 1;'
    assert source.body_in(C, 'finish').strip() == 'attributed();'


def test_a_name_defined_twice_needs_which_and_reach_takes_every_variant():
    with pytest.raises(LookupError, match=r'defined 2 times in the text \(lines \d+, \d+'):
        source.function_in(C, 'variant')
    assert '/* b */' in source.function_in(C, 'variant', which='return 2;')
    assert '/* a */' in source.function_in(C, 'variant', which=0)
    with pytest.raises(LookupError, match='contain'):
        source.function_in(C, 'variant', which='return')
    reached = source.reach_in(C, 'uses_variant')
    assert 'return 1;' in reached['variant'] and 'return 2;' in reached['variant']
    assert list(reached) == ['uses_variant', 'variant', 'attributed']


def test_reach_and_call_order_ignore_comments_but_keep_strings():
    assert not any('retired();' in text for text in source.reach_in(C, 'uses_variant').values())
    assert any('{ not a brace }' in text for text in source.reach_in(C, 'helper').values())
    assert not source.calls_in_order('/* second(); */ first(); second_();', 'second();')
    assert source.calls_in_order('first("x;"); second();', 'first("x;");', 'second();')


def test_assert_reaches_names_the_functions_it_searched(tmp_path, monkeypatch):
    path = tmp_path / 'x.c'
    path.write_text(C)
    source.assert_reaches(path, 'uses_variant', 'return 2;')
    with pytest.raises(AssertionError, match='searched: uses_variant, variant, attributed'):
        source.assert_reaches(path, 'uses_variant', 'retired();')


def test_unbalanced_braces_name_the_file():
    with pytest.raises(LookupError, match='port/odd.c has unbalanced braces'):
        source.function_in('int f(void)\n{\n#if A\n{\n#endif\n', 'f', 'port/odd.c')
    with pytest.raises(LookupError, match='port/odd.h has unbalanced braces'):
        source.structure_in('struct pair {\n#if A\n{\n#endif\n', 'pair', 'port/odd.h')


SPAN = r'''#define SLOTS 4
/* a #define SLOTS in a comment is not the macro */
static short shifts[SLOTS];

static short first_slot(void)
{
	return shifts[0];
}

static short last_slot(void)
{
	return shifts[SLOTS - 1];
}

static void after(void) { }
'''


def test_span_runs_from_a_macro_or_function_through_a_function_with_what_lies_between():
    text = source.span_in(SPAN, 'SLOTS', 'last_slot')
    assert text.startswith('#define SLOTS 4\n') and 'static short shifts[SLOTS];' in text
    assert text.endswith('return shifts[SLOTS - 1];\n}') and 'after' not in text
    assert source.span_in(SPAN, 'first_slot', 'last_slot').startswith('static short first_slot(void)')


def test_span_names_what_is_gone_or_out_of_order():
    with pytest.raises(LookupError, match=r'no function `last_slots` to bound a span: it may have been renamed, '
                                          r'wrapped or split\. Closest names: `last_slot`'):
        source.span_in(SPAN, 'SLOTS', 'last_slots')
    with pytest.raises(LookupError, match=r'no `#define SLOT` and no function `SLOT`.*Closest names: `SLOTS`'):
        source.span_in(SPAN, 'SLOT', 'last_slot')
    with pytest.raises(LookupError, match='comes before'):
        source.span_in(SPAN, 'last_slot', 'first_slot')
    with pytest.raises(LookupError, match=r'#defined 2 times in the text \(lines 1, 16\)'):
        source.span_in(SPAN + '#define SLOTS 5\n', 'SLOTS', 'last_slot')
    twice = SPAN + '#if A\nstatic short last_slot(void)\n{\n\treturn 0;\n}\n#endif\n'
    with pytest.raises(LookupError, match=r'defined 2 times in the text \(lines 10, 17: #if variants\?\).*defined once'):
        source.span_in(twice, 'SLOTS', 'last_slot')


ENUMS = r'''/* enum { _in_a_comment }; */
enum kind
{
	_kind_first = 0,
	_kind_second,
	NUMBER_OF_KINDS
};
typedef enum { _flag_a = 1 << 0, _flag_b = 1 << 1 } flags;
static void f(int misfired)
{
	if (!misfired)
	{
		const char *text = "{";
		g();
	}
	// if (!misfired) in a comment does not count
}
'''


def test_enumeration_finds_the_enum_holding_a_member_through_its_semicolon():
    assert source.enumeration_in(ENUMS, '_kind_second').startswith('enum kind\n{')
    assert source.enumeration_in(ENUMS, 'NUMBER_OF_KINDS').endswith('NUMBER_OF_KINDS\n};')
    assert source.enumeration_in(ENUMS, '_flag_b') == 'enum { _flag_a = 1 << 0, _flag_b = 1 << 1 } flags;'
    with pytest.raises(LookupError, match='`_in_a_comment` is in no enum'):
        source.enumeration_in(ENUMS, '_in_a_comment')
    with pytest.raises(LookupError, match=r'is in 2 enums \(lines 2, 18\)'):
        source.enumeration_in(ENUMS + 'enum other { _kind_second };\n', '_kind_second')


def test_static_variables_and_structures_are_found_with_their_types():
    text = """/* static long commented[4]; */
struct plain
{
	long unit_index;
};
static struct tagged { struct plain inner; } table[4];
static struct { long time; } unnamed;
static struct plain rows[2][3] = { 0 };
static long counts[8];
static long function(void) { static long inside; return inside; }
"""
    assert {name: re.sub(r"\s+", " ", body) for name, body in source.structures_in(text).items()} == {
        "plain": "{ long unit_index; }", "tagged": "{ struct plain inner; }"}
    assert source.static_variables_in(text) == [
        ("table", "[4]", "tagged", "{ struct plain inner; }"), ("unnamed", "", "", "{ long time; }"),
        ("rows", "[2][3] ", "plain", ""), ("counts", "[8]", "", ""), ("inside", "", "", "")]
    assert source.members_in("{ long a_index, b_indices[4]; short c; struct { long d; } e; }", "long") == [
        "a_index", "b_indices", "d"]


def test_file_scope_pointers_are_the_ones_outside_any_brace():
    text = """
static struct plain *held;
struct plain * shared = NULL;
static struct plain *rows[4], other, *last;
static struct plain *listed[2] = { 0 };
/* static struct plain *commented; */
static struct other *different;
static struct plain value;
struct plain *function(struct plain *argument) { static struct plain *inside; return inside; }
struct keeper {
\tstruct plain *member;
};
"""
    assert source.file_scope_pointers_in(text, "plain") == [
        ("held", ""), ("shared", ""), ("rows", "[4]"), ("last", ""), ("listed", "[2]")]


def test_block_takes_the_one_brace_block_after_a_marker():
    text = source.block_in(ENUMS, 'if (!misfired)')
    assert text.startswith('if (!misfired)\n\t{') and text.endswith('g();\n\t}')
    with pytest.raises(LookupError, match='2 copies'):
        source.block_in(ENUMS + 'if (!misfired) { }\n', 'if (!misfired)')
    with pytest.raises(LookupError, match='0 copies'):
        source.block_in(ENUMS, 'if (misfired)')
    assert source.block_in(ENUMS, '{\n\t\tconst char').startswith('{\n\t\tconst char') and \
        source.block_in(ENUMS, '{\n\t\tconst char').endswith('g();\n\t}')


CONSTANTS = '''
#define CAPACITY 64
#define SECONDS 60.0  /* a comment */
#define ALIAS CAPACITY
// #define COMMENTED 3
enum { _first = 0x10, _second = ALIAS, _third };
const char *text = "_quoted = 9,";
'''


def test_constant_reads_the_value_an_enumerator_or_define_sets():
    assert source.constant_in(CONSTANTS, 'CAPACITY') == '64'
    assert source.constant_in(CONSTANTS, 'ALIAS') == 'CAPACITY'
    assert source.constant_in(CONSTANTS, 'SECONDS') == '60.0'
    assert source.constant_in(CONSTANTS, '_first') == '0x10'
    assert source.constant_in(CONSTANTS, '_second') == 'ALIAS'
    for hidden in ('COMMENTED', '_quoted', '_third'):
        with pytest.raises(LookupError, match=f'`{hidden}` is not set'):
            source.constant_in(CONSTANTS, hidden)
    with pytest.raises(LookupError, match='2 different values'):
        source.constant_in(CONSTANTS + '#define CAPACITY 65\n', 'CAPACITY')


DECLARATIONS = '''
typedef float real;
typedef unsigned int texture_id, buffer_id;
// typedef int commented;
#define FLAG(b) (1 << (b))
#define LONG_MACRO(a) \\
	((a) + 1)
union point2d
{
	short n[2];
	struct { short x, y; };
};
'''


def test_macro_typedef_and_union_by_name():
    assert source.macro_in(DECLARATIONS, 'FLAG') == '#define FLAG(b) (1 << (b))'
    assert source.macro_in(DECLARATIONS, 'LONG_MACRO').endswith('((a) + 1)')
    assert source.typedef_in(DECLARATIONS, 'real') == 'typedef float real;'
    assert source.typedef_in(DECLARATIONS, 'buffer_id') == 'typedef unsigned int texture_id, buffer_id;'
    assert source.structure_in(DECLARATIONS, 'point2d', kind='union').endswith('};')
    with pytest.raises(LookupError, match='no one-line typedef declares `commented`'):
        source.typedef_in(DECLARATIONS, 'commented')
    with pytest.raises(LookupError, match='defined 2 times'):
        source.macro_in(DECLARATIONS + '#define FLAG(b) 0\n', 'FLAG')


def test_a_probe_program_that_lacks_a_callee_fails_by_name():
    # present_frame calls helper and present_inner: a program that defines only helper lacks present_inner
    program = "static int helper(int value) { return value; }\nint present_frame(int value) { return helper(value); }\n"
    assert source.unextracted_callees(C, program, ["present_frame"]) == {"present_frame": ["present_inner"]}
    with pytest.raises(AssertionError, match="`present_frame` calls `present_inner`"):
        source.assert_extraction_closed(C, program, ["present_frame"])
    whole = program + "static int present_inner(int value) { return value; }\n"
    source.assert_extraction_closed(C, whole, ["present_frame"])
    # a callee outside the file (a system call) is not the probe's to define
    assert source.unextracted_callees("int f(void) { return printf(\"x\"); }\n", "", ["f"]) == {}


def test_scanning_every_function_of_a_file_masks_the_whole_file_once(tmp_path):
    """`reach` masks the whole file for each function it is asked about; without a cache a scan of every function is quadratic in the file size."""
    count = 20
    path = tmp_path / "scan.c"
    path.write_text("".join(f"static void f{index}(void)\n{{\n\tg{index}();\n}}\n\n" for index in range(count)))
    names = [name for name, *_ in source.definitions(source.read(path), "scan.c")]
    assert len(names) == count
    source.mask.cache_clear()
    for name in names:
        source.reach_contains(path, name, "nothing", depth=0)
    # One miss per function body plus the whole file (at most twice: with and without strings).
    assert source.mask.cache_info().misses <= count + 2


def test_a_file_cut_into_included_parts_reads_as_one_text(tmp_path):
    """The class: a test that reads a source file by path fails, or passes on nothing, once part of the file moves
    into an included part. `read` and `text` put each `NAME_part.inc` back where its `#include` line is."""
    (tmp_path / "backend.m").write_text('#include "host.h"\nstatic int first;\n#include "backend_draws.inc"\n'
                                        '  #include "backend_frames.inc"\n#include "backend_missing.inc"\n'
                                        '#include "other_part.inc"\nstatic int last;\n')
    (tmp_path / "backend_draws.inc").write_text("static int draw(void)\n{\n\treturn 1;\n}\n")
    (tmp_path / "backend_frames.inc").write_text("static int frame(void)\n{\n\treturn draw();\n}")
    (tmp_path / "other_part.inc").write_text("static int other;\n")
    whole = ('#include "host.h"\nstatic int first;\nstatic int draw(void)\n{\n\treturn 1;\n}\n'
             'static int frame(void)\n{\n\treturn draw();\n}\n#include "backend_missing.inc"\n'
             '#include "other_part.inc"\nstatic int last;\n')
    path = tmp_path / "backend.m"
    assert source.text(path) == whole and source.read(path) == whole
    assert source.parts(path) == [path.resolve(), (tmp_path / "backend_draws.inc").resolve(),
                                  (tmp_path / "backend_frames.inc").resolve()]
    # the includes that were left as they are can be asked for
    assert source.parts_passed_over(path) == ["backend_missing.inc", "other_part.inc"]
    (tmp_path / "noted.m").write_text('#include "noted_draws.inc" /* the draws */\n#include "parts/noted_frames.inc"\n'
                                      '#include "noted_states.inc"\n')
    for name in ("noted_draws.inc", "noted_states.inc"):
        (tmp_path / name).write_text("static int kept;\n")
    assert source.parts_passed_over(tmp_path / "noted.m") == ["noted_draws.inc", "parts/noted_frames.inc"]
    # every helper that takes a path sees the parts
    assert source.function(path, "frame").startswith("static int frame(void)")
    assert source.reach_contains(path, "frame", "return 1;", depth=1)
    # and a file with no parts reads as it is
    assert source.text(tmp_path / "other_part.inc") == "static int other;\n"


def test_no_test_reads_the_metal_backend_around_the_helper():
    """`port/ios/host/gpu_metal.m` is to be cut into `gpu_metal_*.inc` parts. A test that reads it with
    `Path.read_text()` or `open()` would then see only what stayed behind; `probekit.source.text` (or any helper that
    takes the path) gives the whole. Tests that walk the host folder's files themselves are listed in FOLDER_WALKS:
    they need `*.inc` added to what they walk when the first part is cut, and the list may only shrink."""
    direct = re.compile(r"""gpu_metal\.m["']\s*\)?\s*\.read_text\(|open\([^)\n]*gpu_metal\.m""")
    named = re.compile(r"""^(\w+)\s*=\s*(?:ROOT|HOST)\s*/\s*["'][\w/]*gpu_metal\.m["']""", re.M)
    offenders = []
    for path in sorted((source.ROOT / "tools").rglob("*.py")):
        if path.name == Path(__file__).name:
            continue
        text = path.read_text(errors="replace")
        if direct.search(text):
            offenders.append(path.name)
        for name in named.findall(text):
            if re.search(rf"\b{name}\.read_text\(", text):
                offenders.append(f"{path.name} ({name}.read_text())")
    assert not offenders, f"read gpu_metal.m through probekit.source.text: {offenders}"


def test_every_part_the_metal_backend_includes_is_put_in_place():
    """The class: a part cut out of `gpu_metal.m` under a name or an include line that `source.parts` passes over
    (not `gpu_metal_*.inc`, in another folder, a comment after the name) leaves every test reading the file without
    that part's text, and they pass on what is left."""
    backend = "port/ios/host/gpu_metal.m"
    assert source.parts_passed_over(backend) == [], "name each part gpu_metal_<part>.inc, on an include line of its own"
    for part in source.parts(backend)[1:]:
        assert source.parts_passed_over(part) == [], f"{part.name} includes a part of its own: parts are one level"


# tests that read every file of port/ios/host (or a list of names in it) on their own; none reads `.inc` files yet
FOLDER_WALKS = ("test_external_screen_boolean.py", "test_level_stencil_seam.py", "test_metal_compile_calls.py",
                "test_metal_gpu_families.py", "test_render_replay.py", "test_stereo_camera_wiring.py")


def test_the_folder_walks_still_exist():
    for name in FOLDER_WALKS:
        assert (source.ROOT / "tools" / name).is_file(), f"{name} is gone: take it off FOLDER_WALKS"


def test_a_git_failure_carries_what_git_said(tmp_path, monkeypatch):
    # bug class: a captured command fails and the test shows only its exit status
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    monkeypatch.delenv("GIT_DIR", raising=False)
    with pytest.raises(RuntimeError, match="not a git repository"):
        source.tracked(root=tmp_path)


def test_tracked_paths_can_be_limited_to_patterns():
    assert source.tracked("tools/probekit/source.py") == ["tools/probekit/source.py"]
    assert "tools/probekit/source.py" in source.tracked()


# test_render_replay.py also runs in a copy without Git, where it lists nothing; test_map_share_send.py has not moved yet
OWN_LISTING = {"test_render_replay.py", "test_map_share_send.py"}


def test_tests_list_tracked_files_through_the_helper():
    call = re.compile(r"[\"']ls-files[\"']")
    own = {path.name for path in (source.ROOT / "tools").glob("test_*.py") if call.search(path.read_text())}
    assert own <= OWN_LISTING, f"use probekit.source.tracked(): {sorted(own - OWN_LISTING)}"
