"""The SMOOTH VIEW debug status line and the turn-warp summary log report the same figures (port/ios/host,
host_turn_warp.m).

The class of bug this guards: a status line computing its own rate from live counters (or from the display link's rate)
while the log computes another, so the two disagree and a reading taken from the screen cannot be checked against the
log. The run loop's log (`refresh`) publishes each window's figures into `published` under the lock and prints those
same fields; `host_turn_warp_label` reads its re-aimed rate from `published` and its BACKOFF marker from
`pacing.backoff`, and reads no live `counts.` field. The skip counts the log prints come from the pacing's own counters
(port/linux/src/turn_warp_pacing.h), which `turn_warp_pacing_decide` and `turn_warp_pacing_drawable` increment at each
skip.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
from probekit import source as probe_source  # noqa: E402

PRESENTER = ROOT / 'port/ios/host/host_turn_warp.m'
PACING = ROOT / 'port/linux/src/turn_warp_pacing.h'
SKIPS = ('skip_in_flight', 'skip_paused', 'skip_same', 'skip_wait', 'no_drawable')


def _strip(text):
    text = re.sub(r'/\*.*?\*/', lambda m: '\n' * m.group(0).count('\n'), text, flags=re.S)
    return re.sub(r'//[^\n]*', '', text)


def _functions(path):
    text = _strip(path.read_text())
    return {name: text[brace + 1:end] for name, start, brace, end in probe_source.definitions(text, str(path))}


def _log_call(body, marker='presents not shown'):
    """The host_logf call in body whose text has marker (by default, the window summary)."""
    for m in re.finditer(r'host_logf\s*\(', body):
        depth, i = 1, m.end()
        while depth:
            depth += {'(': 1, ')': -1}.get(body[i], 0)
            i += 1
        call = body[m.start():i]
        if marker in call:
            return call
    raise AssertionError('no summary host_logf in refresh')


def test_label_reads_the_published_figures():
    body = _functions(PRESENTER)['host_turn_warp_label']
    assert 'published.reaimed_per_second' in body
    assert 'pacing.backoff' in body
    assert 'BACKOFF' in body and 'RE-AIMED' in body
    assert not re.search(r'\bcounts\.', body), 'the status line reads live counters instead of the published window'


def test_label_reads_under_the_lock():
    body = _functions(PRESENTER)['host_turn_warp_label']
    lock, unlock = body.find('os_unfair_lock_lock(&lock)'), body.find('os_unfair_lock_unlock(&lock)')
    for token in ('published.reaimed_per_second', 'pacing.backoff'):
        assert 0 <= lock < body.find(token) < unlock, token


def test_log_prints_the_published_figures():
    body = _functions(PRESENTER)['refresh']
    call = _log_call(body)
    for field in ('reaimed_per_second', 'shown_per_second'):
        assert 'published.%s' % field in call, field
    skipped = _log_call(body, 'refreshes skipped')
    for field in ('in_flight', 'paused', 'same', 'wait', 'no_drawable', 'not_ready'):
        assert 'published.%s' % field in skipped, field
    # the detailed counters stay out of ordinary players' logs
    assert re.search(r'if\s*\(log && host_development_hooks\(\)\)\s*\{?\s*%s' % re.escape(skipped), body)
    for field in ('reaimed_per_second', 'in_flight', 'not_ready'):
        assert re.search(r'published\.%s\s*=' % field, body), field
    for skip in SKIPS:
        assert re.search(r'pacing\.%s\s*-' % skip, body), skip


def test_pacing_counts_every_skip():
    functions = _functions(PACING)
    decide = functions['turn_warp_pacing_decide']
    for skip in ('skip_in_flight', 'skip_paused', 'skip_same', 'skip_wait'):
        assert re.search(r'%s\s*\+\+' % skip, decide), skip
    assert re.search(r'no_drawable\s*\+\+', functions['turn_warp_pacing_drawable'])
