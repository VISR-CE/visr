#!/usr/bin/env python3
"""Refresh black-box comparisons, or deterministically render the public summary."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import fnmatch
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import signal
import subprocess
import sys
import time
import urllib.request
import urllib.error
import uuid

import adapters
import rejects
import windows

GLFT_METHOD = 'OpenGL frame-swap timestamps (glft)'
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
SUMMARY = ROOT / 'tools/perf_compare/summary.json'
PAGE = ROOT / 'docs/benchmarks.md'


def select_release(releases, pattern):
    for release in releases:
        if release.get('draft'):
            continue
        assets = [asset for asset in release['assets'] if fnmatch.fnmatchcase(asset['name'], pattern)]
        if len(assets) > 1:
            raise ValueError('ambiguous release asset')
        if assets:
            return release['tag_name'], assets[0]
    raise ValueError('no matching release asset')


def digest(path):
    sha = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            sha.update(block)
    return sha.hexdigest()


def public_download(url, path=None):
    request = urllib.request.Request(url, headers={'User-Agent': 'VISR-performance-comparison'})
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            if path is None:
                return json.load(response)
            with path.open('wb') as stream:
                while block := response.read(1024 * 1024):
                    stream.write(block)
    except urllib.error.HTTPError as error:
        if error.code in (401, 403):
            raise adapters.PermissionDenied(f'GET {url}: HTTP {error.code} {error.reason}') from error
        raise


def release_metadata(repo):
    try:
        return json.loads(adapters.run(['gh', 'api', f'repos/{repo}/releases']))
    except adapters.PermissionDenied:
        raise
    except (RuntimeError, FileNotFoundError) as error:
        # Missing CLI login is a local prerequisite, not a rejected network request.
        # Never retry an authorization denial through a different transport.
        if not isinstance(error, FileNotFoundError) and 'To get started with GitHub CLI' not in str(error):
            raise
        return public_download(f'https://api.github.com/repos/{repo}/releases')


def release_download(repo, tag, asset, folder):
    try:
        adapters.run(['gh', 'release', 'download', tag, '--repo', repo, '--pattern', asset['name'],
                      '--dir', str(folder)])
    except adapters.PermissionDenied:
        raise
    except (RuntimeError, FileNotFoundError) as error:
        if not isinstance(error, FileNotFoundError) and 'To get started with GitHub CLI' not in str(error):
            raise
        public_download(asset['browser_download_url'], folder / asset['name'])


def fetch(target, cache):
    """Fetch binaries only. Include prereleases because some targets publish only those."""
    if target['id'] == 'visr':
        binary = adapters.executable(Path(target['app']))
        bundle = bundle_identity(Path(target['app']))
        return {'version': target.get('version') or bundle['version'], 'build': bundle['build'],
                'source': target.get('source', ''), 'release_kind': target.get('release_kind', ''),
                'artifact': target.get('artifact', ''), 'sha256': digest(binary)}
    if target['id'] == 'opence-web':
        path = cache / 'web.html'
        with urllib.request.urlopen(target['url'], timeout=60) as response:
            path.write_bytes(response.read())
        # Entry-document hash does not pin separately loaded WASM/JS; say so in the method.
        return {'version': target.get('version', 'hosted'), 'build': target.get('build', ''),
                'network_version': target.get('network_version', ''), 'release_kind': 'hosted web build',
                'artifact': 'hosted entry document', 'sha256': digest(path)}
    releases = release_metadata(target['repo'])
    if target.get('tag'):  # pin a release when newer ones exist, so a matrix measures the build it names
        releases = [release for release in releases if release.get('tag_name') == target['tag']]
    tag, asset = select_release(releases, target['asset'])
    folder = cache / target['id'] / tag
    folder.mkdir(parents=True, exist_ok=True)
    archive = folder / asset['name']
    if not archive.exists():
        release_download(target['repo'], tag, asset, folder)
    identity = {'version': tag, 'sha256': digest(archive), 'release_kind': 'release',
                'artifact': 'release ' + asset['name'], 'source': release_commit(target['repo'], tag)}
    # Always launch the bundle from the release whose archive was hashed.
    dest = folder / 'unpacked'
    if not dest.exists():
        dest.mkdir()
        if archive.suffix == '.zip':
            adapters.run(['ditto', '-x', '-k', str(archive), str(dest)])
        elif archive.suffix == '.dmg':
            # hdiutil's plist lists the exact owned mount; detach it even when copying fails.
            import plistlib
            mounted = plistlib.loads(adapters.run(
                ['hdiutil', 'attach', '-readonly', '-nobrowse', '-plist', str(archive)]).encode())
            entities = [item for item in mounted['system-entities'] if 'mount-point' in item]
            try:
                for item in entities:
                    for app in Path(item['mount-point']).glob('*.app'):
                        adapters.run(['ditto', str(app), str(dest / app.name)])
            finally:
                for item in entities:
                    adapters.run(['hdiutil', 'detach', item['mount-point']])
        else:
            raise ValueError('unsupported release archive')
    apps = list(dest.glob('**/*.app'))
    apps = [app for app in apps if not any(parent.suffix == '.app' for parent in app.relative_to(dest).parents)]
    if len(apps) != 1:
        raise ValueError('release app bundle ambiguous or missing')
    target['app'] = str(apps[0])
    bundle = bundle_identity(apps[0])
    identity['build'] = bundle['build']
    # Some projects tag releases by build number; the bundle's short version is then the product version.
    if not re.fullmatch(r'v?[0-9]+(\.[0-9]+)+[a-z]?', tag) and bundle['version']:
        identity['version'] = bundle['version']
    return identity


def bundle_identity(app):
    """Version and build as the bundle declares them; reading Info.plist does not read the app's code."""
    import plistlib
    with (app / 'Contents/Info.plist').open('rb') as stream:
        info = plistlib.load(stream)
    return {'version': str(info.get('VISRBuildDescription') or info.get('CFBundleShortVersionString', '')), 'build': str(info.get('CFBundleVersion', ''))}


def release_commit(repo, tag):
    """The commit a release tag names, from public metadata only."""
    try:
        ref = json.loads(adapters.run(['gh', 'api', f'repos/{repo}/git/ref/tags/{tag}']))
    except adapters.PermissionDenied:
        raise
    except (RuntimeError, FileNotFoundError):
        try:
            ref = public_download(f'https://api.github.com/repos/{repo}/git/ref/tags/{tag}')
        except Exception:
            return ''
    obj = ref.get('object', {})
    if obj.get('type') == 'tag':
        try:
            obj = json.loads(adapters.run(['gh', 'api', f'repos/{repo}/git/tags/{obj["sha"]}']))['object']
        except Exception:
            return ''
    sha = str(obj.get('sha', ''))
    return sha[:9] if re.fullmatch(r'[0-9a-f]{40}', sha) else ''


def host_os():
    try:
        build = adapters.run(['sw_vers', '-buildVersion']).strip()
    except (RuntimeError, FileNotFoundError):
        build = ''
    return f'macOS {platform.mac_ver()[0]} ({build})' if build else f'macOS {platform.mac_ver()[0]}'


def validate_config(config):
    if config.get('quality_preset', 'defaults') not in {'defaults', 'matched-stock'}:
        raise ValueError('unknown quality preset')
    if any(t['id'] == 'opence-web' and t.get('unavailable_reason') != 'safari-remote-automation-disabled'
           for t in config.get('targets', [])) and (config.get('frame_mode', 'capped') != 'capped' or
           config.get('native_delay_seconds', 0) != 0 or config.get('quality_preset', 'defaults') != 'defaults'):
        raise ValueError('Safari does not support native mode, delay, or quality overrides')
    if config.get('frame_mode', 'capped') not in {'capped', 'uncapped'}:
        raise ValueError('unknown frame mode')
    if not 0 <= config.get('native_delay_seconds', 0) <= 600:
        raise ValueError('native delay must be between 0 and 600 seconds')
    if config.get('rounds', 3) != 3:
        raise ValueError('three rounds are required')
    if config.get('seconds', 60) != 60 or config.get('warmup_seconds', 15) < 15:
        raise ValueError('60 seconds and at least 15 seconds warm-up are required')
    keys = windows.resolve(config)
    if config.get('native_delay_seconds', 0) and keys not in (['a10', 'b30'], ['b30'], ['c10', 'b30']):
        raise ValueError('a delay applies to the opening windows only')
    if config.get('cpu_policy') == 'baseline' and any(
            target['id'] == 'opence-web' and
            target.get('unavailable_reason') != 'safari-remote-automation-disabled'
            for target in config.get('targets', [])):
        raise ValueError('baseline CPU policy requires Safari targets to be skipped')
    adapters.drawable_window(config.get('drawable', '1280x960'))
    if config.get('display_hz', 60) <= 0:
        raise ValueError('display rate must be positive')


def read_trace_timeline(folder):
    """The Metal trace timeline a native run wrote. A window whose adapter wrote none (the trace was never started or collected) fails with its own
    code, `no-trace-timeline`, instead of the generic `missing-file`, so the page and the lanes can tell it from other missing files (Dec 2:
    Halo Content Evolved's bot window ran but left no timeline.json)."""
    path = folder / 'timeline.json'
    if not path.exists():
        raise RuntimeError('no-trace-timeline')
    return json.loads(path.read_text())


WINDOW_FLOOR_SECONDS = 300
WINDOW_DEFAULT_CAP_SECONDS = 900
# Failures that repeat exactly: a window that fails with one of these twice in a row is not run a third time. Codes that can be transient
# (`adapter-failed`, `app-exited`, `window-timeout`, `app-not-frontmost`, `short-window`, `scenario-not-ready` (a startup deadline a slow host can
# miss), ...) always run all three rounds.
DETERMINISTIC_FAILURES = {'players-missing', 'cutscene-incomplete', 'no-trace-timeline'}


class WindowTimeout(BaseException):
    """A window ran past its wall-clock cap; its reason code is `window-timeout`. A `BaseException` on purpose: the adapters' `except RuntimeError`
    retry loops must not swallow it (they turned it into `scenario-not-ready` and the cap was lost)."""


def window_cap_seconds(win, config):
    """Wall-clock cap of one window: `window_cap_seconds` from the config, else per attempt a fixed 300 s (launch, level load, trace collection),
    the config's startup deadline (`startup_seconds`, 90 s), `warmup_seconds` and `native_delay_seconds`, and twice the window's nominal length
    (warm-up plus sample, or its script ticks at 30 per second); a `cpu_policy` of `baseline` retries a quiet-host failure, three attempts in all
    (adapters.py), so the cap covers all of them. A window the table does not describe gets 900 s per attempt."""
    if config.get('window_cap_seconds'):
        return config['window_cap_seconds']
    attempts = 3 if config.get('cpu_policy') == 'baseline' else 1
    if not win:
        return WINDOW_DEFAULT_CAP_SECONDS * attempts
    nominal = (win.get('expected_ticks') or win.get('ticks') or 0) / 30 or (win.get('warmup_s', 15) + win.get('sample_s', 60))
    per_attempt = (WINDOW_FLOOR_SECONDS + config.get('startup_seconds', 90) + config.get('warmup_seconds', 0)
                   + config.get('native_delay_seconds', 0) + 2 * nominal)
    return int(attempts * per_attempt)


def run_with_cap(function, seconds):
    """Call FUNCTION, giving up with `window-timeout` after SECONDS of wall-clock time (SIGALRM, main thread only). A port that fails slowly then
    gives up that window and the matrix moves on (Dec 2: a fill held the host's line for over an hour)."""
    def expired(signum, frame):
        raise WindowTimeout('window-timeout')
    previous = signal.signal(signal.SIGALRM, expired)
    signal.alarm(int(seconds))
    try:
        return function()
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


def repeats_same_failure(history, scenario):
    """True when the last two rounds of SCENARIO failed with the same deterministic reason code (DETERMINISTIC_FAILURES): a third round would
    fail the same way, so it is skipped. HISTORY maps (scenario, round index) to the reason code of a failed round."""
    last = [history.get((scenario, index)) for index in (0, 1)]
    return last[0] in DETERMINISTIC_FAILURES and last[0] == last[1]


def tally_status(record, window_keys):
    """The record's status once every round ran. Windows the target cannot run at all (no console) leave the expected count; a window skipped
    after two identical failures (`skipped`) stays in it, so the target is `incomplete`, never `ok`."""
    excluded = sum(1 for entry in record.get('window_status', {}).values() if not entry.get('skipped'))
    if record['runs'] and len(record['runs']) == 3 * (len(window_keys) - excluded):
        return 'ok'
    return 'incomplete' if record['runs'] else 'unavailable'


def settle_pending(summary):
    """Give every record still `pending` (a run stopped before its final tally) the status of what it holds: `incomplete` with runs, else
    `unavailable`, reason `interrupted`. Returns whether any record was pending."""
    found = False
    for record in summary['records']:
        if record['status'] == 'pending':
            found = True
            record['status'] = 'incomplete' if record['runs'] else 'unavailable'
            record['reason'] = record.get('reason') or 'interrupted'
            record['interrupted'] = True
    return found


def interim_summary(summary):
    """A copy of the summary as it stands mid-run (see settle_pending), written after every window so a run that is canceled or killed keeps what
    it finished. The live summary is not changed."""
    interim = json.loads(json.dumps(summary))
    settle_pending(interim)
    return interim


def write_atomic(path, text):
    """Write PATH through a temporary file and a rename, so a kill mid-write never leaves a half-written summary."""
    path = Path(path)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(text)
    os.replace(temporary, path)


def terminated(signum, frame):
    """SIGTERM (a canceled job) ends the run through `SystemExit`, so the `finally` block of `refresh` still writes the summary."""
    raise SystemExit(128 + signum)


def failure_code(error):
    if isinstance(error, FileNotFoundError):
        return 'missing-file'
    if isinstance(error, adapters.PermissionDenied):
        return 'permission-denied'
    message = str(error)
    known = {'host-not-quiet', 'display-locked', 'console-unavailable', 'scenario-not-ready',
             'browser-game-setup-required', 'app-exited', 'browser-hidden', 'no-intervals', 'no-gpu-time', 'no-trace-timeline', 'window-timeout', 'players-missing', 'cutscene-incomplete',
             'scene-unverified', 'short-window', *rejects.CODES, 'app-not-frontmost', 'app-window-unavailable', 'resolution-mismatch'}
    return message if message in known else 'adapter-failed'


def page_text(summary):
    """The public page: charts from the committed results snapshot, then the methodology."""
    import charts
    from page import render_page
    return render_page(summary, charts.load_snapshot(charts.SNAPSHOT), charts.load_specs(charts.SPECS, charts.load_snapshot(charts.SNAPSHOT)))


def write_outputs(page_path, summary, check=False):
    """The Markdown page and, for the default page, the Pages version with its copy of the results snapshot."""
    import charts
    import site_page
    from build_site import load_facts
    from markdown_it import MarkdownIt
    status = write_page(page_path, page_text(summary), check)
    if Path(page_path) == PAGE:
        rows, specs = charts.load_snapshot(charts.SNAPSHOT), charts.load_specs(charts.SPECS, charts.load_snapshot(charts.SNAPSHOT))
        legal = MarkdownIt('commonmark', {'html': False}).render(load_facts()['shared']['legal']).rstrip()
        (ROOT / 'docs/site/benchmarks').mkdir(exist_ok=True)
        status |= write_page(ROOT / 'docs/site/benchmarks.html', site_page.render_site_page(summary, rows, specs, legal), check)
        snapshot = charts.SNAPSHOT.read_bytes()
        if b'\r' in snapshot:
            print(f'{charts.SNAPSHOT.name}: carriage returns; the snapshot uses LF line endings', file=sys.stderr)
            status |= 1
        status |= write_page(ROOT / 'docs/site/benchmarks/results.csv', snapshot.decode('utf-8'), check)
        if check:
            status |= static_chart_status(rows, specs, charts, site_page)
            for problem in charts.label_problems(rows):
                print(f'row labeling: {problem}', file=sys.stderr)
                status = 1
    return status


def static_chart_status(rows, specs, charts, site_page):
    """Fail when a pre-rendered chart SVG was not rendered from the current chart source (rerun `tools/perf_compare/static_charts.py`)."""
    status = 0
    expected = set()
    for spec in specs:
        path, text = site_page.static_chart(spec, rows, specs)
        expected.add(path.name)
        problems = charts.static_svg_problems(text, path.read_text(encoding='utf-8') if path.exists() else None)
        if problems:
            print(f'stale static chart: {path.name}: ' + '; '.join(problems), file=sys.stderr)
            status = 1
    for path in sorted((ROOT / 'docs/site/benchmarks').glob('static-*.svg')):
        if path.name not in expected:
            print(f'orphan static chart: {path.name} has no chart spec', file=sys.stderr)
            status = 1
    return status


def write_page(path, content, check=False):
    if check:
        # Compare bytes: text mode folds CRLF into LF and would pass a file the byte-for-byte tests reject.
        if not path.exists() or path.read_bytes() != content.encode('utf-8'):
            print(f'stale generated file: {path.name}', file=sys.stderr)
            return 1
        return 0
    path.write_bytes(content.encode('utf-8'))
    return 0


def wait_quiet(seconds):
    deadline = time.monotonic() + seconds
    while True:
        try:
            adapters.host_state()
            return
        except adapters.PermissionDenied:
            raise
        except RuntimeError as error:
            if str(error) != 'host-not-quiet' or time.monotonic() >= deadline:
                raise
            time.sleep(min(5, max(0, deadline - time.monotonic())))


def bind_routed_visr(config):
    version = config.pop('routed_visr', None)
    if version:
        for target in config['targets']:
            if target['id'] == 'visr':
                build_root = Path(version['build_root']) if isinstance(version, dict) else ROOT
                target['app'] = str(build_root / 'build/macos/app-native/host/Release/VISR.app')
                if isinstance(version, dict):
                    for field in ('version', 'source', 'release_kind', 'artifact'):
                        if version.get(field):
                            target[field] = version[field]
                else:
                    target['version'] = 'main'
                    target['source'] = version[:9]
                    target['release_kind'] = 'pre-release main build'


def routed_source(route):
    """Resolve the measured VISR source: a release tag when the route names one, otherwise live main."""
    ref = route.get('ref', 'refs/heads/main')
    match = re.fullmatch(r'refs/tags/visr-v([0-9]+\.[0-9]+\.[0-9]+)', ref)
    if ref != 'refs/heads/main' and not match:
        raise ValueError('route ref must be refs/heads/main or a refs/tags/visr-vX.Y.Z release tag')
    if match and not re.fullmatch(r'[0-9]{8}\.[0-9]{1,6}', str(route.get('build_number', ''))):
        raise ValueError('a release route needs the release build number')
    lines = adapters.run(['git', 'ls-remote', 'https://github.com/VISR-CE/visr.git', ref, ref + '^{}']).split('\n')
    fields = [line.split() for line in lines if line.strip()]
    shas = {item[1]: item[0] for item in fields if len(item) == 2}
    sha = shas.get(ref + '^{}', shas.get(ref)) or (fields[0][0] if fields and len(fields[0]) == 1 else '')
    if not sha:
        raise RuntimeError('route ref not found: ' + ref)
    if match:
        build = ['python3', 'tools/ios_build.py', '--native-mac', '--marketing-version', match.group(1),
                 '--build-number', str(route['build_number']), '--pgo', 'use', '--lto', 'full', '--host-pgo', 'use',
                 '--bink', 'on', '--render-validation', 'off', '--jobs', '4']
        identity = {'version': match.group(1), 'release_kind': 'release',
                    'artifact': f'ad hoc Mac build of tag visr-v{match.group(1)} with the release build number'}
    else:
        build = ['python3', 'tools/macos_build.py', '--renderer', 'metal', '--jobs', '4']
        identity = {'version': 'main', 'release_kind': 'pre-release main build', 'artifact': 'ad hoc Mac build of main'}
    return ref, sha, build, {**identity, 'source': sha[:9]}


MAX_CAPTURE_RETRIES = 2   # repeats of a round whose trace held no frames, or frames without GPU time


def refresh(config, summary_path, page_path):
    from glgpu import covers, gpu_per_frame
    from results import gpu_metrics, merge, require_gpu_metrics, metrics, parse_hud, parse_metal_trace, parse_metal_trace_gpu, parse_raf
    bind_routed_visr(config)
    validate_config(config)
    window_keys = windows.resolve(config)
    window_table = windows.load()
    start = time.monotonic()
    adapters.sweep_orphans(Path(config['output']).resolve())    # games a hard-killed earlier run left behind
    out = Path(config['output']).resolve() / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    out.mkdir(parents=True)
    machine, os_name = config['public_machine'], host_os()
    previous_sigterm = signal.signal(signal.SIGTERM, terminated)    # a canceled run still writes what it finished (the finally block below)
    history = {}
    summary = {'schema': 2, 'records': []}
    records = {}
    errors = []
    denied = None
    try:
        for target in config['targets']:
            record = {'port': target['id'], 'version': target.get('version', ''), 'build': '', 'source': '',
                      'sha256': '', 'status': 'unavailable', 'machine': machine, 'os': os_name, 'browser': '',
                      'date': datetime.now(timezone.utc).date().isoformat(),
                      'bundle_storage': target.get('bundle_storage', ''),
                      'method': 'Safari RAF callbacks (entry-document hash)' if target['id'] == 'opence-web'
                      else (GLFT_METHOD if target['id'] in adapters.GLFT_PORTS else 'metalperftrace on-glass intervals' if config.get('native_method') == 'metalperftrace'
                            else 'Metal HUD present intervals'), 'reason': '', 'runs': []}
            if config.get('native_scenario') == 'opening-sequence':
                record['native_scenario'] = 'opening-sequence'
            if target['id'] == 'opence-web' and target.get('scenario_url'):
                record['web_load_seconds'] = target.get('load_seconds', 0)
            if config.get('cpu_policy') == 'baseline' and target['id'] != 'opence-web':
                record['cpu_policy'] = 'baseline'
            summary['records'].append(record)
            record['frame_mode'] = config.get('frame_mode', 'capped')
            record['native_delay_seconds'] = config.get('native_delay_seconds', 0)
            record['scenarios'] = window_keys
            record['quality_preset'] = config.get('quality_preset', 'defaults')
            record['warmup_seconds'] = config.get('warmup_seconds', 15)
            if target['id'] != 'opence-web':
                # A port that always renders at the display's full size names its own drawable.
                record['drawable'] = target.get('drawable', config.get('drawable', '1280x960')).replace('x', '×')
            records[target['id']] = record
            if target.get('unavailable_reason') == 'safari-remote-automation-disabled':
                record['reason'] = target['unavailable_reason']
                continue
            try:
                # Release bundles can live apart from raw evidence, so every app loads from the same kind of storage.
                cache = Path(config['release_cache']) if config.get('release_cache') else out
                cache.mkdir(parents=True, exist_ok=True)
                record.update(fetch(target, cache))
                target['sha256'] = record['sha256']
                record['status'] = 'pending'
            except PermissionError as error:
                raise adapters.PermissionDenied(f'fetch {target["id"]}: {error}') from error
            except adapters.PermissionDenied:
                raise
            except Exception as error:
                record['reason'] = failure_code(error)
                errors.append({'target': target['id'], 'stage': 'fetch', 'error': str(error)})
        try:
            if config.get('cpu_policy') == 'baseline':
                adapters.host_state(check_load=False)
            else:
                wait_quiet(config.get('quiet_wait_seconds', 180))
        except adapters.PermissionDenied:
            raise
        except Exception as error:
            errors.append({'stage': 'quiet-preflight', 'error': str(error)})
            for record in summary['records']:
                if record['status'] == 'pending':
                    record.update(status='unavailable', reason=failure_code(error))
        targets = config['targets']
        retries = {}
        gpu_retries = {}
        for round_index in range(3):
            rotated = targets[round_index:] + targets[:round_index]
            for target in rotated:
                record = records[target['id']]
                if record['status'] == 'unavailable':
                    continue
                pending = list(window_keys)
                while pending:
                    scenario = pending.pop(0)
                    if record['status'] == 'unavailable':
                        break
                    win = window_table.get(scenario)
                    if (record.get('window_status') or {}).get(scenario, {}).get('status') == 'unavailable':
                        continue
                    if win and win['kind'] != 'opening' and not adapters.has_console(target):
                        record.setdefault('window_status', {})[scenario] = {
                            'status': 'not_measured', 'reason': 'no unattended console'}
                        continue
                    mine = history.setdefault(target['id'], {})
                    if round_index == 2 and repeats_same_failure(mine, scenario) and not any(r['scenario'] == scenario for r in record['runs']):
                        reason = 'skipped after two identical failures: ' + mine[(scenario, 1)]
                        record.setdefault('window_status', {})[scenario] = {'status': 'not_measured', 'reason': reason, 'skipped': True}
                        errors.append({'target': target['id'], 'scenario': scenario, 'round': 3, 'error': reason})
                        continue
                    round_key = (target['id'], scenario, round_index)
                    tries = retries.get(round_key, 0) + gpu_retries.get(round_key, 0)
                    folder = out / (f'{target["id"]}-{scenario}-{round_index + 1}' + (f'-retry{tries}' if tries else ''))
                    folder.mkdir()
                    print(f'Round {round_index + 1}: {target["id"]} {scenario} '
                          f'{config.get("frame_mode", "capped")} +{config.get("native_delay_seconds", 0)} s', flush=True)
                    try:
                        before = adapters.host_state(check_load=False)
                        (folder / 'host-before.json').write_text(json.dumps(before))
                        adapter = adapters.safari if target['id'] == 'opence-web' else adapters.native
                        run_config = {**config, 'metal_swap_shim': True} if retries.get(round_key, 0) and target['id'] != 'opence-web' else config
                        run_record = run_with_cap(lambda: adapter(target, scenario, folder, run_config), window_cap_seconds(win, config))
                        if target['id'] != 'opence-web' and run_record.get('scene_verified') and run_record['resolution'] != target.get('drawable', config.get('drawable', '1280x960')).replace('x', '×'):
                            raise RuntimeError('resolution-mismatch')
                        if target['id'] == 'opence-web':
                            intervals = parse_raf(json.loads((folder / 'raf.json').read_text())['timestamps'])
                        elif adapters.timing_method(target, run_config) in ('glft', 'glft-metal'):
                            if not (folder / 'glft-intervals.json').exists():
                                raise RuntimeError('no-intervals')  # the window never opened (a console that did not answer)
                            intervals = json.loads((folder / 'glft-intervals.json').read_text())['intervals_ms']
                        elif config.get('native_method') == 'metalperftrace':
                            intervals = parse_metal_trace(read_trace_timeline(folder),
                                                          run_record['resolution'])
                        else:
                            intervals = parse_hud((folder / 'hud.log').read_text())
                        if not intervals:
                            raise RuntimeError('no-intervals')
                        gpu_failed = False
                        measured = metrics(intervals, config.get('display_hz', 60))
                        if config.get('native_method') == 'metalperftrace' and target['id'] not in ('opence-web', *adapters.GLFT_PORTS) and adapters.timing_method(target, run_config) == 'metalperftrace':
                            gpu_samples = parse_metal_trace_gpu(read_trace_timeline(folder))
                            if gpu_retries.get(round_key, 0) < MAX_CAPTURE_RETRIES:
                                measured.update(require_gpu_metrics(gpu_samples))
                            else:  # two repeats held no GPU time either: keep the frame rate and say so
                                measured.update(gpu_metrics(gpu_samples))
                                gpu_failed = True
                        elif adapters.timing_method(target, run_config) in ('glft', 'glft-metal'):
                            # An OpenGL port has no Metal layer: GPU time comes from a separate trace pass beside the window
                            # (`gpu-pass.json`: swap and GPU-interval times in seconds on one clock), cut per frame by glgpu.
                            pass_file = folder / 'gpu-pass.json'
                            if pass_file.exists():
                                held = json.loads(pass_file.read_text())
                                swaps = held['swaps_s']
                                samples = gpu_per_frame(swaps, [tuple(i) for i in held['gpu_intervals_s']])
                                if covers(samples, (swaps[-1] - swaps[0]) if len(swaps) > 1 else 0.0):
                                    measured.update(gpu_metrics(samples))
                            if 'gpu_p50_ms' not in measured:
                                gpu_failed = True   # the shim path and a missing pass both land here: say so, never a silent blank
                        if measured['duration_s'] < 58 and (not win or win['kind'] in ('opening', 'battle', 'match', 'coop')):
                            raise RuntimeError('short-window')
                        if not run_record.pop('scene_verified'):
                            raise RuntimeError('scene-unverified')
                        if win and win['kind'] != 'opening':
                            try:
                                run_record['notes'] = rejects.check(win, run_record['fingerprint'])
                            except ValueError as reject:
                                record.setdefault('rejected', []).append(
                                    {'scenario': scenario, 'round': round_index + 1, 'reason': str(reject)})
                                raise RuntimeError(str(reject)) from reject
                        if gpu_failed:
                            if adapters.timing_method(target, run_config) in ('glft', 'glft-metal'):
                                # No trace pass beside this OpenGL window yet: a known gap, tagged on the exported row (sheet_export).
                                record.setdefault('no_gpu', {})[scenario] = 'not-yet-captured'
                            else:
                                run_record.setdefault('flags', []).append('GPU capture failed: three attempts held no per-frame GPU time')
                                errors.append({'target': target['id'], 'scenario': scenario, 'round': round_index + 1, 'error': 'no-gpu-time'})
                        for field in ('browser', 'version', 'build', 'source', 'release_kind', 'network_version'):
                            if run_record.get(field):
                                record[field] = run_record.pop(field)
                            run_record.pop(field, None)
                        record['runs'].append({**run_record, 'scenario': scenario, 'round': round_index + 1,
                                               'machine': machine, 'os': os_name,
                                               'metrics': measured, 'display_hz': config.get('display_hz', 60),
                                               'display_rate_basis': 'operator-qualified'})
                    except PermissionError as error:
                        raise adapters.PermissionDenied(f'run {target["id"]}: {error}') from error
                    except adapters.PermissionDenied:
                        raise
                    except (Exception, WindowTimeout) as error:
                        record['reason'] = failure_code(error)
                        if record['reason'] == 'no-gpu-time':
                            # Frames but no GPU time: repeat the round on the same method (no swap shim, which has no GPU time at all).
                            gpu_retries[round_key] = gpu_retries.get(round_key, 0) + 1
                            record['reason'] = ''
                            pending.insert(0, scenario)
                            errors.append({'target': target['id'], 'scenario': scenario, 'round': round_index + 1,
                                           'error': 'no-gpu-time (retrying)'})
                            continue
                        if record['reason'] == 'no-intervals' and retries.get(round_key, 0) < MAX_CAPTURE_RETRIES:
                            # A trace that holds no frames is a transient capture failure: the attempt is rejected and the round repeats.
                            retries[round_key] = retries.get(round_key, 0) + 1
                            record.setdefault('rejected', []).append(
                                {'scenario': scenario, 'round': round_index + 1, 'reason': 'no-intervals'})
                            record['reason'] = ''
                            pending.insert(0, scenario)
                            errors.append({'target': target['id'], 'scenario': scenario, 'round': round_index + 1,
                                           'error': 'no-intervals (retrying)'})
                            continue
                        if record['reason'] == 'no-intervals':
                            # Three empty captures of one window: that window is unavailable, and the target's other windows still run.
                            record.setdefault('window_status', {})[scenario] = {
                                'status': 'unavailable', 'reason': 'no frames in the trace'}
                            record['reason'] = ''
                            errors.append({'target': target['id'], 'scenario': scenario, 'round': round_index + 1,
                                           'error': 'no-intervals'})
                            continue
                        if record['reason'] in {'console-unavailable', 'browser-game-setup-required', 'scene-unverified', 'no-intervals', 'host-not-quiet', 'display-locked', 'resolution-mismatch'}:
                            record['status'] = 'unavailable'
                        mine[(scenario, round_index)] = record['reason']
                        errors.append({'target': target['id'], 'scenario': scenario, 'round': round_index + 1,
                                       'error': str(error)})
                    finally:
                        write_atomic(out / 'matrix-summary.json', json.dumps(interim_summary(summary), indent=2, sort_keys=True) + '\n')
            (out / 'errors.json').write_text(json.dumps(errors, indent=2))
        for record in summary['records']:
            for key in window_keys:
                win = window_table.get(key)
                if win and win['kind'] == 'battle':
                    mine = sorted((r for r in record['runs'] if r['scenario'] == key), key=lambda r: r['round'])
                    for index, found in rejects.outliers(win, [r['fingerprint'] for r in mine]).items():
                        mine[index]['flags'] = found
            record['status'] = tally_status(record, window_keys)
            if record['status'] == 'ok':
                record['reason'] = ''
    except adapters.PermissionDenied as error:
        denied = error
        errors.append({'permission_denied': str(error)})
        for record in summary['records']:
            if record['status'] == 'pending':
                record.update(status='unavailable', reason='permission-denied')
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)    # the writes below finish even if a second SIGTERM arrives
        interrupted = settle_pending(summary)           # a run stopped before its final tally keeps what it finished
        for record in summary['records']:
            record['matrix_seconds'] = round(time.monotonic() - start, 1)
        write_atomic(out / 'errors.json', json.dumps(errors, indent=2))
        # The private copy is this matrix alone; the public summary keeps every earlier record. An interrupted run stays out of the public
        # summary and page: its partial records could otherwise block or shadow a rerun's merge.
        write_atomic(out / 'matrix-summary.json', json.dumps(summary, indent=2, sort_keys=True) + '\n')
        if interrupted:
            print(f'Refresh interrupted after {round(time.monotonic() - start, 1)} seconds; the partial matrix is in {out}/matrix-summary.json '
                  'and was not merged into the public summary', flush=True)
        else:
            retained = json.loads(summary_path.read_text()) if summary_path.exists() else {'schema': 2}
            merged = merge(retained, summary)
            write_atomic(summary_path, json.dumps(merged, indent=2, sort_keys=True) + '\n')
            write_outputs(page_path, merged)
            print(f'Refresh: {round(time.monotonic() - start, 1)} seconds; private evidence: {out}')
        signal.signal(signal.SIGTERM, previous_sigterm)
    if denied:
        print(f'STOP: permission system denied {denied}', file=sys.stderr)
        return 3
    return int(bool(errors) or any(record['status'] != 'ok' for record in summary['records']))


def routed_refresh(config, summary_path, page_path):
    """Serialize the reusable source cache while retaining unique result transfers."""
    import fcntl
    base = Path(config['route']['local_scratch'])
    base.mkdir(parents=True, exist_ok=True)
    with (base / 'refresh.lock').open('w') as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError('another refresh owns this source cache') from error
        return _routed_refresh(config, summary_path, page_path)


def _routed_refresh(config, summary_path, page_path):
    """Build verified live-main runtime sources, then measure through the dedicated host lock."""
    from results import merge
    started = time.monotonic()
    route = config.pop('route')
    transfer_id = uuid.uuid4().hex
    local = Path(route['local_scratch']) / transfer_id
    remote = Path(route['remote_scratch']) / transfer_id
    local.mkdir(parents=True, exist_ok=True)
    ref, live, build_command, identity = routed_source(route)
    adapters.run(['git', 'fetch', '--no-tags', 'https://github.com/VISR-CE/visr.git', ref], cwd=ROOT)
    source = Path(route['local_scratch']) / 'build-source'
    if (source / '.git').exists():
        if adapters.run(['git', 'status', '--porcelain'], cwd=source).strip():
            raise RuntimeError('comparison source cache has local changes')
        adapters.run(['git', 'checkout', '--detach', live], cwd=source)
    else:
        adapters.run(['git', 'worktree', 'add', '--detach', str(source), live], cwd=ROOT)
    config['routed_visr'] = {**identity, 'build_root': str(Path(route['remote_scratch']) / 'build-source')}
    base = [route['router'], '--host', route['host']]
    # No timeout on queued jobs: the router owns queue attendance and keeps its receipt.
    build = [*base, '--kind', 'build', 'perf-compare-refresh-build', str(source), *build_command]
    result = subprocess.run(build, cwd=ROOT)
    if result.returncode:
        raise RuntimeError('routed build failed')
    config['output'] = str(remote / 'raw')
    # The router maps each local source path into its remote shim home for fetching.
    command = [*base, '--kind', 'runner', '--fetch', str(local / 'summary.json'),
               '--fetch', str(local / 'benchmarks.md'), 'perf-compare-refresh-matrix', str(ROOT),
               'caffeinate', '-d', 'python3', 'tools/perf_compare/refresh.py', 'refresh', '--config-json', json.dumps(config),
               '--summary', str(remote / 'summary.json'), '--output', str(remote / 'benchmarks.md')]
    result = subprocess.run(command, cwd=ROOT)
    if (local / 'summary.json').exists():
        summary = json.loads((local / 'summary.json').read_text())
        retained = json.loads(summary_path.read_text()) if summary_path.exists() else {'schema': 2}
        merged = merge(retained, summary)
        summary_path.write_text(json.dumps(merged, indent=2, sort_keys=True) + '\n')
        write_outputs(page_path, merged)
        print(f'Routed refresh: {round(time.monotonic() - started, 1)} seconds')
    elif result.returncode == 0:
        print('routed refresh failed to transfer a fresh summary', file=sys.stderr)
        return 1
    return result.returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['refresh', 'render'])
    parser.add_argument('--config', type=Path)
    parser.add_argument('--config-json', help=argparse.SUPPRESS)
    parser.add_argument('--summary', type=Path, default=SUMMARY)
    parser.add_argument('--output', type=Path, default=PAGE)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    if args.command == 'render':
        return write_outputs(args.output, json.loads(args.summary.read_text()), args.check)
    if (args.config is None and args.config_json is None) or args.check:
        parser.error('refresh requires --config and does not accept --check')
    config = json.loads(args.config_json) if args.config_json else json.loads(args.config.read_text())
    if config.get('route'):
        return routed_refresh(config, args.summary, args.output)
    return refresh(config, args.summary, args.output)


if __name__ == '__main__':
    raise SystemExit(main())
