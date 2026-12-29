"""Private text in the game's log: SEND LOG uploads the log, so free text that names somebody (a device, a player,
an audio route, a join code) is logged inside HOST_LOG_PRIVATE, and the upload takes it out (host_log_redact.c)."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOST_FOLDERS = ('port/ios/host', 'port/macos')
CALL = re.compile(r'\b(?:host_logf|bonjour_log)\s*\(')
STRING = re.compile(r'@?"(?:\\.|[^"\\])*"')
# identifiers that hold free text about somebody; patterns in host_log_redact.c cover addresses, links, and paths
PRIVATE = re.compile(r'\b(?:self_name|peer_name|portName|hostName|host_name|displayName|localizedName|player_name|gamertag|'
                     r'invite|invite_code|join_code|password|UIDevice)\b|\bUIDevice\.currentDevice\.name\b|\bport_name\(\)')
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


def unmarked(path, text):
    for line, call in calls(text):
        arguments = STRING.sub('""', call)
        named = PRIVATE.search(arguments) or (path.name == 'host_bonjour.m' and BONJOUR_NAME.search(arguments))
        if named and 'HOST_LOG_PRIVATE' not in arguments:
            yield f'{path}:{line}: {named.group()}'


def test_names_and_codes_are_logged_as_private():
    found = [entry for folder in HOST_FOLDERS for path in sorted((ROOT / folder).glob('*.[mc]'))
             for entry in unmarked(path.relative_to(ROOT), path.read_text())]
    assert not found, 'log these with HOST_LOG_PRIVATE (host.h):\n' + '\n'.join(found)


def test_an_unmarked_name_is_found():
    call = 'host_logf(HOST_LOG_INFO, "found (%s)", peer.displayName.UTF8String);'
    assert list(unmarked(Path('a.m'), call)) == ['a.m:1: displayName']
    assert not list(unmarked(Path('a.m'), call.replace('(%s)"', '" HOST_LOG_PRIVATE')))


def test_sent_logs_are_redacted():
    send = (ROOT / 'port/ios/host/host_log_send.m').read_text()
    body = send[send.index('combined_logs('):]
    body = body[:body.index('\n}')]
    assert 'host_log_redact(' in body and 'appendData:data]' not in body
    assert 'host/host_log_redact.c' in (ROOT / 'port/ios/CMakeLists.txt').read_text()
