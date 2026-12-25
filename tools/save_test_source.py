"""What the save-file tests need to find the game's C source and build a probe from it: a function's or a struct's
text by name, the names a function calls, and one `cc` call. (This release line has no shared probe tooling; the
main line's tests use its `probekit` for the same.)"""
from pathlib import Path
import re
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
_NAME = r"[A-Za-z_]\w*"


def _closing(text, opening, pair="{}"):
    depth, index = 1, opening + 1
    while depth:
        depth += (text[index] == pair[0]) - (text[index] == pair[1])
        index += 1
    return index


def _definition(text, match):
    """(start, end) when the match, a name and its opening parenthesis at the start of a line, begins a function's
    definition (a body follows its parameters); None for a prototype or a call."""
    after = _closing(text, match.end() - 1, "()")
    body = re.compile(r"\s*\{").match(text, after)
    return (match.start(), _closing(text, body.end() - 1)) if body else None


def definitions(text, where="the text"):
    """(name, start, end) of every function defined at the top level of a C text"""
    found = []
    for match in re.finditer(r"(?m)^(?:" + _NAME + r"[\w \t\*]*?[ \t\*])?(" + _NAME + r")[ \t]*\(", text):
        span = _definition(text, match)
        if span and not any(start <= span[0] < end for _, start, end in found):
            found.append((match.group(1), *span))
    return found


def function_in(text, name, where="the text"):
    for found, start, end in definitions(text):
        if found == name:
            return text[start:end]
    raise LookupError(f"{where} defines no function {name}")


def defined_in(text, name):
    return any(found == name for found, _, _ in definitions(text))


def _uncommented(text):
    return re.sub(r'"(?:[^"\\\n]|\\.)*"|/\*.*?\*/|//[^\n]*', lambda m: m[0] if m[0][0] == '"' else " ", text, flags=re.S)


def body_in(text, name, where="the text"):
    """A function's text from its opening brace on"""
    found = function_in(text, name, where)
    return found[found.index("{"):]


def body(path, name):
    return body_in(Path(path).read_text(), name, str(path))


def assert_reaches(path, name, needle, depth=0):
    """The function itself, comments aside, has the needle in it (no search of the functions it calls here)."""
    assert depth == 0
    assert needle in _uncommented(body(path, name)), f"{needle!r} is not in {name} in {path}"


def calls_in_order(text, *calls):
    text, position = _uncommented(text), 0
    for call in calls:
        found = text.find(call, position)
        if found == -1:
            return False
        position = found + len(call)
    return True


def called_names(text):
    return re.findall(r"\b(" + _NAME + r")\s*\(", _uncommented(text))


def structure_in(text, name, where="the text"):
    match = re.search(r"(?m)^struct " + re.escape(name) + r"\s*\{", text)
    if not match:
        raise LookupError(f"{where} defines no struct {name}")
    return text[match.start():_closing(text, match.end() - 1)]


def mutated(text, before, after):
    assert text.count(before) == 1, f"{before!r} is in the text {text.count(before)} times"
    return text.replace(before, after)


def available():
    return shutil.which("cc") is not None


def build(sources, output, includes=(), defines=(), relaxed=(), libs=(), compiler="cc", options=()):
    command = [compiler, "-std=gnu11", "-Wall", "-Werror", *(f"-Wno-{name}" for name in relaxed),
               *options, *(f"-D{define}" for define in defines), *(f"-I{include}" for include in includes),
               *map(str, sources), "-o", str(output), *(f"-l{lib}" for lib in libs), "-lm"]
    result = subprocess.run(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if result.returncode:
        raise RuntimeError(f"probe {output} did not build: {' '.join(command)}\n" + result.stdout[:6000])
    return Path(output)
