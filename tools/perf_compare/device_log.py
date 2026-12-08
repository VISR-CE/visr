"""Read a VISR device run's stderr log and frame log into the sheet's columns for one window.

The frame log (`debug.frame_log`) has one line every ~5 s; the renderer line (`debug.gpu_stats`) every ~10 s and
carries the frame CPU and GPU medians. The two files share no clock, so both are aligned by the guest frame
number: stderr prints `frame N:` lines, and the frame log's `frames=` counts add up to the same sequence. The
alignment is good to one frame-log interval (about 5 s). Windows are placed in seconds on the frame log's clock. Ignore the frame log's `level=` field: network-test runs on
the 0.5.1-based build name the wrong level there (`known-bugs.md`).
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from pathlib import Path

CPU = re.compile(r'frame CPU ([\d.]+) ms, GPU ([\d.]+) ms \(medians; 95th ([\d.]+), ([\d.]+)\)')
SCENE = re.compile(r'halo-linux: scene: (\w+)')
FRAME = re.compile(r'halo-linux: frame (\d+):')
CAPTURE = re.compile(r'capture: frame (\d+)')
MARKER = 'init.txt: running its commands'
LOG = re.compile(r'^frames time=([\d.]+) scene=(\w+) .*? frames=(\d+) fps=([\d.]+) mean_ms=([\d.]+) p95_ms=([\d.]+) '
                 r'p99_ms=([\d.]+) late=(\d+) .*?size=(\d+x\d+) cap=(\d+) hz=([\d.]+).*?thermal=(\w+)')


def parse_stderr(text: str) -> dict:
    """The frame number at the first level scene and at the init marker, and the renderer lines with their frame."""
    frame, first_scene, marker, cpu, captures = 0, None, None, [], []
    scene = 'menu'
    for line in text.splitlines():
        found = FRAME.search(line)
        if found:
            frame = int(found.group(1))
        found = SCENE.search(line)
        if found:
            scene = found.group(1)
            if scene != 'menu' and first_scene is None:
                first_scene = frame
        if MARKER in line and marker is None:
            marker = frame
        found = CAPTURE.search(line)
        if found:
            captures.append(int(found.group(1)))
        found = CPU.search(line)
        if found and scene != 'menu':
            cpu.append({'frame': frame, 'cpu_ms': float(found.group(1)), 'gpu_ms': float(found.group(2)),
                        'cpu_p95': float(found.group(3)), 'gpu_p95': float(found.group(4))})
    return {'first_scene_frame': first_scene, 'marker_frame': marker, 'cpu': cpu, 'captures': captures}


def parse_frame_log(text: str) -> list[dict]:
    """Frame-log lines with a time axis: `t0` and `t1` are session seconds, `start` the frames before the entry."""
    entries, total, prev = [], 0, 0.0
    for line in text.splitlines():
        found = LOG.match(line)
        if not found:
            continue
        frames, end = int(found.group(3)), float(found.group(1))
        if not entries:
            prev = max(0.0, end - frames * float(found.group(5)) / 1000)
        entries.append({'time': end, 't0': prev, 't1': end, 'scene': found.group(2), 'frames': frames, 'start': total,
                        'mean_ms': float(found.group(5)), 'p95_ms': float(found.group(6)),
                        'p99_ms': float(found.group(7)), 'late': int(found.group(8)), 'size': found.group(9),
                        'cap': found.group(10), 'hz': found.group(11), 'thermal': found.group(12)})
        total += frames
        prev = end
    return entries


SETTINGS_PREFIX = 'settings: display.frame_rate = '
NOT_USED = '(not used: the value is set)'
PIECE = re.compile(r'(\w+) "([^"]*)"')
VARIABLE_KINDS = ('match', 'coop', 'bot')   # multiplayer maps: the variable workload context may be in force


def configured_caps(stderr: str, scene: str, kind: str) -> list[str | None]:
    """What each `settings: display.frame_rate = ...` line of the run (one per launch) gives the scene: a number as text, `''`
    for "display" or "unlimited" (no cap), `None` where the value depends on the workload context the run was in. A scene
    value wins over the base value; a piece marked "(not used: the value is set)" is skipped (config.toml or the
    environment set the value, port_config.c); a variable value that differs matters only to multiplayer kinds."""
    values: list[str | None] = []
    for line in stderr.splitlines():
        at = line.find(SETTINGS_PREFIX)
        if at < 0:
            continue
        base, *pieces = line[at:].split('; ')
        found = re.match(r'settings: display\.frame_rate = "([^"]*)"', base)
        if not found:
            values.append(None)
            continue
        used = {name: value for name, value in (PIECE.match(p).groups() for p in pieces if PIECE.match(p) and NOT_USED not in p)}
        value = used.get(scene, found.group(1))
        if scene not in used and 'variable' in used and used['variable'] != value and kind in VARIABLE_KINDS:
            values.append(None)
        else:
            values.append(value if value.isdigit() else '')
    return values


def effective_cap(window: dict, chosen: list[dict], stderr: str) -> str:
    """The frame cap in force for the scene the window is named for (a cutscene window: cutscene; any other: gameplay), or
    `''` when that is not certain. The frame log's `cap=` is 0 whenever the scene has no override of its own, even where the
    base value caps play (Apple TV HD gameplay reads 0 under a 30 fps profile), so it is not read as "uncapped": the run's
    `settings:` lines give the configured rate. Blank when launches' lines differ, when the value depends on the variable
    workload context, when a nonzero logged cap disagrees with it, or when logged entries disagree with each other. Without
    a `settings:` line only a single nonzero logged cap counts. Low Power Mode's halved rate is not in either source."""
    scene = 'cutscene' if window['kind'] == 'cutscene' else 'gameplay'
    logged = {e['cap'] for e in chosen if e['scene'] == scene} - {'0'}
    configured = set(configured_caps(stderr, scene, window['kind']))
    if not configured:
        return logged.pop() if len(logged) == 1 else ''
    if len(configured) > 1 or None in configured:
        return ''
    value = configured.pop()
    return '' if logged and logged != {value} else value


def time_at_frame(entries: list[dict], frame: float) -> float | None:
    """Session second of a guest frame number, interpolated inside the frame-log entry that holds it."""
    for entry in entries:
        if entry['start'] <= frame < entry['start'] + entry['frames']:
            return entry['t0'] + (entry['t1'] - entry['t0']) * (frame - entry['start']) / max(entry['frames'], 1)
    return None


def window_columns(window: dict, stderr: str, frame_log: str) -> dict:
    """Sheet columns for the window's sample, or {} with a `note` when the logs do not cover it.

    The window is placed on the frame log's clock, in seconds. A device that runs below its display rate (the Apple TV
    HD at 30 fps, a battle at 12 fps) has fewer frames per second than `hz`, so converting seconds to frames with the
    display rate would put the window in the wrong place. The init marker is a guest frame number (stderr prints one
    every 60 frames), converted to seconds through the frame log's cumulative frame counts.
    """
    info, entries = parse_stderr(stderr), parse_frame_log(frame_log)
    if not entries:
        return {'note': 'no window start in the logs'}
    marker = None if info['marker_frame'] is None else time_at_frame(entries, info['marker_frame'] + 30)
    first_level = next((e for e in entries if e['scene'] != 'menu'), None)
    kind = window['kind']
    if kind in ('battle', 'cutscene', 'bot', 'match', 'coop') and marker is None or kind == 'opening' and first_level is None:
        return {'note': 'no window start in the logs'}
    # Console windows start at the init marker; openings count from the level's first frames.
    if kind == 'cutscene':
        first = marker + window.get('start_tick', 0) / 30
        last = first + window['expected_ticks'] / 30
    elif kind == 'bot':
        first = marker + window['start_tick'] / 30
        last = first + window['ticks'] / 30
    elif kind in ('battle', 'match', 'coop'):
        first = marker + window['warmup_s']
        last = first + window['sample_s']
    else:
        first = first_level['t0'] + window['warmup_s']
        last = first + window['sample_s']
    chosen = [e for e in entries if first <= (e['t0'] + e['t1']) / 2 < last and e['scene'] != 'menu' and e['frames'] > 10]
    # Backstop: a screenshot written inside the span poisons the frame-log entry that holds it (the frame log has no
    # per-frame times), so drop that entry and say so. A clean window reports `capture_in_span` "none".
    hit = [e for e in chosen if any(e['start'] <= c < e['start'] + e['frames'] for c in info['captures'])]
    excluded = sum(e['t1'] - e['t0'] for e in hit)
    chosen = [e for e in chosen if e not in hit]
    # Optional `shot_tick` (ticks after the window start): a capture taken at that tick poisons that frame plus the next
    # second. The frame log is per-interval, so the whole overlapping entries are excluded, only when that costs under
    # 2% of the window; otherwise the entries stay and the skip is recorded.
    shot_note = ''
    if 'shot_tick' in window and chosen:
        shot_at = first + window['shot_tick'] / 30
        near = [e for e in chosen if e['t1'] > shot_at and e['t0'] < shot_at + 1.0]
        near_s = sum(e['t1'] - e['t0'] for e in near)
        total_s = sum(e['t1'] - e['t0'] for e in chosen)
        if near and near_s <= 0.02 * total_s:
            chosen = [e for e in chosen if e not in near]
            excluded += near_s
            shot_note = f'shot_tick {window["shot_tick"]} excluded {near_s:.1f} s'
        elif near:
            shot_note = f'shot_tick {window["shot_tick"]} exclusion skipped ({100 * near_s / total_s:.1f}% of the window)'
    if not chosen:
        return {'note': 'the frame log ends before the window', 'capture_in_span': f'{len(hit)} entries excluded'}
    frames = sum(e['frames'] for e in chosen)
    seconds = sum(e['t1'] - e['t0'] for e in chosen)
    weight = lambda key: sum(e[key] * e['frames'] for e in chosen) / frames  # noqa: E731
    late = sum(e['late'] for e in chosen)
    columns = {
        'fps_avg': f'{1000 / weight("mean_ms"):.2f}', 'fps_1pct_low': f'{1000 / weight("p99_ms"):.2f}',
        'p95_ms': f'{weight("p95_ms"):.2f}', 'p99_ms': f'{weight("p99_ms"):.2f}',
        'on_time_pct': f'{100 * (1 - late / frames):.1f}', 'resolution': chosen[0]['size'].replace('x', '×'),
        'cap_fps': effective_cap(window, chosen, stderr), 'display_hz': f'{float(chosen[0]["hz"]):g}', 'thermal': chosen[-1]['thermal'],
        'frames': frames, 'seconds': round(seconds, 1),
        'capture_in_span': 'none' if not hit else f'excluded {len(hit)} entries, {excluded:.1f} s',
        **({'shot_tick_note': shot_note} if shot_note else {}),
    }
    expected = window.get('sample_s') or (window.get('expected_ticks') or window.get('ticks', 0)) / 30
    if columns['seconds'] < 0.9 * expected:
        columns['note'] = f'window shorter than expected ({columns["seconds"]} s of {expected:g} s)'
    # A renderer line covers the frames since the one before it; it belongs to the window when the middle is inside.
    cpu, previous = [], 0
    for line in info['cpu']:
        at = time_at_frame(entries, (previous + line['frame']) / 2)
        previous = line['frame']
        if at is not None and first <= at < last:
            cpu.append(line)
    if cpu:
        columns['cpu_ms_p50'] = f'{statistics.median(c["cpu_ms"] for c in cpu):.2f}'
        columns['gpu_ms_p50'] = f'{statistics.median(c["gpu_ms"] for c in cpu):.2f}'
        columns['cpu_ms_p95'] = f'{max(c["cpu_p95"] for c in cpu):.1f}'
        columns['gpu_ms_p95'] = f'{max(c["gpu_p95"] for c in cpu):.1f}'
    return columns


def publishable(columns: dict) -> dict:
    """The columns, when they may become a sheet row. Raises ValueError('short-window') for a window whose logs ended inside it.

    The Apple TV HD's frame logs end about 120 s after launch (tvOS puts an AirPlay card over the app), so a window longer than that
    measured only part of its span (Dec 7 2026: VISR 0.6.19, 0.6.23 and 0.6.24 `x70-bridge` and `cutscene-rescue`). Every row builder
    passes each window's columns through this before it writes a row.
    """
    if 'shorter than expected' in columns.get('note', ''):
        raise ValueError('short-window')
    return columns


def main() -> int:
    import windows
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('window')
    parser.add_argument('run_dir', type=Path, help='folder with stderr.log and frame-log.txt')
    args = parser.parse_args()
    table = windows.load()
    columns = window_columns(table[args.window], (args.run_dir / 'stderr.log').read_text(errors='replace'),
                             (args.run_dir / 'frame-log.txt').read_text(errors='replace'))
    print(json.dumps(columns, indent=1))
    try:
        publishable(columns)
    except ValueError as error:
        print(f'{args.window}: {error}: the window is shorter than expected, not publishable', file=sys.stderr)
        return 3
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
