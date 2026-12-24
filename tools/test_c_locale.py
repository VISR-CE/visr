#!/usr/bin/env python3
"""The app stays in the C locale, whatever region the player's device is set to.

Bug class: a number or date in a file, a setting or a log that follows the player's regional format (1,5 for 1.5, or the
Buddhist year 2569 for 2026). The region reaches C's `strtod`, `sscanf` and `printf` only through `setlocale` and its
family: a process starts in the C locale, and Apple's frameworks do not change that. So no shipped source may call them,
and the C number code needs no parser of its own. Foundation's date formatter does follow the region unless it is told
otherwise."""
import re
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from probekit import cc
from probekit import source

ROOT = Path(__file__).resolve().parents[1]
SUFFIXES = {'.c', '.cc', '.cpp', '.h', '.inc', '.m', '.mm', '.swift'}
NOT_SHIPPED = ('port/ios/tests/', 'port/tools/', 'source/memory/zlib/contrib/')
CHANGES_LOCALE = re.compile(r'\b(?:setlocale|uselocale|newlocale)\s*\(|\bstd::locale::global\b|\.imbue\s*\(')
FOLLOWS_REGION = re.compile(r'\blocalizedStringWithFormat\b|\binitWithFormat:[^;]*\blocale:')
FIXED_FORMAT = re.compile(r'\b(\w+)\.dateFormat\s*=')


def shipped_sources():
    listed = subprocess.run(['git', 'ls-files', '-z', 'port', 'source'], cwd=ROOT, capture_output=True, check=True)
    for name in listed.stdout.decode().split('\0'):
        if Path(name).suffix in SUFFIXES and not name.startswith(NOT_SHIPPED):
            yield name, (ROOT / name).read_bytes().decode('utf-8', 'replace')


def locale_changes(text):
    if not CHANGES_LOCALE.search(text) and not FOLLOWS_REGION.search(text):
        return []
    masked = source.mask(text)
    return [found.group(0) for pattern in (CHANGES_LOCALE, FOLLOWS_REGION) for found in pattern.finditer(masked)]


def region_dates(text):
    """The formatters given a fixed `dateFormat` with no `en_US_POSIX` locale since they were made."""
    found = []
    for match in FIXED_FORMAT.finditer(text):
        name = match.group(1)
        made = max(text.rfind(f'NSDateFormatter *{name}', 0, match.start()), 0)
        if not re.search(rf'\b{name}\.locale\s*=[^;]*en_US_POSIX', text[made:match.start()]):
            found.append(name)
    return found


def test_no_shipped_source_leaves_the_c_locale():
    found = {name: calls for name, text in shipped_sources() if (calls := locale_changes(text))}
    assert not found, 'number parsing and printing would follow the region from here on'


def test_a_fixed_date_format_names_the_posix_locale():
    found = {name: names for name, text in shipped_sources() if 'dateFormat' in text and (names := region_dates(text))}
    assert not found, 'set .locale to en_US_POSIX before .dateFormat'


def test_the_rules_see_what_they_forbid():
    assert locale_changes('void f(void) { setlocale(LC_ALL, ""); }')
    assert locale_changes('x = [NSString localizedStringWithFormat:@"%.1f", y];')
    assert not locale_changes('/* setlocale(LC_ALL, "") */ const char *point = localeconv()->decimal_point;')
    bad = 'NSDateFormatter *day = [NSDateFormatter new];\nday.dateFormat = @"yyyy";'
    good = bad.replace('\n', '\nday.locale = [NSLocale localeWithLocaleIdentifier:@"en_US_POSIX"];\n')
    assert region_dates(bad) == ['day'] and not region_dates(good) and region_dates(good + bad) == ['day']


@pytest.mark.skipif(not cc.available(apple=True), reason='needs an Apple toolchain')
@pytest.mark.parametrize('region', ['fr_FR', 'de_DE', 'ar_EG', 'th_TH'])
def test_the_region_does_not_reach_c_numbers(tmp_path, region):
    probe = cc.build(['port/ios/tests/region_probe.m'], output=tmp_path / 'region-probe', apple=True,
                     extra_warnings=True, includes=['port/ios/host', 'port/linux/src', 'port/runtime/include'],
                     options=['-fobjc-arc', '-framework', 'Foundation'])
    result = subprocess.run([str(probe), region, '-AppleLocale', region], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


if __name__ == '__main__':
    sys.exit(pytest.main([__file__, '-q']))
