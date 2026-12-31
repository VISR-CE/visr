"""Text the player reads belongs in the string catalog, not in code (translatable text, issue 142).

The menu files' text has catalog IDs (`tools/menu_catalog.py`, `port/assets/strings/en.toml`). Text that code builds
at run time has none: a translation, and the `en-XA` pseudo-locale, cannot reach it. This test finds that text by two
rules and holds it to the list in `tools/hardcoded_text_allowed.txt`, which may only shrink:

- every wide string literal (`L"..."`) with a word in it, in any shipped C file: the game draws wide strings;
- every Objective-C, Swift or C string literal that reads as a phrase (it starts with a capital letter and holds
  two words, or is all capitals) in the files that put text on screen (`SCREEN_FILES`, and every Objective-C or
  Swift file of the Apple hosts), outside a call that only writes the log.

A new string fails the test. Give it a catalog ID instead: add it to `port/assets/strings/code.toml`
(`tools/player_text.py`), or to the screen's menu file through its generator. A string that left the code fails it too, until its line leaves the list:

    python3 tools/test_hardcoded_text.py --write

rewrites the list from the code, and refuses to when that would add a line. `config.toml`'s comments
(`port/linux/src/port_config.c`) and developer overlays stay English and are not looked at.
"""

import collections
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = ROOT / 'tools/hardcoded_text_allowed.txt'
FOLDERS = ('port/linux', 'port/ios/host', 'port/macos', 'port/runtime', 'port/windows',
           'source/interface', 'source/networking', 'source/game', 'source/cache')
NOT_SHIPPED = ('/tests/', '/third_party/', 'port/runtime/guest/libc/')
SUFFIXES = {'.c', '.h', '.m', '.mm', '.swift'}
# C files that put text on screen beside the menus: notices, the import and benchmark screens, the updater
SCREEN_FILES = {
    'port/linux/game/menu_functions.c', 'port/linux/game/coop_spectate.c', 'port/linux/game/network_away.c',
    'port/linux/game/map_share.c', 'port/linux/game/custom_edition_maps.c', 'port/linux/include/halo_network_content.h',
    'port/linux/include/halo_network_join_wire.h', 'port/linux/src/halo_internet.h', 'port/linux/src/xiso.c',
    'port/runtime/xiso.c', 'port/linux/src/updater.c', 'port/ios/host/host_benchmark_progress.h',
    'port/ios/host/host_join_link.c',
}
# Apple host files whose phrases are GPU labels, SQL, errors for the log and a developer overlay (`debug.frame_counter`),
# not text for players
NOT_SCREENS = {'port/ios/host/gpu_metal.m', 'port/ios/host/host_shader_upload.m', 'port/ios/host/host_frame_counter.m'}
# The generated tables of the catalog's own English (tools/code_text.py, tools/player_text.py): the only places in code
# where such text may stand.
CATALOG_HEADERS = {'port/linux/include/halo_code_text.h', 'port/linux/include/halo_player_text_list.h'}
LOG_CALL = re.compile(r'\b(?:NSLog|os_log\w*|host_logf?|host_fatal_text|host_theater_log|printf|fprintf|fputs|perror|'
                      r'\w*_log\w*|log_\w+|error|vassert|assert\w*|NSAssert\w*|strcmp|strncmp|strstr|getenv|'
                      r'config_\w+|isEqualToString|objectForKey|stringForKey|setObject|forKey|valueForKey|'
                      r'NSClassFromString|NSSelectorFromString|dispatch_queue_create|imageNamed|systemImageNamed|'
                      r'_Static_assert|static_assert)\b')
# Calls that put their text in a box on screen, from any file: host_fatal's own text, the first argument of
# host_fatal_text (what follows it is the log's), and the engine's refusal boxes
SHOWN_CALL = re.compile(r'\bhost_fatal\s*\(|\bhost_fatal_text\s*\([^,]*$|\bplatform_show_message\s*\(|\bSDL_ShowSimpleMessageBox\s*\(')
# An Apple view's caption, a button of an alert and what VoiceOver reads, one word of which is text too ("Done")
CAPTION = re.compile(r'(?:\b(?:actionWithTitle|alertControllerWithTitle|addButtonWithTitle|initWithTitle|itemWithTitle|setTitle|'
                     r'insertItemWithTitle|addItemWithTitle|message|setAccessibilityLabel|setAccessibilityHint|setAccessibilityValue)\s*:\s*|'
                     r'\.(?:title|text|placeholder|prompt|messageText|informativeText|stringValue|placeholderString|toolTip|'
                     r'accessibilityLabel|accessibilityHint|accessibilityValue)\s*=[^=]*|'
                     r'\b(?:Label|Text|Button|Toggle|Alert|Link|TextField|navigationTitle|accessibilityLabel|accessibilityHint|'
                     r'accessibilityValue|alert)\s*\(\s*)@?$')
# Why a disc image was refused, in both xiso.c: a name may come first ("%s is missing.")
REFUSAL = re.compile(r'\bfail\s*\(')
REFUSAL_FILES = {'port/linux/src/xiso.c', 'port/runtime/xiso.c'}
# The Mac host's copy of that developer overlay, in a file that has text for players too
DEVELOPER_TEXT = {('port/macos/host_macos_services.m', '%@ | %s\\n%.1f FPS | frame avg %.2f / max %.2f ms\\nCPU %@ / GPU %@ (async)')}
VALUE_NAME = re.compile(r'\bPLAYER_TEXT_[A-Z]+\s*\(\s*$')  # the {name} a value stands in for
PRINTF = re.compile(r'%[-+ #0]*[0-9.*]*[hljztL]*[A-Za-z@]')
WORD = re.compile(r"[A-Za-z]{2,}")
TOKEN = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*')  # a button's or an action's name ("right-trigger")


def literals(text):
    """Every string literal as (line, prefix, body, the statement's text before it), comments left out."""
    found = []
    index, length, line = 0, len(text), 1
    statement = 0
    while index < length:
        character = text[index]
        if character == '\n':
            line += 1
        if text.startswith('//', index):
            index = text.find('\n', index)
            if index < 0:
                break
            continue
        if text.startswith('/*', index):
            end = text.find('*/', index + 2)
            end = length if end < 0 else end + 2
            line += text.count('\n', index, end)
            index = end
            continue
        if character == "'":
            end = index + 1
            while end < length and text[end] != "'" and text[end] != '\n':
                end += 2 if text[end] == '\\' else 1
            index = end + 1
            continue
        if character == '"':
            end = index + 1
            while end < length and text[end] != '"' and text[end] != '\n':
                end += 2 if text[end] == '\\' else 1
            prefix = ''
            if index and text[index - 1] in 'L@' and (index < 2 or not (text[index - 2].isalnum() or text[index - 2] == '_')):
                prefix = text[index - 1]
            found.append((line, prefix, text[index + 1:end], text[statement:index]))
            index = end + 1
            continue
        if character in ';{}':
            statement = index + 1
        index += 1
    return found


def phrase(body):
    words = WORD.findall(body)
    if not words or not body[:1].isupper() or '_' in body or '/' in body or '\\n' == body[-2:]:
        return False
    if re.fullmatch(r"[A-Z][A-Z0-9 &:'.!?%()\-]{2,}", body):
        return len(words[0]) >= 3 or len(words) >= 2
    return ' ' in body.strip() and len(words) >= 2 and not re.search(r'[;=<>]', body)


def boxed(name, before):
    """Whether what stands before a literal hands it to a box on screen, or to the refusal of a disc image."""
    return bool(SHOWN_CALL.search(before) or (name in REFUSAL_FILES and REFUSAL.search(before)))


def player_text(name, text):
    """The literals of one file that the rules count, as texts."""
    screen = name in SCREEN_FILES or (name.startswith(('port/ios/host/', 'port/macos/')) and name.endswith(('.m', '.mm', '.swift')) and
                                      name not in NOT_SCREENS)
    found = []
    for _, prefix, body, before in literals(text):
        if VALUE_NAME.search(before) or (name, body) in DEVELOPER_TEXT:
            continue
        if prefix == 'L':
            if any(len(word) >= 3 for word in WORD.findall(body)) and not TOKEN.fullmatch(body) and not body.startswith('<'):
                found.append('L"' + body + '"')
        elif boxed(name, before) and any(len(word) >= 3 for word in WORD.findall(PRINTF.sub('', body))):
            found.append(prefix + '"' + body + '"')
        elif screen and CAPTION.search(before) and any(len(word) >= 2 for word in WORD.findall(PRINTF.sub('', body))):
            found.append(prefix + '"' + body + '"')
        elif screen and phrase(body) and not LOG_CALL.search(before) and not before.lstrip().startswith('#'):
            found.append(prefix + '"' + body + '"')
    return found


def sources():
    for folder in FOLDERS:
        for path in sorted((ROOT / folder).rglob('*')):
            name = path.relative_to(ROOT).as_posix()
            if path.suffix in SUFFIXES and path.is_file() and not any(part in name for part in NOT_SHIPPED) and name not in CATALOG_HEADERS:
                yield name, path.read_bytes().decode('utf-8', 'replace')


def current():
    """{(file, text): how many times}"""
    counts = collections.Counter()
    for name, text in sources():
        for found in player_text(name, text):
            counts[(name, found)] += 1
    return counts


def allowed():
    counts = collections.Counter()
    for line in ALLOWED.read_text(encoding='utf-8').splitlines():
        if line and not line.startswith('#'):
            count, name, text = line.split('\t', 2)
            counts[(name, text)] = int(count)
    return counts


def render(counts):
    lines = ['# Player-visible text still written in code, outside the string catalog: count, file, literal.',
             '# This list may only shrink. tools/test_hardcoded_text.py explains it; --write there rewrites it.']
    lines += [f'{count}\t{name}\t{text}' for (name, text), count in sorted(counts.items())]
    return '\n'.join(lines) + '\n'


def added(now, before):
    return sorted(f'{name}: {text}' for (name, text), count in now.items() if count > before.get((name, text), 0))


def test_no_new_player_text_is_written_in_code():
    new = added(current(), allowed())
    assert not new, ('text the player reads goes in the string catalog (port/assets/strings/code.toml, or the menu '
                     'file through its generator), where a translation can reach it:\n' + '\n'.join(new))


def test_the_allowed_list_holds_only_text_still_in_the_code():
    gone = added(allowed(), current())
    assert not gone, 'these left the code: run python3 tools/test_hardcoded_text.py --write\n' + '\n'.join(gone)


def test_the_rules_see_what_they_guard():
    menu, host = 'port/linux/game/menu_functions.c', 'port/ios/host/host_import.m'
    assert player_text('port/linux/game/any.c', 'x = L"The game is full."; /* L"Not this." */ y = L"%hs"; z = L"right-trigger";') == \
        ['L"The game is full."']
    assert player_text(menu, 'snprintf(text, size, "JOIN CODE %s", code); name = "port lobby join"; // "Not This"') == ['"JOIN CODE %s"']
    assert player_text(host, 'label.text = @"Choose XISO"; host_logf(HOST_LOG_INFO, "Import: the copy ended"); key = @"cloud_saves";') == \
        ['@"Choose XISO"']
    assert not player_text('port/linux/src/port_config.c', 'x = "The game\'s look, in words.";')
    assert player_text(host, 'a = @"It said \\"No\\" twice"; b = @"Try Again";') == ['@"It said \\"No\\" twice"', '@"Try Again"']
    # a box on screen, from a file that is no screen: host_fatal's text and the first argument of host_fatal_text
    crash = 'port/ios/host/host_crash.c'
    assert player_text(crash, 'host_fatal("Could not load %s", name);') == ['"Could not load %s"']
    assert player_text(crash, 'host_fatal_text("Could not load it", "Level: %s", name);') == ['"Could not load it"']
    assert not player_text(crash, 'host_fatal_text(shown, "Could not load %s", name); host_fatal("%s", shown);')
    assert player_text('source/cache/cache_files.c', 'platform_show_message("Halo", player_text(_text_a));') == ['"Halo"']
    # why a disc image was refused, whose text may start with a name, and only there
    assert player_text('port/runtime/xiso.c', 'fail(error, size, "%s is missing.", name);') == ['"%s is missing."']
    assert not player_text('port/runtime/zip.c', 'fail(error, size, "%s is missing.", name);')
    # one-word captions, alert buttons and what VoiceOver reads; the name of a placeholder is none
    assert player_text(host, '[UIAlertAction actionWithTitle:@"Done" style:0 handler:nil]; field.accessibilityLabel = @"Name";') == \
        ['@"Done"', '@"Name"']
    assert player_text('port/ios/host/Theater.swift', 'Label("Enter", systemImage: "visionpro")') == ['"Enter"']
    assert not player_text(host, 'host_player_text_filled(_text_a, PLAYER_TEXT_NUMBER("done", 1), PLAYER_TEXT_STRING("file", name));')
    before = collections.Counter({(menu, 'L"A"'): 1})
    assert added(collections.Counter({(menu, 'L"A"'): 2}), before) and not added(before, before)


if __name__ == '__main__':
    if sys.argv[1:] != ['--write']:
        sys.exit(__doc__)
    if ALLOWED.is_file() and (new := added(current(), allowed())):
        sys.exit('not written: the list may only shrink, and these are new:\n' + '\n'.join(new))
    ALLOWED.write_text(render(current()), encoding='utf-8')
