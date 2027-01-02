"""Private text in the game's log: SEND LOG uploads the log, so free text that names somebody (a device, a player,
an audio route, a join code) is logged inside HOST_LOG_PRIVATE, and the upload takes it out (host_log_redact.c)."""
import re
import subprocess
import sys
from pathlib import Path

import pytest

from probekit import cc, source

ROOT = Path(__file__).resolve().parents[1]
HOST_FOLDERS = ('port/ios/host', 'port/macos')
# the game's code. Its platform_log and error write to the terminal and debug.txt, which a player can hand on too
GUEST_FOLDERS = ('port/linux', 'port/runtime', 'source')
CALL = re.compile(r'\b(?:host_logf|host_fatal|host_crash|host_abort|host_log_file_line|platform_log|bonjour_log)\s*\(')
GUEST_CALL = re.compile(r'\b(?:host_logf|platform_log|error)\s*\(')
STRING = re.compile(r'@?"(?:\\.|[^"\\])*"')
FORMAT_TOKEN = re.compile(STRING.pattern + r'|\bHOST_LOG_(?:PRIVATE(?:_OPEN|_CLOSE)?|FAILURE)\b')
# a function's own definition or declaration, not a call
DEFINITION = re.compile(r'\w+\s*\(\s*(?:const\s+)?(?:char|enum|int|void)\b')
CONVERSION = re.compile(r'%[-+ #0]*[\d*]*(?:\.[\d*]+)?(?:[hlqjzt]*[a-zA-Z@]|$)')
# identifiers that hold free text about somebody; patterns in host_log_redact.c cover addresses, links, and paths
PRIVATE = re.compile(r'\b(?:self_name|peer_name|portName|hostName|host_name|displayName|localizedName|player_name|gamertag|'
                     r'invite|invite_code|join_code|password|UIDevice|vendorName|controller_name|SDL_GetGamepadName|'
                     r'SDL_GetGamepadNameForID|ar_accessory_get_name)\b|\bUIDevice\.currentDevice\.name\b|\bport_name\(\)')
# a custom map's file name is the player's own text, and so are the game's messages and the paths that quote it
MAP_NAME = re.compile(r'\b(?:map_name|level_name|loading_name|messages|lastPathComponent)\b')
MAP_FILES = {'host_crash.c', 'host_texture_upscale.m', 'host_texture_repair.m', 'host_astc_store.m', 'host_tv_import.m'}
MAP_FILE_TEXT = re.compile(r'\b(?:name|path|reason|error|fileSystemRepresentation)\b')
# one texture's error comes from Metal or the generator and does not name the map
TEXTURE_ERROR = re.compile(r'\bd->hash\b|the loading picture could not be made')
# the system's own words for a failure can quote a file, a disk, or an account; Metal's name shaders and pipelines
SYSTEM_TEXT = re.compile(r'\b(?:localizedDescription|localizedFailureReason|exception\.reason)\b')
# a whole error quotes the same words, but Metal's own errors are about shaders and pipelines
ERROR_TEXT = re.compile(r'\b\w*[eE]rror\.(?:debugDescription|description)\b')
# these arguments belong to HOST_LOG_FAILURE, which marks the words
FAILURE_ARGUMENTS = re.compile(r'\bHOST_LOG_FAILURE_OF\b')
METAL_FILES = {'gpu_metal.m'}
METAL_ERROR_FILES = METAL_FILES | {'host_stereo.m', 'host_theater.m', 'host_turn_warp.m'}
# a file's or folder's path can hold an account's name
FILE_PATH = re.compile(r'\bfileSystemRepresentation\b|\bpath\.UTF8String|getenv\("(?:HOME|TMPDIR)"\)|'
                       r'(?<!\w)(?:\w+_)?path\b(?!\s*[(\[])')
# `condition ? a : b` prints a or b, never the condition
CONDITION = re.compile(r'^[^?]*\?(?!:)')
# the game's names for what the player owns: folders, files, maps, playlists, saves, machines, and players. The names of
# tags, animations, screens, and settings are the game's own, and stay in the log
GUEST_NAME = re.compile(
    r'(?<!\w)(?:\w+_)?(?:pathname|directory|filename|file_name|gamertag|invite|join_code|messages)\b|'
    r'\b(?:cache_map|header_map|host|level|loading|logged|map|peer|player|playlist|profile|refused|replay|scenario|'
    r'self|variant)_name\b|'
    r'\b(?:shader_list|games\[\w+\])\.(?:map|name)\b|\b(?:take\.base|header\.name|lobby_browser\.name|game->name)\b|'
    r'(?:->|\.)(?:cache|png)\b|\b(?:chosen|patch|reader)->file\b|(?<![\w.>])(?:map|png|root)\b(?!\s*[(\[])|'
    r'\bkept_part\b')
# in these files a short word is the name of the player's file, map, or player
GUEST_FILE_NAMES = {
    'cache_files.c': r'\bname\b',
    'custom_edition_maps.c': r'\b(?:name|label)\b',
    'map_share_files.c': r'\b(?:name|base)\b',
    'menu_files.c': r'\b(?:full|candidate)\b',
    'network_test.c': r'(?<![\w.>])name\b',
    'p2p.c': r'\bpeer->name\b|(?<![\w.>])name\b',
    'p2p_delta.c': r'\bfields\b',
    'p2p_webrtc.c': r'\bconnection->name\b',
    'sdl_platform.c': r'\b(?:image|destination)\b',
}
# a stock map's own picture file, a route an actor walks, and an address on a list's own server
GUEST_OWN_NAMES = re.compile(r'\bstock_map_with_picture\b')
GUEST_OWN_PATHS = {('actor_moving.c', 'path'), ('p2p_delta.c', 'path')}
# what these files fill a text with is an invite link or a join code, whatever the text is called
INVITE_TEXT = re.compile(r'\bp2p_code_display\s*\([^,;]+,\s*([\w.>-]+)\s*\)|'
                         r'\bsn?printf\s*\(\s*([\w.>-]+)\s*,[^;"]*"halo://join/')
BONJOUR_NAME = re.compile(r'\bname\b|->name\b|\.name\b')


def calls(text, pattern=CALL):
    """Each logging call's text, from its name to its closing parenthesis."""
    for match in pattern.finditer(text):
        depth, at = 1, match.end()
        while depth and at < len(text):
            quoted = STRING.match(text, at)
            if quoted:
                at = quoted.end()
                continue
            depth += {'(': 1, ')': -1}.get(text[at], 0)
            at += 1
        yield text.count('\n', 0, match.start()) + 1, text[match.start():at]


def split_arguments(call):
    """The call's top-level arguments."""
    parts, depth, start, at = [], 0, call.index('(') + 1, call.index('(') + 1
    while at < len(call) - 1:
        quoted = STRING.match(call, at)
        if quoted:
            at = quoted.end()
            continue
        if call[at] == ',' and not depth:
            parts.append(call[start:at])
            start = at + 1
        depth += {'(': 1, '[': 1, '{': 1, ')': -1, ']': -1, '}': -1}.get(call[at], 0)
        at += 1
    return parts + [call[start:-1]]


def alternatives(text):
    """The formats a format argument chooses between: `done ? "wrote %s" : "could not write %s"` is two."""
    formats, end = [], 0
    for token in FORMAT_TOKEN.finditer(text):
        if not formats or re.search('[?:]', text[end:token.start()]):
            formats.append('')
        formats[-1] += token.group() + ' '
        end = token.end()
    return formats


def conversions(text):
    """Each of a format's arguments in order: its conversion's letter, and whether it is printed inside the marks."""
    found, inside = [], False
    for token in FORMAT_TOKEN.finditer(text):
        if token.group() in ('HOST_LOG_PRIVATE', 'HOST_LOG_FAILURE'):
            found.append(('s', True))  # HOST_LOG_FAILURE_OF is one argument here, and only its last value is free text
        elif token.group() in ('HOST_LOG_PRIVATE_OPEN', 'HOST_LOG_PRIVATE_CLOSE'):
            inside = token.group() == 'HOST_LOG_PRIVATE_OPEN'
        else:
            for conversion in CONVERSION.finditer(token.group()[:-1].replace('%%', '')):
                found += [('*', inside)] * conversion.group().count('*') + [(conversion.group()[-1], inside)]
    return found


def unmarked_values(call):
    """The values a logging call prints outside the marks, each with its conversion's letter (None: not known)."""
    arguments = split_arguments(call)
    at = next((index for index, argument in enumerate(arguments) if STRING.search(argument)), None)
    if at is None:
        return [(None, argument) for argument in arguments]
    formats, values = [conversions(text) for text in alternatives(arguments[at])], arguments[at + 1:]
    if any(len(printed) != len(values) for printed in formats):
        return [(None, value) for value in values]
    return [(letter, value) for printed in formats
            for (letter, marked), value in zip(printed, values) if not marked]


def guest_name(path, value):
    """The part of a printed value that names something of the player's, in the game's code."""
    value = CONDITION.sub('', STRING.sub('""', value))
    if GUEST_OWN_NAMES.search(value):
        return None
    found = FILE_PATH.search(value) or GUEST_NAME.search(value)
    if not found and path.name in GUEST_FILE_NAMES:
        found = re.search(GUEST_FILE_NAMES[path.name], value)
    return None if found and (path.name, found.group()) in GUEST_OWN_PATHS else found


def invite_texts(text, line):
    """What a file fills with an invite link or a join code: a member anywhere, a variable in the function at a line."""
    lines = text.split('\n')
    start = next((at for at in range(line - 1, 0, -1) if lines[at - 1] == '}'), 0)
    end = next((at for at in range(line - 1, len(lines)) if lines[at] == '}'), len(lines))
    found = {name for names in INVITE_TEXT.findall(text) for name in names if re.search(r'\W', name)}
    return found | {name for names in INVITE_TEXT.findall('\n'.join(lines[start:end])) for name in names if name}


def unmarked_in_guest(path, text):
    for line, call in calls(text, GUEST_CALL):
        if DEFINITION.match(call):
            continue
        invites = invite_texts(text, line)
        for letter, value in unmarked_values(call):
            if letter not in (None, 's'):
                continue
            named = guest_name(path, value)
            found = named.group() if named else next((name for name in sorted(invites) if re.search(
                rf'(?<![\w.>]){re.escape(name)}(?![\w.])', CONDITION.sub('', STRING.sub('""', value)))), None)
            if found:
                yield f'{path}:{line}: {found}'


def unmarked(path, text):
    for line, call in calls(text):
        if DEFINITION.match(call):
            continue
        for _, argument in unmarked_values(call):
            folder = FILE_PATH.search(CONDITION.sub('', argument))
            argument = STRING.sub('""', argument)
            named = (folder or PRIVATE.search(argument) or MAP_NAME.search(argument)
                     or FAILURE_ARGUMENTS.search(argument)
                     or (path.name not in METAL_FILES and SYSTEM_TEXT.search(argument))
                     or (path.name not in METAL_ERROR_FILES and ERROR_TEXT.search(argument))
                     or (path.name in MAP_FILES and not TEXTURE_ERROR.search(call) and MAP_FILE_TEXT.search(argument))
                     or (path.name == 'host_bonjour.m' and BONJOUR_NAME.search(argument)))
            if named:
                yield f'{path}:{line}: {named.group()}'


def test_names_and_codes_are_logged_as_private():
    found = [entry for folders, check in ((HOST_FOLDERS, unmarked), (GUEST_FOLDERS, unmarked_in_guest))
             for folder in folders for path in sorted((ROOT / folder).rglob('*.[mch]'))
             for entry in check(path.relative_to(ROOT), path.read_text(errors='replace'))]
    assert not found, 'log these with HOST_LOG_PRIVATE (host_log_private.h):\n' + '\n'.join(found)


def test_an_unmarked_name_is_found():
    call = 'host_logf(HOST_LOG_INFO, "found (%s)", peer.displayName.UTF8String);'
    assert list(unmarked(Path('a.m'), call)) == ['a.m:1: displayName']
    assert not list(unmarked(Path('a.m'), call.replace('(%s)"', '" HOST_LOG_PRIVATE')))


def test_each_name_in_a_call_needs_its_own_mark():
    call = 'host_logf(HOST_LOG_WARN, "%d: " HOST_LOG_PRIVATE ", %s", count, map_name, level_name);'
    assert list(unmarked(Path('a.m'), call)) == ['a.m:1: level_name']


def test_a_fatal_error_is_logged_too():
    call = 'host_fatal("The level %s could not be loaded.", map_name);'
    assert list(unmarked(Path('a.m'), call)) == ['a.m:1: map_name']
    assert not list(unmarked(Path('a.m'), call.replace('%s', '" HOST_LOG_PRIVATE "')))


@pytest.mark.parametrize('call', (
    'platform_log("report: %s", path);',
    'platform_log("report: %s", folder.fileSystemRepresentation);',
    'platform_log("home %s", getenv("HOME") ?: "");',
    'host_crash("stopped: %s", error.localizedDescription.UTF8String);',
    'host_abort(player_name);',
    'host_log_file_line(map_name);',
    'host_logf(HOST_LOG_WARN, "raised %s", exception.reason.UTF8String);',
    'host_logf(HOST_LOG_WARN, "scene: %s", error.description.UTF8String);',
    'host_logf(HOST_LOG_WARN, "not saved: %s %ld %s", HOST_LOG_FAILURE_OF(error));',
))
def test_each_way_into_the_log_is_checked(call):
    assert len(list(unmarked(Path('a.m'), call))) == 1
    marked = call.replace('%s %ld %s"', '" HOST_LOG_FAILURE').replace('%s"', '" HOST_LOG_PRIVATE')
    if marked != call:
        assert not list(unmarked(Path('a.m'), marked))


def test_a_marked_failure_does_not_hide_an_unmarked_name():
    call = 'host_logf(HOST_LOG_WARN, "%s: " HOST_LOG_FAILURE, map_name, HOST_LOG_FAILURE_OF(error));'
    assert list(unmarked(Path('a.m'), call)) == ['a.m:1: map_name']


def test_a_condition_is_not_printed():
    assert not list(unmarked(Path('a.m'), 'platform_log("%s", target.path ? "yes" : "no");'))
    assert list(unmarked(Path('a.m'), 'platform_log("%s", target.path ?: "none");')) == ['a.m:1: path']


def test_a_definition_is_not_a_call():
    assert not list(unmarked(Path('a.c'), 'void host_abort(const char *player_name)'))


@pytest.mark.parametrize('call, name', (
    ('platform_log("no map %s", map_name);', 'map_name'),
    ('platform_log("map %.64s", request->level_name);', 'level_name'),
    ('platform_log("%d: %s", line, state->final_path);', 'final_path'),
    ('platform_log("read %s", full_pathname);', 'full_pathname'),
    ('platform_log("read %s", texture_record_directory());', 'texture_record_directory'),
    ('platform_log("invite %s", invite);', 'invite'),
    ('error(_error_silent, "no map %s", header->map_name);', 'map_name'),
    ('host_logf(HOST_LOG_INFO, "%s", map_name);', 'map_name'),
    ('platform_log(found ? "map %s" : "no map %s", map_name);', 'map_name'),
))
def test_the_games_code_marks_the_players_own_names(call, name):
    assert set(unmarked_in_guest(Path('a.c'), call)) == {f'a.c:1: {name}'}
    marked = re.sub(r'%(\.64)?s', r'" HOST_LOG_PRIVATE_OPEN "\g<0>" HOST_LOG_PRIVATE_CLOSE "', call)
    if '?' not in call:
        assert not list(unmarked_in_guest(Path('a.c'), marked))


@pytest.mark.parametrize('call', (
    'platform_log("%d maps", map_name[0]);',
    'platform_log("setting %s", setting->name);',
    'platform_log("%s", path ? "found" : "missing");',
    'error(_error_silent, "animation %s", animation->name);',
))
def test_the_games_own_words_need_no_mark(call):
    assert not list(unmarked_in_guest(Path('a.c'), call))


FAILURE_DRIVER = r"""
#import <Foundation/Foundation.h>
#include "host.h"
int main(void) {
    NSError *error = [NSError errorWithDomain:@"a.domain" code:-7
        userInfo:@{NSLocalizedDescriptionKey: @"Sam's Disk is full"}];
    printf("not saved: " HOST_LOG_FAILURE "\n", HOST_LOG_FAILURE_OF(error));
    error = nil;
    printf("not saved: " HOST_LOG_FAILURE "\n", HOST_LOG_FAILURE_OF(error));
}
"""


@pytest.mark.skipif(sys.platform != 'darwin' or not cc.available(apple=True), reason='needs Foundation')
def test_the_failure_format_marks_the_systems_words(tmp_path):
    (tmp_path / 'driver.m').write_text(FAILURE_DRIVER)
    cc.build([tmp_path / 'driver.m'], output=tmp_path / 'driver',
             includes=[ROOT / 'port/ios/host', ROOT / 'port/runtime/include'],
             options=['-fobjc-arc', '-framework', 'Foundation'], apple=True)
    lines = subprocess.run([tmp_path / 'driver'], check=True, capture_output=True, text=True).stdout.splitlines()
    assert lines == ["not saved: a.domain -7 [private Sam's Disk is full\x1f]",
                     'not saved: no error given 0 [private \x1f]']


def test_sent_logs_are_redacted():
    source.assert_reaches('port/ios/host/host_log_send.m', 'combined_logs', 'host_log_redact(')


@pytest.mark.parametrize('fill, name', (
    ('p2p_code_display(p2p.code, shown);', 'shown'),
    ('p2p_code_display(code, row->text);', 'row->text'),
    ('snprintf(link, sizeof(link), "halo://join/%s", digits);', 'link'),
    ('snprintf(p2p.invite, sizeof(p2p.invite), "halo://join/%s", text);', 'p2p.invite'),
))
def test_an_invite_or_a_join_code_is_found_by_what_fills_it(fill, name):
    call = f'{fill} platform_log("host: %s", {name});'
    found = list(unmarked_in_guest(Path('a.c'), call))
    assert found in ([f'a.c:1: {name}'], [f'a.c:1: {name.split(".")[-1]}'])
    assert not list(unmarked_in_guest(Path('a.c'), call.replace('%s", ' + name, '" HOST_LOG_PRIVATE, ' + name)))
    assert not list(unmarked_in_guest(Path('a.c'), f'{fill} platform_log("%d rows", {name});'))


def test_a_variable_of_another_function_is_not_the_invite():
    fill = 'void a(void)\n{\n\tp2p_code_display(code, %s);\n}\n\nvoid b(void)\n{\n\tplatform_log("%%s", %s);\n}\n'
    assert not list(unmarked_in_guest(Path('a.c'), fill % ('text', 'text')))
    assert list(unmarked_in_guest(Path('a.c'), fill % ('row->text', 'row->text'))) == ['a.c:8: row->text']


def test_the_peer_to_peer_logs_show_the_invite_and_the_code_only_when_marked():
    path = Path('port/linux/src/p2p.c')
    text = (ROOT / path).read_text()
    assert not list(unmarked_in_guest(path, text))
    found = {entry.split(': ')[1] for entry in unmarked_in_guest(path, text.replace('HOST_LOG_PRIVATE', '"%s"'))}
    assert {'invite', 'shown', 'peer->name'} <= found


def test_no_probe_defines_the_mark_itself():
    """`probekit.cc` gives every probe the macros, and a second definition does not compile. The probes that need Apple's
    tools build only on a Mac, so this finds one on any machine."""
    header = ROOT / "port/runtime/include/host_log_private.h"
    folders = (ROOT / "tools", ROOT / "port")
    own = [str(path.relative_to(ROOT)) for folder in folders for suffix in ("*.py", "*.c", "*.m", "*.h") for path in folder.rglob(suffix)
           if path != header and re.search(r"^[ \t]*#[ \t]*define[ \t]+HOST_LOG_PRIVATE\b", path.read_text(errors="replace"), re.MULTILINE)]
    assert not own
