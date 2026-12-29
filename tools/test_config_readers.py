"""config.toml is read in one way: config_text_read() in port/linux/src/port_config_text.h.

Bug class: the app's host (port/ios/host/host_config.c) had its own line reader for config.toml, so a
file the game understood could give the host other values. Both now call config_text_read(). This test
fails when another source names the file, or when either reader stops going through the shared one.
port/ios/tests/config_readers_agree_probe.c compares what the two readers return.
"""
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ('*.c', '*.h', '*.cpp', '*.m', '*.mm', '*.swift')
READERS = ('port/ios/host/host_config.c', 'port/linux/src/port_config.c')
# names the file to copy it whole, not to read settings from it
COPIES = ('port/runtime/defaults_backup.c',)
TESTS = ('port/ios/tests/', 'tools/')
NAMED = re.compile(r'"(?:[^"\n]*/)?config\.toml"')
OWN_READING = re.compile(r'\b(fgets|getline|sscanf|fscanf|strtok|strtok_r|toml_parse|toml_parse_file|toml_parse_file_ex)\s*\(')
COMMENT = re.compile(r'/\*.*?\*/|//[^\n]*', re.DOTALL)


def names_the_file(text):
    return bool(NAMED.search(COMMENT.sub('', text)))


def own_reading(text):
    """Calls that read or parse a file without config_text_read()."""
    return OWN_READING.findall(COMMENT.sub('', text))


def test_the_checks_find_a_second_reader():
    assert names_the_file('file = fopen("config.toml", "r");')
    assert names_the_file('snprintf(path, sizeof(path), "%s/config.toml", folder);')
    assert not names_the_file('/* the "config.toml" of the game */ log("wrote config.toml again");')
    assert own_reading('while (fgets(line, sizeof(line), file))') == ['fgets']
    assert own_reading('result = toml_parse(text, length);') == ['toml_parse']
    assert own_reading('config_text_read(text, &result, &folded, NULL); /* not toml_parse() */') == []


def test_only_the_two_readers_name_config_toml():
    listed = subprocess.run(['git', 'ls-files', '--', *SOURCES], cwd=ROOT, capture_output=True, text=True,
                            check=True).stdout.splitlines()
    found = {name for name in listed if not name.startswith(TESTS) and (ROOT / name).is_file()
             and names_the_file((ROOT / name).read_text(errors='replace'))}
    assert found == {*READERS, *COPIES}, 'read settings through host_config.h or port_config.h, not from config.toml'


def test_both_readers_use_the_shared_one():
    for name in READERS:
        text = (ROOT / name).read_text()
        assert 'config_text_read(' in COMMENT.sub('', text), name
        assert not own_reading(text), f'{name}: read config.toml with config_text_read()'
