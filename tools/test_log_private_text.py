"""Private text in the game's log: SEND LOG uploads the log, so free text that names somebody (a device, a player,
an audio route, a join code) is logged inside HOST_LOG_PRIVATE, and the upload takes it out (host_log_redact.c)."""
import re
from pathlib import Path

from probekit import source

ROOT = Path(__file__).resolve().parents[1]
HOST_FOLDERS = ('port/ios/host', 'port/macos')
CALL = re.compile(r'\b(?:host_logf|host_fatal|bonjour_log)\s*\(')
STRING = re.compile(r'@?"(?:\\.|[^"\\])*"')
FORMAT_TOKEN = re.compile(STRING.pattern + r'|\bHOST_LOG_PRIVATE\b')
CONVERSION = re.compile(r'%[-+ #0]*[\d*]*(?:\.[\d*]+)?(?:[hlqjzt]*[a-zA-Z@]|$)')
# identifiers that hold free text about somebody; patterns in host_log_redact.c cover addresses, links, and paths
PRIVATE = re.compile(r'\b(?:self_name|peer_name|portName|hostName|host_name|displayName|localizedName|player_name|gamertag|'
                     r'invite|invite_code|join_code|password|UIDevice)\b|\bUIDevice\.currentDevice\.name\b|\bport_name\(\)')
# a custom map's file name is the player's own text, and so are the game's messages and the paths that quote it
MAP_NAME = re.compile(r'\b(?:map_name|level_name|loading_name|messages|lastPathComponent)\b')
MAP_FILES = {'host_crash.c', 'host_texture_upscale.m', 'host_texture_repair.m', 'host_astc_store.m', 'host_tv_import.m'}
MAP_FILE_TEXT = re.compile(r'\b(?:name|path|reason|error|fileSystemRepresentation)\b')
# one texture's error comes from Metal or the generator and does not name the map
TEXTURE_ERROR = re.compile(r'\bd->hash\b|the loading picture could not be made')
BONJOUR_NAME = re.compile(r'\bname\b|->name\b|\.name\b')


def calls(text):
    """Each logging call's text, from its name to its closing parenthesis."""
    for match in CALL.finditer(text):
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


def is_marked(text):
    """Whether each of a format's arguments is printed inside HOST_LOG_PRIVATE, in order."""
    marks = []
    for token in FORMAT_TOKEN.finditer(text):
        if token.group() == 'HOST_LOG_PRIVATE':
            marks.append(True)
        else:
            for conversion in CONVERSION.finditer(token.group()[:-1].replace('%%', '')):
                marks += [False] * (1 + conversion.group().count('*'))
    return marks


def unmarked(path, text):
    for line, call in calls(text):
        arguments = split_arguments(call)
        at = next((index for index, argument in enumerate(arguments) if STRING.search(argument)), None)
        if at is None:
            printed = arguments
        else:
            marks = is_marked(arguments[at])
            values = arguments[at + 1:]
            printed = values if len(marks) != len(values) else [
                value for value, marked in zip(values, marks) if not marked]
        for argument in printed:
            argument = STRING.sub('""', argument)
            named = (PRIVATE.search(argument) or MAP_NAME.search(argument)
                     or (path.name in MAP_FILES and not TEXTURE_ERROR.search(call) and MAP_FILE_TEXT.search(argument))
                     or (path.name == 'host_bonjour.m' and BONJOUR_NAME.search(argument)))
            if named:
                yield f'{path}:{line}: {named.group()}'


def test_names_and_codes_are_logged_as_private():
    found = [entry for folder in HOST_FOLDERS for path in sorted((ROOT / folder).glob('*.[mc]'))
             for entry in unmarked(path.relative_to(ROOT), path.read_text())]
    assert not found, 'log these with HOST_LOG_PRIVATE (host.h):\n' + '\n'.join(found)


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


def test_sent_logs_are_redacted():
    source.assert_reaches('port/ios/host/host_log_send.m', 'combined_logs', 'host_log_redact(')
