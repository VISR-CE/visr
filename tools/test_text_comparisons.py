"""Nothing is decided by comparing the player's text (translatable text, issue 142).

A title, a row's name or a status is a word of the language the player reads: code that compares it stops working in
another language, or when the English is reworded. Pass a kind, an ID or a flag from the caller instead. The test
finds, in every shipped C, Objective-C and Swift file, a comparison with

- a string literal that is a text of the catalog (`port/assets/strings/en.toml`),
- a text looked up in the comparison (`player_text`, `player_text_wide`, `host_player_text`), or
- a local variable of the same function that such a lookup was assigned to, or that `player_text_copy` or a
  `player_text_fill` function wrote its text into.

`halo_code_text_find` is the one lookup by English text. It finds what to draw for a text, and falls back to that text.
"""

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import player_text  # noqa: E402
import test_hardcoded_text as hardcoded  # noqa: E402
from probekit import source  # noqa: E402

CATALOG = ROOT / 'port/assets/strings/en.toml'
COMPARISON = re.compile(
    r'\b(?P<call>strn?cmp|strn?casecmp|_?strn?icmp|_?wcsn?i?cmp|ustrn?i?cmp|memcmp|wmemcmp|'
    r'strstr|strcasestr|wcsstr|SDL_strn?(?:case)?cmp|SDL_str(?:case)?str|SDL_memcmp)\s*\(|'
    r'\b(?P<message>isEqualToString|isEqual|hasPrefix|hasSuffix|containsString|compare|caseInsensitiveCompare|'
    r'localizedCompare|localizedCaseInsensitiveCompare|rangeOfString)\s*:|'
    r'(?P<swift>[=!]=)\s*(?=")|\.(?P<swiftcall>hasPrefix|hasSuffix|contains)\s*\(')
LITERAL = re.compile(r'@?L?"((?:[^"\\\n]|\\.)*)"')
LOOKUP = re.compile(r'\b(?:player_text(?:_wide|_filled)?|host_player_text(?:_filled)?|halo_code_text_find)\s*\(')
ASSIGNED = re.compile(r'\b(\w+)\s*=(?!=)[^;=]*?\b(?:player_text(?:_wide|_filled)?|host_player_text(?:_filled)?|halo_code_text_find)\s*\(')
# The buffer is the first argument of each.
FILLED = re.compile(r'\b(?:player_text_copy|player_text_fill(?:_values)?(?:_wide)?)\s*\(\s*(\w+)\s*,')


def catalog_texts():
    """The catalog's texts with a letter in them, in one letter case (a title is drawn SERVER PORT and passed on as
    Server Port). "0" and "1" are values of settings wherever they are compared."""
    leaves = re.findall(r'^\S+ = "((?:[^"\\]|\\.)*)"$', CATALOG.read_text(encoding='utf-8'), re.MULTILINE)
    assert len(leaves) > 1000
    return {text.casefold() for text in map(player_text.unquote, leaves) if re.search('[A-Za-z]', text)}


def is_text(literal, texts):
    """One lower-case word (`"password"`, `"off"`) is a token of a file or a protocol, not a drawn text."""
    return literal.casefold() in texts and (literal != literal.lower() or ' ' in literal)


def operands(text, masked, match):
    """The compared operands: a call's arguments, or a message's receiver and argument."""
    opening, closing = '([', ')]'
    start = match.end()
    if match.group('swift'):
        return text[masked.rfind('\n', 0, start) + 1:masked.find('\n', start)]
    if match.group('message'):
        depth, start = 0, match.start()
        while start > 0:
            start -= 1
            if masked[start] in closing:
                depth += 1
            elif masked[start] in opening:
                if not depth:
                    break
                depth -= 1
    depth, end = 0, match.end()
    while end < len(masked):
        if masked[end] in opening:
            depth += 1
        elif masked[end] in closing:
            if not depth:
                break
            depth -= 1
        elif masked[end] in ';{' and not depth:
            break
        end += 1
    return text[start:end]


def comparisons(name, text, texts):
    """[(line, why, the compared operands)] of the comparisons with a text of the player's."""
    masked, found = source.mask(text), []
    scopes = None
    for match in COMPARISON.finditer(masked):
        compared = operands(text, masked, match)
        why = [body for body in LITERAL.findall(compared) if is_text(body, texts)]
        if LOOKUP.search(compared):
            why.append('a lookup')
        if not why:
            if scopes is None:
                looks_up = LOOKUP.search(masked) or FILLED.search(masked)
                scopes = [(start, end, {word for names in (ASSIGNED, FILLED) for word in names.findall(masked[start:end])})
                          for _, start, _, end in source.definitions(text, name)] if looks_up else []
            code = LITERAL.sub('""', compared)
            # Bytes at an offset into a text (`memcmp(name, text + 1, size)`) are a parser's, not the whole text.
            part = r'(?!\s*[+-])' if 'mem' in (match.group('call') or '') else ''
            for start, end, names in scopes:
                if start <= match.start() < end:
                    why += [f'{word} holds a lookup' for word in names if re.search(rf'\b{word}\b{part}', code)]
        if why:
            found.append((text.count('\n', 0, match.start()) + 1, ', '.join(why), ' '.join(compared.split())[:120]))
    return found


def test_a_comparison_with_the_players_text_is_reported():
    """The control: the comparisons this catalog had, and the ones that are not the player's text."""
    texts = catalog_texts()
    code = """int keyboard(const char *title) {
    return !strcmp(title, "Server Port");
}
BOOL status(NSString *text) {
    NSString *off = host_player_text(_text_cloud_off);
    show(off);
    return [text isEqualToString:off];
}
BOOL button(UIButton *button) {
    return ![button.configuration.title isEqual:host_player_text(_text_import_start_playing)];
}
int wide(const wchar_t *title) {
    return ustrcmp(title, L"Server Port") == 0;
}
int value(const char *text, const char *off) {
    log_line(player_text(_text_cloud_off));
    char *password = host_player_text(_text_cloud_off);
    return !strcmp(text, "1") || !strcmp(text, off) || !strcmp(text, "password"); /* strcmp(text, "Server Port") */
}
"""
    assert [line for line, _, _ in comparisons('probe.m', code, texts)] == [2, 7, 10, 13]
    assert [line for line, _, _ in comparisons('probe.swift', 'if title == "Server Port" { }\n', texts)] == [1]


@pytest.mark.parametrize('line', [
    'player_text_copy(shown, sizeof(shown), id, english); return !strcmp(title, shown);',
    'player_text_fill(shown, sizeof(shown), entry, value); return !strcmp(title, shown);',
    'player_text_fill_wide(shown, 80, entry, value); return !ustrcmp(title, shown);',
    'player_text_fill_values(shown, sizeof(shown), entry, values, 1); return !strcmp(title, shown);',
    'player_text_fill_values_wide(shown, 80, entry, values, 1); return !ustrcmp(title, shown);',
    'return !memcmp(title, "Server Port", 11);',
    'return strcasestr(title, "Server Port") != NULL;',
])
def test_a_text_written_into_a_buffer_is_the_players_too(line):
    """One control for each function that writes a text into a buffer, and for each comparison without a string type."""
    code = f'int same(char *title) {{\n    {line}\n}}\n'
    assert [number for number, _, _ in comparisons('probe.c', code, catalog_texts())] == [2]


def test_nothing_is_decided_by_the_players_text():
    texts = catalog_texts()
    found = [f'{name}:{line}: {why}: {compared}' for name, text in hardcoded.sources()
             for line, why, compared in comparisons(name, text, texts)]
    assert not found, '\n'.join(found)


if __name__ == '__main__':
    raise SystemExit(pytest.main([__file__, '--quiet']))
