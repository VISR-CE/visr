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
FIXED_DATE = 'port/ios/host/host_fixed_date.h'
# (`setlocale(LC_ALL, NULL)` only asks)
CHANGES_LOCALE = re.compile(r'\bsetlocale\s*\((?!\s*\w+\s*,\s*(?:NULL|0|nullptr)\s*\))|\b(?:uselocale|newlocale)\s*\(|'
                            r'\bstd::locale::global\b|\.imbue\s*\(')
FOLLOWS_REGION = re.compile(r'\blocalizedStringWithFormat\b|\binitWithFormat:[^;]*\blocale:|\blocalizedScannerWithString\b')
# A formatter follows the region until told otherwise. `localizedStringFromDate:` and `NSByteCountFormatter` are for
# text the player reads, and stay.
FORMATTERS = re.compile(r'\bNSDateFormatter\s+(?:new|alloc)\b|\bNSNumberFormatter\b|\bsetDateFormat:|\.dateFormat\s*=(?!=)')
SWIFT_FORMATTERS = re.compile(r'\b(?:Date|Number)Formatter\s*\(|\.formatted\s*\(|\.dateFormat\s*=(?!=)')


def shipped_sources():
    listed = subprocess.run(['git', 'ls-files', '-z', 'port', 'source'], cwd=ROOT, capture_output=True, check=True)
    for name in listed.stdout.decode().split('\0'):
        if Path(name).suffix in SUFFIXES and not name.startswith(NOT_SHIPPED):
            yield name, (ROOT / name).read_bytes().decode('utf-8', 'replace')


def matches(patterns, text):
    if not any(pattern.search(text) for pattern in patterns):
        return []
    masked = source.mask(text)
    return [found.group(0) for pattern in patterns for found in pattern.finditer(masked)]


def locale_changes(text):
    return matches((CHANGES_LOCALE, FOLLOWS_REGION), text)


def region_formatters(name, text):
    return matches((SWIFT_FORMATTERS if name.endswith('.swift') else FORMATTERS,), text)


def test_no_shipped_source_leaves_the_c_locale():
    found = {name: calls for name, text in shipped_sources() if (calls := locale_changes(text))}
    assert not found, 'number parsing and printing would follow the region from here on'


def test_one_helper_makes_every_fixed_date_formatter():
    found = {name: made for name, text in shipped_sources() if name != FIXED_DATE and (made := region_formatters(name, text))}
    assert not found, f'use host_fixed_date_formatter ({FIXED_DATE}): any other formatter follows the region'
    assert region_formatters(FIXED_DATE, (ROOT / FIXED_DATE).read_text())


def test_the_rules_see_what_they_forbid():
    assert locale_changes('void f(void) { setlocale(LC_ALL, ""); }')
    assert locale_changes('x = [NSString localizedStringWithFormat:@"%.1f", y];')
    assert not locale_changes('/* setlocale(LC_ALL, "") */ const char *now = setlocale(LC_ALL, NULL);')
    for made in ('NSDateFormatter *f = [NSDateFormatter new];', 'NSDateFormatter* f = [[NSDateFormatter alloc] init];',
                 '[f setDateFormat:@"yyyy"];', 'f.dateFormat = @"yyyy";', '[NSNumberFormatter new];'):
        assert region_formatters('a.m', made), made
    for made in ('DateFormatter()', 'NumberFormatter()', 'date.formatted()', 'f.dateFormat = "yyyy"'):
        assert region_formatters('a.swift', made), made
    assert not region_formatters('a.m', '/* f.dateFormat = @"yyyy"; */ [f setLocale:l];'
                                 '[NSDateFormatter localizedStringFromDate:d dateStyle:s timeStyle:t];')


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
