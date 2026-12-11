"""Class test for the Apple guest link: a function game code declares with `extern` must have a definition the
guest link compiles.

The guest (`halo_guest.elf`, built with `HALO_ILP32` by tools/ios_guest_build.py) links with ld.lld, which rejects an
undefined symbol, but only the native Mac and iOS builds run that link. A squash dropped the definitions of
`halo_linux_mouse_scale` and `platform_mouse_unread` while `player_control.c` kept calling them under `HALO_ILP32`
through local `extern` declarations, so every compile passed and only the App Sandbox build failed. This test reads
the units the guest link compiles, evaluating `HALO_ILP32` as defined, and fails on an `extern` function declaration
that nothing in the guest defines (the host imports in port/runtime/host_imports.list count as defined).
"""

import re

from tools import linux_build
from tools.probekit import source
from tools.test_linux_build_classes import CONFIG, DIRECTIVE, LITERAL, ROOT, blank_comments

GUEST_MACRO = re.compile(r"\bHALO_ILP32\b")
# what follows the `extern` word in `extern int f(int);` and `extern char const *g(void);`, not `exit OF((int))` (a
# K&R prototype macro) or a pointer to a function
EXTERN_FUNCTION = re.compile(r"[^;(){}=]*?\b(\w+)\s*\((?![(*])[^;{}]*\)\s*(?:__attribute__\s*\(\(.*\)\)\s*)?$")


def guest_branch(word, rest, both_ways):
    """(this branch is compiled in the guest, its #else is): only a plain test of `HALO_ILP32` decides; any other
    condition counts as compiled both ways when `both_ways`, else as taking its first branch only"""
    if not GUEST_MACRO.search(rest) or "||" in rest or "&&" in rest:
        return True, both_ways
    negated = word == "ifndef" or bool(re.search(r"!\s*(?:defined\s*\(?\s*)?HALO_ILP32", rest))
    return not negated, negated


def guest_text(path, both_ways):
    """the lines the guest compile keeps (`HALO_ILP32` taken as defined), comments blanked, strings emptied.
    `both_ways` keeps both branches of any other condition: right for collecting declarations, but an `#if`/`#else`
    pair that each open the same brace would unbalance the file scope definitions are found in"""
    stack, kept = [], []
    for line in blank_comments(path.read_text(errors="replace")).splitlines():
        match = DIRECTIVE.match(line)
        if not match:
            kept.append(LITERAL.sub('""', line) if all(branch[0] for branch in stack) else "")
            continue
        kept.append("")
        word, rest = match.groups()
        if word in ("if", "ifdef", "ifndef"):
            stack.append(list(guest_branch(word, rest, both_ways)))
        elif word == "elif" and stack:
            stack[-1] = list(guest_branch("if", rest, both_ways))
        elif word == "else" and stack:
            stack[-1] = [stack[-1][1], True]
        elif word == "endif" and stack:
            stack.pop()
    return "\n".join(without_directives(kept))


def without_directives(lines):
    """the lines with each remaining preprocessor line (`#define`, `#include`) and its backslash continuations blanked:
    a multi-line macro body's braces would otherwise unbalance the file scope"""
    continued = False
    for line in lines:
        directive = continued or line.lstrip().startswith("#")
        continued = directive and line.rstrip().endswith("\\")
        yield "" if directive else line


def guest_sources():
    """the C files tools/ios_guest_build.py compiles besides musl: the game, the port's game units, the platform
    layer and the guest runtime"""
    sources = [ROOT / source for source in linux_build.game_sources(CONFIG)]
    for directory in (CONFIG["game_sources"], CONFIG["platform_sources"], "port/runtime/guest/runtime"):
        sources += sorted((ROOT / directory).glob("*.c"))
    return sources


def external_definitions(text):
    """the names of the non-static functions this text defines (`probekit.source.definitions` finds them)"""
    masked = source.mask(text)
    return {name for name, line_start, brace, _ in source.definitions(text, old_style=True)
            if "static" not in masked[line_start:brace].split()}


def declarations(text):
    """each statement or declaration the text ends with a semicolon, at file scope or inside a function, with its
    words joined by single spaces"""
    piece = []
    for char in source.mask(text):
        if char in ";{}":
            if char == ";":
                yield " ".join("".join(piece).split())
            piece = []
        else:
            piece.append(char)


def extern_declarations(text):
    """the names in `extern` function declarations, at file scope or inside a function"""
    for declaration in declarations(text):
        words = declaration.split(" ")
        # the word may follow the tail of the statement before (a `;` inside a macro call's parentheses)
        for at, word in enumerate(words):
            if word == "extern":
                found = EXTERN_FUNCTION.fullmatch(" ".join(words[at + 1:]))
                if found:
                    yield found.group(1)
                break


def host_imports():
    lines = (ROOT / "port/runtime/host_imports.list").read_text().splitlines()
    return {line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")}


def test_guest_defines_every_function_code_declares_extern():
    """an `extern` function declaration in a guest C unit with no definition the guest link compiles"""
    defined, declared = host_imports(), {}
    for path in guest_sources():
        defined |= external_definitions(guest_text(path, both_ways=False))
        for name in extern_declarations(guest_text(path, both_ways=True)):
            declared.setdefault(name, path.relative_to(ROOT))
    missing = sorted(f"{name} (declared in {where})" for name, where in declared.items() if name not in defined)
    assert not missing, "functions the guest declares extern but never defines:\n" + "\n".join(missing)
