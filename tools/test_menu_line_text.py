"""A line the Apple host hands the menus holds only what the disc's fonts can draw.

The class: text formatted by the system for the player's region or language (a short time with its narrow space and
its own AM and PM words, another calendar's digits, a byte count in local words) put into a line the game draws with
the disc's fonts, which have none of those letters and draw nothing for them. Such a line takes its dates from
`host_fixed_date_formatter` (`port/ios/host/host_fixed_date.h`) in a fixed form, a time of day on the player's 12- or
24-hour clock (`host_fixed_time_format`), until the menus can draw any
letter (translatable text, issue 142). Text UIKit or the Settings app draws may follow the region.
"""
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from probekit import cc, source

MENU = 'port/linux/game/menu_functions.c'
SEAM = 'port/ios/host/host_sdl.c'
HOST = ROOT / 'port/ios/host'
# what follows the region or the language
REGION_TEXT = re.compile(r'\blocalizedStringFromDate\b|\bNSDateFormatter\s+(?:new|alloc)\b|\bNS(?:ByteCount|Number|'
                         r'Measurement|DateComponents|RelativeDateTime|List|PersonNameComponents)Formatter\b|'
                         r'\blocalizedStringWithFormat\b|\blocalizedString\b|\.dateStyle\s*=|\.timeStyle\s*=')
PROBE = r"""
#import <Foundation/Foundation.h>
#include <stdio.h>
#include "host_fixed_date.h"
int main(int count, char **locales) {
    @autoreleasepool {
        NSTimeZone *zone = [NSTimeZone timeZoneForSecondsFromGMT:0];
        /* 15:42 and 00:05 on January 2, 2001 */
        NSDate *afternoon = [NSDate dateWithTimeIntervalSinceReferenceDate:86400 + 15 * 3600 + 42 * 60];
        NSDate *night = [NSDate dateWithTimeIntervalSinceReferenceDate:86400 + 5 * 60];
        for (int i = 1; i < count; i++) {
            NSString *format = host_fixed_time_format([NSLocale localeWithLocaleIdentifier:@(locales[i])]);
            printf("%s|%s\n", [host_fixed_date_formatter(format, zone) stringFromDate:afternoon].UTF8String,
                [host_fixed_date_formatter(format, zone) stringFromDate:night].UTF8String);
        }
    }
    return 0;
}
"""


def menu_line_sources():
    """The Objective-C files that make a line the menus read through a `host_sdl_...(buffer, sizeof(buffer))` call."""
    menu = source.mask((ROOT / MENU).read_text(encoding='latin-1'))
    seams = sorted(set(re.findall(r'\b(host_sdl_\w+)\(\s*\w+\s*,\s*sizeof\b', menu)))
    assert 'host_sdl_cloud_saves_status' in seams and 'host_sdl_send_log_status' in seams, seams
    makers = set()
    for seam in seams:
        makers |= set(re.findall(r'\b(host_\w+)\(', source.mask(source.body(SEAM, seam))))
    files = {path.relative_to(ROOT).as_posix() for path in sorted(HOST.glob('*.m')) for maker in makers
             if source.defined(path.relative_to(ROOT).as_posix(), maker)}
    return files


def region_text(text):
    return [found.group(0) for found in REGION_TEXT.finditer(source.mask(text))]


def test_no_menu_line_is_formatted_for_the_region():
    files = menu_line_sources()
    assert 'port/ios/host/host_cloud_saves.m' in files and 'port/ios/host/host_log_send.m' in files, files
    found = {name: made for name in sorted(files) if (made := region_text((ROOT / name).read_text(encoding='utf-8')))}
    assert not found, 'the disc fonts cannot draw a region\'s own time or number: use host_fixed_date_formatter'


def test_the_rule_sees_what_it_forbids():
    for made in ('t = [NSDateFormatter localizedStringFromDate:d dateStyle:NSDateFormatterNoStyle timeStyle:s];',
                 'NSDateFormatter *f = [NSDateFormatter new];', 'f.timeStyle = NSDateFormatterShortStyle;',
                 's = [NSByteCountFormatter stringFromByteCount:n countStyle:c];', 's = [NSString localizedStringWithFormat:@"%d", n];'):
        assert region_text(made), made
    assert not region_text('/* localizedStringFromDate */ t = [host_fixed_date_formatter(@"h:mm a", nil) stringFromDate:d];')


def test_the_fixed_time_is_plain_letters():
    if sys.platform != 'darwin' or not cc.available(apple=True):
        pytest.skip('needs Foundation')
    import tempfile
    with tempfile.TemporaryDirectory() as directory:
        probe = Path(directory) / 'probe.m'
        probe.write_text(PROBE)
        program = cc.build([probe], output=Path(directory) / 'probe', apple=True, includes=[HOST],
                           options=['-fobjc-arc', '-framework', 'Foundation'])
        # regions with their own digits, words for AM and PM or parts of the day, and either clock
        clocks = {'en_US': 12, 'ar_SA': 12, 'zh_TW': 12, 'hi_IN': 12, 'en_GB': 24, 'de_DE': 24, 'fr_CA': 24, 'fa_IR': 24,
                  'ja_JP': 24, 'en_US@hours=h23': 24, 'de_DE@hours=h12': 12}
        shown = subprocess.run([str(program), *clocks], check=True, capture_output=True, text=True).stdout.splitlines()
    wanted = {12: '3:42 PM|12:05 AM', 24: '15:42|00:05'}
    assert dict(zip(clocks, shown, strict=True)) == {locale: wanted[clock] for locale, clock in clocks.items()}
