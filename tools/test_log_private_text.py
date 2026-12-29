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
# guest code (its own platform_log writes to stderr only, and its host_logf calls reach the log)
GUEST_FOLDERS = ('port/linux/src', 'port/linux/game')
CALL = re.compile(r'\b(?:host_logf|host_fatal|host_crash|host_abort|host_log_file_line|platform_log|bonjour_log)\s*\(')
GUEST_CALL = re.compile(r'\bhost_logf\s*\(')
STRING = re.compile(r'@?"(?:\\.|[^"\\])*"')
FORMAT_TOKEN = re.compile(STRING.pattern + r'|\bHOST_LOG_(?:PRIVATE|FAILURE)\b')
# a function's own definition or declaration, not a call
DEFINITION = re.compile(r'\w+\s*\(\s*(?:const\s+)?(?:char|enum|int|void)\b')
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
# the system's own words for a failure can quote a file, a disk, or an account; Metal's name shaders and pipelines
SYSTEM_TEXT = re.compile(r'\b(?:localizedDescription|localizedFailureReason|exception\.reason)\b')
# the sent copy leaves out everything from a line's first mark to its last bracket, so a failure's code comes first
HIDDEN_FAILURE = re.compile(r'\bHOST_LOG_PRIVATE\b.*\b(HOST_LOG_FAILURE)\b', re.DOTALL)
# these arguments belong to HOST_LOG_FAILURE, which marks the words
FAILURE_ARGUMENTS = re.compile(r'\bHOST_LOG_FAILURE_OF\b')
METAL_FILES = {'gpu_metal.m'}
# a file's or folder's path can hold an account's name
FILE_PATH = re.compile(r'\bfileSystemRepresentation\b|\bpath\.UTF8String|getenv\("(?:HOME|TMPDIR)"\)|'
                       r'(?<!\w)(?:\w+_)?path\b(?!\s*[(\[])')
# `condition ? a : b` prints a or b, never the condition
CONDITION = re.compile(r'^[^?]*\?(?!:)')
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


def is_marked(text):
    """Whether each of a format's arguments is printed inside HOST_LOG_PRIVATE, in order."""
    marks = []
    for token in FORMAT_TOKEN.finditer(text):
        if token.group() in ('HOST_LOG_PRIVATE', 'HOST_LOG_FAILURE'):
            marks.append(True)  # HOST_LOG_FAILURE_OF is one argument here, and only its last value is free text
        else:
            for conversion in CONVERSION.finditer(token.group()[:-1].replace('%%', '')):
                marks += [False] * (1 + conversion.group().count('*'))
    return marks


def unmarked(path, text, pattern=CALL):
    for line, call in calls(text, pattern):
        if DEFINITION.match(call):
            continue
        arguments = split_arguments(call)
        at = next((index for index, argument in enumerate(arguments) if STRING.search(argument)), None)
        if at is None:
            printed = arguments
        else:
            hidden = HIDDEN_FAILURE.search(arguments[at])
            if hidden:
                yield f'{path}:{line}: {hidden.group(1)} after another mark'
            marks = is_marked(arguments[at])
            values = arguments[at + 1:]
            printed = values if len(marks) != len(values) else [
                value for value, marked in zip(values, marks) if not marked]
        for argument in printed:
            folder = FILE_PATH.search(CONDITION.sub('', argument))
            argument = STRING.sub('""', argument)
            named = (folder or PRIVATE.search(argument) or MAP_NAME.search(argument)
                     or FAILURE_ARGUMENTS.search(argument)
                     or (path.name not in METAL_FILES and SYSTEM_TEXT.search(argument))
                     or (path.name in MAP_FILES and not TEXTURE_ERROR.search(call) and MAP_FILE_TEXT.search(argument))
                     or (path.name == 'host_bonjour.m' and BONJOUR_NAME.search(argument)))
            if named:
                yield f'{path}:{line}: {named.group()}'


def test_names_and_codes_are_logged_as_private():
    found = [entry for folders, pattern in ((HOST_FOLDERS, CALL), (GUEST_FOLDERS, GUEST_CALL)) for folder in folders
             for path in sorted((ROOT / folder).rglob('*.[mch]'))
             for entry in unmarked(path.relative_to(ROOT), path.read_text(), pattern)]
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


@pytest.mark.parametrize('call', (
    'platform_log("report: %s", path);',
    'platform_log("report: %s", folder.fileSystemRepresentation);',
    'platform_log("home %s", getenv("HOME") ?: "");',
    'host_crash("stopped: %s", error.localizedDescription.UTF8String);',
    'host_abort(player_name);',
    'host_log_file_line(map_name);',
    'host_logf(HOST_LOG_WARN, "raised %s", exception.reason.UTF8String);',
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


def test_a_failure_after_another_mark_is_found():
    call = 'platform_log("folder " HOST_LOG_PRIVATE ": " HOST_LOG_FAILURE, path, HOST_LOG_FAILURE_OF(error));'
    assert list(unmarked(Path('a.m'), call)) == ['a.m:1: HOST_LOG_FAILURE after another mark']
    call = 'platform_log("failed: " HOST_LOG_FAILURE ", " HOST_LOG_PRIVATE, HOST_LOG_FAILURE_OF(error), path);'
    assert not list(unmarked(Path('a.m'), call))


def test_a_condition_is_not_printed():
    assert not list(unmarked(Path('a.m'), 'platform_log("%s", target.path ? "yes" : "no");'))
    assert list(unmarked(Path('a.m'), 'platform_log("%s", target.path ?: "none");')) == ['a.m:1: path']


def test_a_definition_is_not_a_call():
    assert not list(unmarked(Path('a.c'), 'void host_abort(const char *player_name)'))


def test_guest_code_is_checked_where_it_reaches_the_log():
    text = 'platform_log("%s", map_name); host_logf(HOST_LOG_INFO, "%s", map_name);'
    assert list(unmarked(Path('a.c'), text, GUEST_CALL)) == ['a.c:1: map_name']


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
    assert lines == ["not saved: a.domain -7 [private Sam's Disk is full]", 'not saved: no error given 0 [private ]']


def test_sent_logs_are_redacted():
    source.assert_reaches('port/ios/host/host_log_send.m', 'combined_logs', 'host_log_redact(')
