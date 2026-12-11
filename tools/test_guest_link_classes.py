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
from tools.test_linux_build_classes import CONFIG, DIRECTIVE, KEYWORDS, LITERAL, ROOT, blank_comments

GUEST_MACRO = re.compile(r"\bHALO_ILP32\b")
# `extern int f(int);` and `extern char const *g(void);`, not `exit OF((int))` (a K&R prototype macro) or a
# pointer to a function
EXTERN_FUNCTION = re.compile(r"^extern\s+[^;(){}=]*?\b(\w+)\s*\((?![(*])[^;{}]*\)\s*(?:__attribute__\s*\(\(.*\)\)\s*)?;$")
# a function head at file scope, bodies already emptied: `type name(params) {}` or K&R `name(a) int a; {}`
FUNCTION_HEAD = re.compile(r"\b(\w+)\s*\((?:[^(){};]|\([^(){};]*\))*\)(?:[^(){};]*;)*\s*\{")


def guest_branch(word, rest):
    """(this branch is compiled in the guest, its #else is): only a plain test of `HALO_ILP32` decides; any other
    condition counts as compiled both ways"""
    if not GUEST_MACRO.search(rest) or "||" in rest or "&&" in rest:
        return True, True
    negated = word == "ifndef" or bool(re.search(r"!\s*(?:defined\s*\(?\s*)?HALO_ILP32", rest))
    return not negated, negated


def guest_text(path):
    """the lines the guest compile keeps (`HALO_ILP32` taken as defined), comments blanked, strings emptied"""
    stack, kept = [], []
    for line in blank_comments(path.read_text(errors="replace")).splitlines():
        match = DIRECTIVE.match(line)
        if not match:
            kept.append(LITERAL.sub('""', line) if all(branch[0] for branch in stack) else "")
            continue
        kept.append("")
        word, rest = match.groups()
        if word in ("if", "ifdef", "ifndef"):
            stack.append(list(guest_branch(word, rest)))
        elif word == "elif" and stack:
            stack[-1] = list(guest_branch("if", rest))
        elif word == "else" and stack:
            stack[-1] = [stack[-1][1], True]
        elif word == "endif" and stack:
            stack.pop()
    return "\n".join(line for line in kept if not line.lstrip().startswith("#"))


def guest_sources():
    """the C files tools/ios_guest_build.py compiles besides musl: the game, the port's game units, the platform
    layer and the guest runtime"""
    sources = [ROOT / source for source in linux_build.game_sources(CONFIG)]
    for directory in (CONFIG["game_sources"], CONFIG["platform_sources"], "port/runtime/guest/runtime"):
        sources += sorted((ROOT / directory).glob("*.c"))
    return sources


def file_scope(text):
    """the text with every brace body emptied to `{}`, leaving file-scope declarations and function heads"""
    out, depth = [], 0
    for char in text:
        if char == "{":
            if depth == 0:
                out.append(char)
            depth += 1
        elif char == "}":
            depth = max(depth - 1, 0)
            if depth == 0:
                out.append(char)
        elif depth == 0:
            out.append(char)
    return "".join(out)


def external_definitions(text):
    """the names of the non-static functions this text defines"""
    scope = file_scope(text)
    names = set()
    for match in FUNCTION_HEAD.finditer(scope):
        head = scope[max(scope.rfind(";", 0, match.start()), scope.rfind("}", 0, match.start())) + 1:match.start()]
        if match.group(1) in KEYWORDS or re.search(r"\bstatic\b|=", head):
            continue
        names.add(match.group(1))
    return names


def extern_declarations(text):
    """the names in `extern` function declarations, at file scope or inside a function"""
    for match in re.finditer(r"(?<!\w)extern\b[^;{}]*;", text):
        found = EXTERN_FUNCTION.match(" ".join(match.group(0).split()))
        if found:
            yield found.group(1)


def host_imports():
    lines = (ROOT / "port/runtime/host_imports.list").read_text().splitlines()
    return {line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")}


def test_guest_defines_every_function_code_declares_extern():
    """an `extern` function declaration in a guest C unit with no definition the guest link compiles"""
    defined, declared = host_imports(), {}
    for path in guest_sources():
        text = guest_text(path)
        defined |= external_definitions(text)
        for name in extern_declarations(text):
            declared.setdefault(name, path.relative_to(ROOT))
    missing = sorted(f"{name} (declared in {where})" for name, where in declared.items() if name not in defined)
    assert not missing, "functions the guest declares extern but never defines:\n" + "\n".join(missing)
