"""A guard for a condition must not sit behind an assertion of that condition.

Bug class: the port adds tolerant handling for bad data (a map's index out of
range, a full pool, an empty block) right after the game's own assertion of the
same condition. The Apple builds are not built with `HALO_RELEASE`, so there a
failed assertion ends the game (`match_assert` in `source/cseries/cseries.h`)
and the guard below it never runs: the handling protects only the Linux and
Windows release builds. The guard goes first; the assertion, if kept, follows
it and can no longer fail.

The test reads every C source file. For each fatal assertion it looks at the
next few statements for an `if` that tests the asserted expression, one of its
`&&` terms, or the opposite of one, and reports the pair.
"""
from pathlib import Path
import re

from probekit import source as probe_source

ROOT = Path(__file__).resolve().parents[1]

ASSERT = re.compile(r"\b(match_hs_assert|match_vassert|match_assert|cseries_match_assert|cseries_assert|vassert|assert)\s*\(")
# which argument holds the asserted expression
EXPRESSION_ARGUMENT = {
    "match_assert": 2,
    "match_vassert": 2,
    "match_hs_assert": 3,
    "cseries_match_assert": 2,
    "cseries_assert": 0,
    "assert": 0,
    "vassert": 0,
}
# how many statements' worth of lines after an assertion a guard may follow
WINDOW_LINES = 8
OPPOSITE = {"<": ">=", ">=": "<", ">": "<=", "<=": ">", "==": "!=", "!=": "=="}
# (file, tested term) of the pairs left as they are, each with its reason
ACCESSOR = ("a general accessor: making every bad tag or block index non-fatal is the failed-check policy, "
            "which is not decided")
LEFT_ON_PURPOSE = {
    ("source/cache/cache_files.c", "absolute_index<0"): ACCESSOR,  # cache_get_tag_instance
    ("source/cache/cache_files.c", "!tag_instance->base_address"): ACCESSOR,  # tag_get
    ("source/tag_files/tag_groups.c", "!block->address"): ACCESSOR,  # tag_block_get_element_with_size
}
COMPARISON = re.compile(r"^(.*?)(<=|>=|==|!=|<|>)(.*)$")
VALID_INDEX = re.compile(r"^(!?)VALID_INDEX\((.*),([^,]*)\)$")


def strip_comments(text):
    """Comments and string contents blanked, line structure kept."""
    def blank(match):
        return re.sub(r"[^\n]", " ", match.group(0))

    text = re.sub(r"/\*.*?\*/", blank, text, flags=re.S)
    text = re.sub(r"//[^\n]*", blank, text)
    text = re.sub(r'"(?:\\.|[^"\\\n])*"', lambda m: '"' + " " * (len(m.group(0)) - 2) + '"', text)
    return re.sub(r"'(?:\\.|[^'\\\n])'", lambda m: "'" + "x" * (len(m.group(0)) - 2) + "'", text)


def closing_parenthesis(text, opening):
    depth = 0
    for index in range(opening, len(text)):
        if text[index] == "(":
            depth += 1
        elif text[index] == ")":
            depth -= 1
            if depth == 0:
                return index
    return -1


def split_top_level(expression, separator):
    parts, depth, start, index = [], 0, 0, 0
    while index < len(expression):
        character = expression[index]
        if character in "([":
            depth += 1
        elif character in ")]":
            depth -= 1
        elif depth == 0 and expression.startswith(separator, index):
            parts.append(expression[start:index])
            index += len(separator)
            start = index
            continue
        index += 1
    parts.append(expression[start:])
    return parts


def normalize(expression):
    expression = re.sub(r"\s+", "", expression)
    while expression.startswith("(") and closing_parenthesis(expression, 0) == len(expression) - 1:
        expression = expression[1:-1]
    return expression


def terms(expression):
    """The expression, its `&&` terms, and a VALID_INDEX term's two bounds."""
    found = set()
    for term in [expression] + split_top_level(normalize(expression), "&&"):
        term = normalize(term)
        if not term:
            continue
        found.add(term)
        match = VALID_INDEX.match(term)
        if match and not match.group(1):
            found.add(normalize(match.group(2)) + ">=0")
            found.add(normalize(match.group(2)) + "<" + normalize(match.group(3)))
    return found


def opposites(term):
    """Ways the source writes 'not term'."""
    term = normalize(term)
    found = {"!" + term, "!(" + term + ")"}
    if term.startswith("!"):
        found.add(normalize(term[1:]))
    match = COMPARISON.match(term.replace("->", "\x00\x00"))
    if match and "&&" not in term and "||" not in term:
        left, operator, right = (part.replace("\x00\x00", "->") for part in match.groups())
        found.add(left + OPPOSITE[operator] + right)
        if operator == "!=" and right in ("NULL", "0"):
            found.add("!" + left)
        if operator == "==" and right in ("NULL", "0"):
            found.add(left)
    else:
        found.add(term + "==NULL")
    match = VALID_INDEX.match(term)
    if match:
        index, count = normalize(match.group(2)), normalize(match.group(3))
        if match.group(1):
            found.update({index + ">=0", index + "<" + count})
        else:
            found.update({index + "<0", index + ">=" + count})
    return found


def guard_tests(condition):
    """What an `if` condition tests: itself, its `&&` terms and its `||` terms."""
    condition = normalize(condition)
    found = {condition}
    for separator in ("&&", "||"):
        for term in split_top_level(condition, separator):
            found.add(normalize(term))
            # `!VALID_INDEX(i, n)` also stands for `i<0` and `i>=n`, `VALID_INDEX(i, n)` for `i>=0` and `i<n`
            match = VALID_INDEX.match(normalize(term))
            if match:
                index, count = normalize(match.group(2)), normalize(match.group(3))
                if match.group(1):
                    found.update({index + "<0", index + ">=" + count})
                else:
                    found.update({index + ">=0", index + "<" + count})
    found.discard("")
    return found


def changes_operand(statements, term):
    """Whether the statements between the assertion and the guard write a value the term reads."""
    statements = re.sub(r"\s+", "", statements)
    statements = re.sub(r"\((\*?[\w.\[\]>-]+)\)", r"\1", statements)
    match = COMPARISON.match(term.replace("->", "\x00\x00"))
    operands = [part.replace("\x00\x00", "->") for part in (match.group(1), match.group(3))] if match else [term]
    for operand in operands:
        operand = operand.lstrip("!(").rstrip(")")
        if not re.match(r"[A-Za-z_*]", operand):
            continue
        name = re.escape(operand)
        if re.search(r"(?<![\w.>])" + name + r"(=[^=]|\+\+|--|[-+*/|&^%]=|<<=|>>=)", statements) or \
                re.search(r"(\+\+|--|&)" + name + r"(?![\w.\[])", statements):
            return True
    return False


def dead_guards(text):
    """(assertion line, tested term) for each guard behind an assertion of the same condition."""
    text = strip_comments(text)
    pairs = []
    for match in ASSERT.finditer(text):
        line_start = text.rfind("\n", 0, match.start()) + 1
        if text[line_start:match.start()].lstrip().startswith("#"):
            continue
        # an assertion that is the whole body of an `if` or `else` holds only there
        before = text[:match.start()].rstrip()
        if before.endswith(")") or before.endswith("else"):
            continue
        opening = match.end() - 1
        closing = closing_parenthesis(text, opening)
        if closing < 0:
            continue
        arguments = split_top_level(text[opening + 1:closing], ",")
        position = EXPRESSION_ARGUMENT[match.group(1)]
        if len(arguments) <= position:
            continue
        asserted = terms(arguments[position])
        refuted = set()
        for term in asserted:
            refuted |= opposites(term)
        # the statements that follow, up to the next assertion or the end of the enclosing block
        rest = text[closing + 1:]
        following = ASSERT.search(rest)
        if following:
            rest = rest[:following.start()]
        rest = rest[:probe_source.block_end(rest)]
        # a preprocessor line ends the statements (the next macro's body is not this one's)
        directive = re.search(r"^[ \t]*#", rest, flags=re.M)
        if directive:
            rest = rest[:directive.start()]
        lines = [line for line in rest.split("\n") if line.strip()][:WINDOW_LINES]
        window = "\n".join(lines)
        for guard in re.finditer(r"\bif\s*\(", window):
            guard_closing = closing_parenthesis(window, guard.end() - 1)
            if guard_closing < 0:
                continue
            tested = guard_tests(window[guard.end():guard_closing])
            hit = sorted(tested & refuted)
            # a test of the asserted condition itself is its guard only when it tests all of it
            conjuncts = {normalize(term) for term in split_top_level(normalize(arguments[position]), "&&")}
            if not hit and (normalize(arguments[position]) in tested or conjuncts <= tested):
                hit = sorted(tested & asserted)
            if hit and not changes_operand(window[:guard.start()], hit[0]):
                assertion_line = text.count("\n", 0, match.start()) + 1
                pairs.append((assertion_line, hit[0]))
                break
    return pairs


def source_files():
    """The game's and the port's own sources (third-party code and host tests use the C library's assert)."""
    for folder in ("source", "port"):
        for pattern in ("*.c", "*.m"):
            for path in sorted((ROOT / folder).rglob(pattern)):
                parts = path.relative_to(ROOT).parts
                if "third_party" not in parts and "tests" not in parts:
                    yield path


def test_detector_finds_a_guard_behind_its_assertion():
    text = """
    void f(short type)
    {
        match_assert("f.c", 1, type>=0 && type<NUMBER_OF_TYPES);
        /* port: a map's type */
        if (!VALID_INDEX(type, NUMBER_OF_TYPES))
            return;
        table[type]++;
    }
    """
    assert [pair[1] for pair in dead_guards(text)] == ["type<0"]


def test_detector_finds_the_other_spellings():
    for text in (
        'vassert(particle, "the pool is full"); if (!particle) break;',
        "match_assert(\"f.c\", 2, count<=8);\nif (count>8) count = 8;",
        "assert(group && group->bitmaps.count>0);\nif (group->bitmaps.count<=0) return;",
        "match_vassert(\"f.c\", 3, index<count || count<LIMIT, csprintf(temporary, \"%d\", LIMIT));\n"
        "if (index<count || count<LIMIT) { use(index); }",
        "assert(pointer!=NULL);\nif (!pointer) return;",
    ):
        assert dead_guards(text), text


def test_detector_passes_a_guard_ahead_of_its_assertion():
    for text in (
        "if (!VALID_INDEX(type, NUMBER_OF_TYPES)) return;\nmatch_assert(\"f.c\", 1, type>=0 && type<NUMBER_OF_TYPES);",
        "assert(count<=8);\nif (other>8) other = 8;",
        "assert(a);\n}\nif (!a) return;",
        "assert(a);\nassert(b);\nif (!c) return;",
        "assert(handle==NULL);\nhandle = open_device();\nif (handle==NULL) return;",
        "assert(index>=0 && index<array->count);\narray->count--;\nif (index<array->count) move(index);",
        "assert(widget && widget->child && widget->list);\nif (index!=NONE && widget->child) show(widget);",
        "if (blur)\n\tassert(!mask);\nif (mask) use(mask);",
        "assert(index>=0 && index<*count);\n(*count)--;\nif (index<*count) move(index);",
    ):
        assert not dead_guards(text), text


def findings():
    found = {}
    for path in source_files():
        for assertion_line, term in dead_guards(path.read_text(errors="replace")):
            found.setdefault(str(path.relative_to(ROOT)), []).append((assertion_line, term))
    return found


def test_pairs_left_on_purpose_are_still_there():
    """An entry leaves LEFT_ON_PURPOSE with the change that fixes its pair, and each has a reason."""
    found = {(name, term) for name, pairs in findings().items() for _, term in pairs}
    assert sorted(set(LEFT_ON_PURPOSE) - found) == []
    assert all(LEFT_ON_PURPOSE.values())


def test_no_guard_sits_behind_an_assertion_of_its_condition():
    found = []
    for name, pairs in sorted(findings().items()):
        for assertion_line, term in pairs:
            if (name, term) not in LEFT_ON_PURPOSE:
                found.append(f"{name}:{assertion_line}: asserts `{term}` (or its opposite) ahead of the guard that "
                             f"handles it")
    assert not found, "\n".join(found)
