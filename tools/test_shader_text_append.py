#!/usr/bin/env python3
"""Shader text is code, never a printf format.

`xgpu_text_append` is vsnprintf-based, so a '%' in GLSL or MSL passed as its format (the modulo operator, as in
`light_face % 3`) is read as a conversion: the text is corrupted or cut short and the shader fails to compile. Every
call must pass a format made only of string literals (and `#name` stringify pieces inside macros), with exactly as many
conversions as arguments; a block with no arguments goes through `xgpu_text_append_code`, which copies it as is.
The same holds for `snprintf` in those files, whose output becomes shader text: its format is a literal too.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from probekit import source as probe_source  # noqa: E402

SOURCE_SUFFIXES = {".c", ".h", ".m", ".mm", ".cc", ".cpp"}
# every port source that writes shader text: any file that calls the appender, wherever it lives
GENERATORS = sorted(path for path in (ROOT / "port").rglob("*")
                    if path.suffix in SOURCE_SUFFIXES and path.is_file()
                    and "xgpu_text_append" in path.read_text(errors="replace"))
CONVERSION = re.compile(r"%(%|[-+ #0]*(\*|\d+)?(\.(\*|\d+))?(hh|h|ll|l|z|j|t|L)?([diouxXeEfFgGaAcspn]))")


def arguments(text: str, masked: str, opening: int) -> tuple[list[str], int]:
    """The call's top-level arguments, split on commas outside parentheses and literals, and the closing index."""
    depth, start, parts, index = 0, opening + 1, [], opening + 1
    while True:
        character = masked[index]
        if character in "([{":
            depth += 1
        elif character in ")]}":
            if depth == 0:
                parts.append(text[start:index].strip())
                return parts, index
            depth -= 1
        elif character == "," and depth == 0:
            parts.append(text[start:index].strip())
            start = index + 1
        index += 1


def literal_format(argument: str) -> str | None:
    """The format's text when it is string literals and `#name` pieces only, else None."""
    pieces, rest = [], argument
    while rest:
        rest = rest.lstrip()
        if not rest:
            break
        if rest[0] == '"':
            end = 1
            while rest[end] != '"':
                end += 2 if rest[end] == "\\" else 1
            pieces.append(rest[1:end])
            rest = rest[end + 1:]
            continue
        stringify = re.match(r"#\s*[A-Za-z_]\w*", rest)
        if not stringify:
            return None
        pieces.append("NAME")
        rest = rest[stringify.end():]
    return "".join(pieces) if pieces else None


def problems_in(text: str, where: str) -> list[str]:
    masked = probe_source.mask(text)
    found = []
    for match in re.finditer(r"\b(xgpu_text_append|snprintf)\s*\(", masked):
        if masked[:match.start()].rstrip().endswith(("void", "*")):
            continue
        appender = match.group(1) == "xgpu_text_append"
        at = 1 if appender else 2
        line = text.count("\n", 0, match.start()) + 1
        parts, _ = arguments(text, masked, match.end() - 1)
        if len(parts) <= at:
            continue
        form = literal_format(parts[at])
        if form is None:
            found.append(f"{where}:{line}: {match.group(1)} format is not a literal: {parts[at][:60]}")
            continue
        extra = parts[at + 1:]
        if not extra:
            if appender:
                found.append(f"{where}:{line}: no arguments, use xgpu_text_append_code")
            elif "%" in form:
                found.append(f"{where}:{line}: '%' in an snprintf format with no arguments")
            continue
        stripped = CONVERSION.sub("", form)
        if "%" in stripped:
            found.append(f"{where}:{line}: '%' that is not a conversion (shader code in the format?)")
            continue
        wanted = sum(1 + m.group(0).count("*") for m in CONVERSION.finditer(form) if m.group(1) != "%")
        if wanted != len(extra):
            found.append(f"{where}:{line}: {wanted} conversions for {len(extra)} arguments")
    return found


def test_generators_pass_literal_formats():
    problems = []
    for path in GENERATORS:
        problems += problems_in(probe_source.read(path), str(path.relative_to(ROOT)))
    assert not problems, "\n".join(problems)


def test_generators_are_covered():
    names = {path.name for path in GENERATORS}
    assert {"nv2a_psh.c", "nv2a_msl.c", "nv2a_vsh.c"} <= names


def test_catches_shader_code_as_format():
    shader = 'xgpu_text_append(text, "\\tint face = light_face % 3;\\n");\n'
    assert any("'%'" in p or "no arguments" in p for p in problems_in(shader, "mutant"))
    modulo = 'xgpu_text_append(text, "\\tint face = light_face % 3 + %d;\\n", base);\n'
    assert any("'%'" in p or "conversions" in p for p in problems_in(modulo, "mutant"))
    block = "static const char block[] = \"x % 3\";\nxgpu_text_append(text, block);\n"
    assert any("not a literal" in p for p in problems_in(block, "mutant"))
    chosen = 'xgpu_text_append(text, flag ? "a%d" : "b%d", stage);\n'
    assert any("not a literal" in p for p in problems_in(chosen, "mutant"))
    count = 'xgpu_text_append(text, "%s %s", one);\n'
    assert any("conversions" in p for p in problems_in(count, "mutant"))
    mapped = 'snprintf(mapped, sizeof(mapped), mapping, name);\n'
    assert any("not a literal" in p for p in problems_in(mapped, "mutant"))
    printed = 'snprintf(out, size, "%s %d", name);\n'
    assert any("conversions" in p for p in problems_in(printed, "mutant"))


def test_accepts_literal_formats():
    good = ('xgpu_text_append(text, "\\tt%d = %s;\\n", stage, value);\n'
            'xgpu_text_append(text, "uniform " #glsl_type " " #name "[%d];\\n", (int)(count));\n'
            'xgpu_text_append(text, "100%% %s", word);\n'
            'xgpu_text_append_code(text, "\\tint face = light_face % 3;\\n");\n'
            'snprintf(out, size, "(%s * 2.0)", name);\n'
            'snprintf(name, sizeof(name), "xT%d", stage);\n')
    assert problems_in(good, "good") == []


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "--quiet"]))
