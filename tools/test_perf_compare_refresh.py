"""Refresh validation does not need apps, devices or game data."""
import importlib.util
import sys
from pathlib import Path
import json
import pytest

sys.path.insert(0, str(Path(__file__).parent / 'perf_compare'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from probe_timeouts import OUTLIVES_THE_TEST_SECONDS, PROBE_RUN_SECONDS  # noqa: E402


def engine():
    path = Path(__file__).parent / 'perf_compare/refresh.py'
    assert path.is_file(), 'refresh engine is missing'
    spec = importlib.util.spec_from_file_location('perf_refresh', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_release_selection_includes_prerelease_and_ignores_signatures():
    m = engine()
    releases = [{'tag_name': 'v2', 'draft': False, 'assets': [
        {'name': 'macos.zip.sig'}, {'name': 'macos.zip', 'browser_download_url': 'https://example.org/a'}]}]
    tag, asset = m.select_release(releases, '*macos*.zip')
    assert tag == 'v2' and asset['name'] == 'macos.zip'


def test_rejects_nonstandard_matrix_before_launch():
    with pytest.raises(ValueError, match='three'):
        engine().validate_config({'rounds': 1, 'targets': []})


def test_table_check_does_not_write(tmp_path):
    m = engine()
    path = tmp_path / 'page.md'
    path.write_text('old')
    assert m.write_page(path, 'new', check=True) == 1
    assert path.read_text() == 'old'


def test_table_check_compares_bytes_so_crlf_is_stale(tmp_path):
    m = engine()
    path = tmp_path / 'results.csv'
    path.write_bytes(b'a,b\r\n1,2\r\n')
    assert m.write_page(path, 'a,b\n1,2\n', check=True) == 1
    assert m.write_page(path, 'a,b\n1,2\n') == 0
    assert path.read_bytes() == b'a,b\n1,2\n'
    assert m.write_page(path, 'a,b\n1,2\n', check=True) == 0


def test_public_failure_reasons_are_codes():
    m = engine()
    assert m.failure_code(FileNotFoundError('/Users/private/app')) == 'missing-file'
    assert '/Users' not in m.failure_code(RuntimeError('/Users/private'))


def test_a_window_with_no_trace_timeline_has_its_own_failure_code(tmp_path):
    m = engine()
    with pytest.raises(RuntimeError) as missing:
        m.read_trace_timeline(tmp_path)
    assert m.failure_code(missing.value) == 'no-trace-timeline'
    (tmp_path / 'timeline.json').write_text('{"pid": 1, "traces": []}')
    assert m.read_trace_timeline(tmp_path) == {'pid': 1, 'traces': []}


def refresh_with(m, monkeypatch, tmp_path, native, windows=('c10',), **extra):
    """Drive the real refresh loop with a fake adapter; returns (exit code, the matrix-summary.json it wrote or None)."""
    monkeypatch.setattr(m, 'fetch', lambda *args: {'version': 'v1', 'sha256': 'a' * 64})
    monkeypatch.setattr(m.adapters, 'host_state', lambda **kwargs: {})
    monkeypatch.setattr(m.adapters, 'native', native)
    config = {'output': str(tmp_path / 'raw'), 'public_machine': 'Mac mini (M4)', 'targets': [{'id': 'visr'}],
              'windows': list(windows), **extra}
    code = m.refresh(config, tmp_path / 'summary.json', tmp_path / 'page.md')
    written = sorted((tmp_path / 'raw').glob('*/matrix-summary.json'))
    return code, (json.loads(written[-1].read_text()) if written else None)


def test_a_window_cap_survives_an_adapter_that_swallows_runtime_errors(tmp_path, monkeypatch):
    m = engine()
    def stubborn(target, scenario, *args):
        deadline = __import__('time').monotonic() + PROBE_RUN_SECONDS
        while __import__('time').monotonic() < deadline:     # the safari adapters retry on RuntimeError like this
            try:
                __import__('time').sleep(0.1)
            except RuntimeError:
                pass
        raise RuntimeError('scenario-not-ready')
    code, summary = refresh_with(m, monkeypatch, tmp_path, stubborn, window_cap_seconds=1)
    assert code == 1
    assert summary['records'][0]['reason'] == 'window-timeout'


def test_the_cap_is_derived_from_the_window_not_one_number():
    m = engine()
    assert m.window_cap_seconds(None, {}) == 900
    assert m.window_cap_seconds({'warmup_s': 15, 'sample_s': 60}, {}) == 300 + 90 + 2 * 75
    assert m.window_cap_seconds({'expected_ticks': 3790}, {}) == int(300 + 90 + 2 * 3790 / 30)
    assert m.window_cap_seconds({'warmup_s': 15, 'sample_s': 60}, {'window_cap_seconds': 50}) == 50
    # the 90 s native delay, a 20 s warm-up and a startup deadline of 120 s add to every attempt, and the baseline policy runs three attempts
    config = {'native_delay_seconds': 90, 'warmup_seconds': 20, 'startup_seconds': 120, 'cpu_policy': 'baseline'}
    assert m.window_cap_seconds({'warmup_s': 15, 'sample_s': 60}, config) == 3 * (300 + 120 + 20 + 90 + 2 * 75)
    assert m.window_cap_seconds(None, {'cpu_policy': 'baseline'}) == 3 * 900
    assert m.window_cap_seconds({'warmup_s': 15, 'sample_s': 60}, {'native_delay_seconds': 90}) == 300 + 90 + 90 + 2 * 75


def test_a_third_round_is_skipped_after_two_identical_deterministic_failures(tmp_path, monkeypatch):
    m = engine()
    calls = []
    def players_missing(target, scenario, *args):
        calls.append(scenario)
        raise RuntimeError('players-missing')
    code, summary = refresh_with(m, monkeypatch, tmp_path, players_missing)
    assert calls == ['c10', 'c10']
    entry = summary['records'][0]['window_status']['c10']
    assert entry['status'] == 'not_measured' and entry['skipped']
    assert entry['reason'] == 'skipped after two identical failures: players-missing'


def test_codes_that_can_be_transient_always_run_three_rounds(tmp_path, monkeypatch):
    m = engine()
    for message in ('boom', 'app-exited', 'short-window', 'scenario-not-ready'):
        calls = []
        def failing(target, scenario, *args):
            calls.append(scenario)
            raise RuntimeError(message)
        refresh_with(m, monkeypatch, tmp_path / message, failing)
        assert calls == ['c10', 'c10', 'c10'], message


def test_a_skipped_window_keeps_the_target_incomplete():
    m = engine()
    runs = [{'scenario': 'b30', 'round': n} for n in (1, 2, 3)]
    record = {'runs': runs, 'window_status': {'c10': {'status': 'not_measured', 'reason': 'x', 'skipped': True}}}
    assert m.tally_status(record, ['c10', 'b30']) == 'incomplete'
    record['window_status'] = {'c10': {'status': 'not_measured', 'reason': 'no unattended console'}}
    assert m.tally_status(record, ['c10', 'b30']) == 'ok'     # a window the target cannot run at all still leaves the expected count
    assert m.tally_status({'runs': [], 'window_status': {}}, ['c10']) == 'unavailable'


def test_an_interrupted_run_keeps_its_partial_matrix_out_of_the_public_summary(tmp_path, monkeypatch):
    m = engine()
    calls = []
    def stopped(target, scenario, *args):
        calls.append(scenario)
        if len(calls) == 1:
            raise RuntimeError('players-missing')
        raise SystemExit(143)
    with pytest.raises(SystemExit):
        refresh_with(m, monkeypatch, tmp_path, stopped, windows=('c10', 'b30'))
    written = sorted((tmp_path / 'raw').glob('*/matrix-summary.json'))
    record = json.loads(written[-1].read_text())['records'][0]
    assert record['status'] == 'unavailable' and record['interrupted'] is True
    assert not (tmp_path / 'summary.json').exists() and not (tmp_path / 'page.md').exists()
    assert not list((tmp_path / 'raw').glob('*/*.tmp'))


def test_summary_writes_are_atomic(tmp_path):
    m = engine()
    target = tmp_path / 'matrix-summary.json'
    target.write_text('old')
    m.write_atomic(target, 'new')
    assert target.read_text() == 'new' and not (tmp_path / 'matrix-summary.json.tmp').exists()


def test_an_interrupted_summary_is_an_independent_copy():
    m = engine()
    summary = {'schema': 2, 'records': [{'status': 'pending', 'runs': [{'scenario': 'c10'}]}, {'status': 'pending', 'runs': []},
                                       {'status': 'ok', 'runs': [{'scenario': 'c10'}]}]}
    interim = m.interim_summary(summary)
    assert [r['status'] for r in interim['records']] == ['incomplete', 'unavailable', 'ok']
    assert summary['records'][0]['status'] == 'pending'
    assert m.settle_pending(summary) is True and summary['records'][0]['status'] == 'incomplete'
    with pytest.raises(SystemExit) as stop:
        m.terminated(15, None)
    assert stop.value.code == 143


def test_a_cancel_during_cleanup_arrives_after_the_cleanup(monkeypatch):
    import os, signal, subprocess
    m = engine()
    previous = signal.signal(signal.SIGTERM, m.terminated)       # what refresh installs for the run
    child = subprocess.Popen(['/bin/sh', '-c', f'sleep {OUTLIVES_THE_TEST_SECONDS} & wait'], start_new_session=True)
    try:
        with pytest.raises(SystemExit):                           # the held-off SIGTERM is delivered when the cleanup ends, not dropped
            with m.adapters.uninterruptible():
                os.kill(os.getpid(), signal.SIGTERM)
                m.adapters.stop_child(child, group=True)
                assert not m.adapters.group_alive(child.pid)      # the cleanup finished first
    finally:
        signal.signal(signal.SIGTERM, previous)
        if m.adapters.group_alive(child.pid):
            os.killpg(child.pid, signal.SIGKILL)


def test_the_group_is_stopped_even_when_its_leader_already_exited():
    import subprocess
    m = engine()
    child = subprocess.Popen(['/bin/sh', '-c', f'sleep {OUTLIVES_THE_TEST_SECONDS} & exit 0'], start_new_session=True)
    assert child.wait(timeout=PROBE_RUN_SECONDS) == 0 and m.adapters.group_alive(child.pid)     # the leader is gone, the sleeper is not
    m.adapters.stop_child(child, group=True)
    assert not m.adapters.group_alive(child.pid)


def test_a_game_left_by_a_killed_refresh_is_found_and_stopped(tmp_path):
    import subprocess
    m = engine()
    orphan = subprocess.Popen(['/bin/sleep', '3601'], start_new_session=True)
    reused = subprocess.Popen(['/bin/sleep', '3602'], start_new_session=True)
    try:
        for child, binary in ((orphan, '/bin/sleep 3601'), (reused, '/Applications/Other.app/Contents/MacOS/Other')):
            folder = tmp_path / '20260101T000000Z' / f'visr-c10-{child.pid}'
            folder.mkdir(parents=True)
            m.adapters.record_game(folder, child, binary)
        assert m.adapters.sweep_orphans(tmp_path) == [orphan.pid]
        orphan.wait(timeout=PROBE_RUN_SECONDS)
        assert m.adapters.group_alive(reused.pid)                  # a record whose command does not match is left alone
        assert not list(tmp_path.glob('*/*/game.pgid'))            # every record is consumed
    finally:
        for child in (orphan, reused):
            if child.poll() is None:
                child.kill()
                child.wait()


def test_a_held_cancel_waits_for_every_cleanup_step(monkeypatch):
    import os, signal
    m = engine()
    previous = signal.signal(signal.SIGTERM, m.terminated)
    steps = []
    try:
        with pytest.raises(SystemExit):
            with m.adapters.uninterruptible(drop_alarm=True):
                os.kill(os.getpid(), signal.SIGTERM)       # arrives while the first step runs
                steps.append('log stream closed')           # none of these may be skipped by the held signal
                steps.append('maps removed')
                steps.append('caches removed')
    finally:
        signal.signal(signal.SIGTERM, previous)
    assert steps == ['log stream closed', 'maps removed', 'caches removed']


def test_a_late_alarm_cannot_turn_a_finished_window_into_a_timeout():
    import os, signal
    m = engine()
    def expired(signum, frame):
        raise m.WindowTimeout('window-timeout')
    previous = signal.signal(signal.SIGALRM, expired)
    unblocked = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGALRM})
    try:
        os.kill(os.getpid(), signal.SIGALRM)                  # the cap ran out just as the cleanup started
        assert signal.SIGALRM in signal.sigpending()
        with m.adapters.uninterruptible(drop_alarm=True):
            pass
        signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGALRM})   # an alarm still held would arrive here
        signal.alarm(OUTLIVES_THE_TEST_SECONDS)               # the cap still has time left when the cleanup starts
        with m.adapters.uninterruptible(drop_alarm=True):
            pass
        assert signal.alarm(0) == 0                           # so it was canceled, and nothing arrives after the block
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, signal.SIG_IGN)         # drops a pending one before the mask goes back
        signal.pthread_sigmask(signal.SIG_SETMASK, unblocked)
        signal.signal(signal.SIGALRM, previous)


def test_the_sweep_finds_records_in_retry_folders(tmp_path):
    import subprocess
    m = engine()
    orphan = subprocess.Popen(['/bin/sleep', '3603'], start_new_session=True)
    try:
        folder = tmp_path / '20260101T000000Z' / 'visr-c10-1' / 'retry-2'
        folder.mkdir(parents=True)
        m.adapters.record_game(folder, orphan, '/bin/sleep 3603')
        assert m.adapters.sweep_orphans(tmp_path) == [orphan.pid]
        orphan.wait(timeout=PROBE_RUN_SECONDS)
        assert not list(tmp_path.glob('**/game.pgid'))
    finally:
        if orphan.poll() is None:
            orphan.kill()
            orphan.wait()


def test_the_hook_library_is_inserted_beside_other_shims_only_when_asked(tmp_path, monkeypatch):
    m = engine()
    monkeypatch.delenv('CBGPU_LIB', raising=False)
    monkeypatch.delenv('CONSOLE_BRIDGE_GPU', raising=False)
    env = {'DYLD_INSERT_LIBRARIES': '/shim/libglft.dylib'}
    assert m.adapters.add_cbgpu_hook(dict(env), tmp_path) == env                   # off: nothing changes
    monkeypatch.setenv('CBGPU_LIB', '/lib/libcbgpu.dylib')
    on = m.adapters.add_cbgpu_hook(dict(env), tmp_path)
    assert on['DYLD_INSERT_LIBRARIES'] == '/shim/libglft.dylib:/lib/libcbgpu.dylib'
    assert on['CBGPU_OUT'] == str(tmp_path / 'cbgpu.bin') and 'CONSOLE_BRIDGE_GPU' not in on
    monkeypatch.setenv('CONSOLE_BRIDGE_GPU', '0')
    assert m.adapters.add_cbgpu_hook({}, tmp_path) == {'DYLD_INSERT_LIBRARIES': '/lib/libcbgpu.dylib', 'CBGPU_OUT': str(tmp_path / 'cbgpu.bin'),
                                                       'CONSOLE_BRIDGE_GPU': '0'}


def test_native_qualification_is_bound_to_release_hash():
    m = engine()
    target = {'sha256': 'a' * 64, 'qualification': {'sha256': 'b' * 64, 'display_hz': 60,
              'scenarios': {'a10': {'resolution': '1280×720', 'cap': '60'}}}}
    assert m.adapters.qualification(target, 'a10')['scene_verified'] is False
    target['qualification']['sha256'] = 'a' * 64
    assert m.adapters.qualification(target, 'a10')['scene_verified'] is True


def test_denial_is_preserved(tmp_path, monkeypatch):
    m = engine()
    def denied(*args):
        raise m.adapters.PermissionDenied('specific command: not authorized')
    monkeypatch.setattr(m, 'fetch', denied)
    config = {'output': str(tmp_path / 'raw'), 'public_machine': 'Mac mini (M4)',
              'targets': [{'id': 'visr'}]}
    summary = tmp_path / 'summary.json'
    assert m.refresh(config, summary, tmp_path / 'page.md') == 3
    assert summary.exists()
    assert 'specific command' in next((tmp_path / 'raw').glob('*/errors.json')).read_text()


def test_qualification_requires_recorded_display_rate():
    m = engine()
    target = {'sha256': 'a' * 64, 'qualification': {'sha256': 'a' * 64,
              'scenarios': {'a10': {'resolution': '1280×720', 'cap': '60'}}}}
    assert not m.adapters.qualification(target, 'a10')['scene_verified']


def test_routed_refresh_stops_after_failed_build(tmp_path, monkeypatch):
    m = engine()
    calls = []
    def command(argv, **kwargs):
        calls.append(argv)
        if argv[0] == 'git':
            return 'a' * 40 + '\trefs/heads/main\n' if 'ls-remote' in argv else ''
        raise RuntimeError('build failed')
    monkeypatch.setattr(m.adapters, 'run', command)
    def fail_build(argv, **kwargs):
        calls.append(argv)
        raise RuntimeError('build failed')
    monkeypatch.setattr(m.subprocess, 'run', fail_build)
    config = {'route': {'router': '/router', 'host': 'dedicated', 'local_scratch': str(tmp_path),
                        'remote_scratch': '/remote/scratch'}, 'targets': [{'id': 'visr'}]}
    with pytest.raises(RuntimeError, match='build failed'):
        m.routed_refresh(config, tmp_path / 'summary', tmp_path / 'page')
    assert sum('--kind' in argv for argv in calls) == 1
    assert not any('runner' in argv for argv in calls)


def test_qualification_rejects_display_rate_mismatch():
    m = engine()
    target = {'sha256': 'a' * 64, 'qualification': {'sha256': 'a' * 64, 'display_hz': 120,
              'scenarios': {'a10': {'resolution': '1280×720', 'cap': '60'}}}}
    assert not m.adapters.qualification(target, 'a10', display_hz=60)['scene_verified']


def test_fatal_unavailable_target_is_not_relaunched_six_times(tmp_path, monkeypatch):
    m = engine()
    calls = []
    monkeypatch.setattr(m, 'fetch', lambda *args: {'version': 'v1', 'sha256': 'a' * 64})
    monkeypatch.setattr(m.adapters, 'host_state', lambda **kwargs: {})
    def unavailable(target, scenario, *args):
        calls.append(scenario)
        raise RuntimeError('console-unavailable')
    monkeypatch.setattr(m.adapters, 'native', unavailable)
    config = {'output': str(tmp_path / 'raw'), 'public_machine': 'Mac mini (M4)', 'targets': [{'id': 'visr'}]}
    assert m.refresh(config, tmp_path / 'summary.json', tmp_path / 'page.md') == 1
    assert calls == ['c10']


def test_private_qualification_text_cannot_enter_public_conditions():
    target = {'sha256': 'a' * 64, 'qualification': {'sha256': 'a' * 64, 'display_hz': 60,
              'scenarios': {'a10': {'resolution': '/Users/private', 'cap': '60'}}}}
    value = engine().adapters.qualification(target, 'a10')
    assert '/Users' not in str(value) and not value['scene_verified']


def test_routed_visr_uses_the_bundle_built_in_this_worktree():
    m = engine()
    config = {'routed_visr': 'a' * 40, 'targets': [{'id': 'visr', 'app': '/stale/VISR.app', 'version': 'old'}]}
    m.bind_routed_visr(config)
    assert config['targets'][0]['app'] == str(m.ROOT / 'build/macos/app-native/host/Release/VISR.app')
    assert config['targets'][0]['version'] == 'main'
    assert config['targets'][0]['source'] == 'a' * 9
    assert config['targets'][0]['release_kind'] == 'pre-release main build'


def test_routed_runner_failure_cannot_import_previous_summary(tmp_path, monkeypatch):
    from types import SimpleNamespace
    m = engine()
    local = tmp_path / 'transfer'
    local.mkdir()
    (local / 'summary.json').write_text('{"date":"old"}')
    def command(argv, **kwargs):
        return 'a' * 40 + '\trefs/heads/main\n' if 'ls-remote' in argv else ''
    monkeypatch.setattr(m.adapters, 'run', command)
    monkeypatch.setattr(m.subprocess, 'run', lambda argv, **kwargs: SimpleNamespace(returncode=1 if 'runner' in argv else 0))
    config = {'route': {'router': '/router', 'host': 'dedicated', 'local_scratch': str(local),
                        'remote_scratch': '/remote/scratch'}, 'targets': [{'id': 'visr', 'app': '/stale/app'}]}
    summary = tmp_path / 'summary.json'
    assert m.routed_refresh(config, summary, tmp_path / 'page.md') == 1
    assert not summary.exists()


def test_routed_success_requires_fresh_summary_transfer(tmp_path, monkeypatch):
    from types import SimpleNamespace
    m = engine()
    monkeypatch.setattr(m.adapters, 'run', lambda argv, **kwargs: 'a' * 40 if 'ls-remote' in argv else '')
    monkeypatch.setattr(m.subprocess, 'run', lambda *args, **kwargs: SimpleNamespace(returncode=0))
    config = {'route': {'router': '/router', 'host': 'dedicated', 'local_scratch': str(tmp_path / 'transfer'),
                        'remote_scratch': '/remote/scratch'}, 'targets': []}
    assert m.routed_refresh(config, tmp_path / 'summary.json', tmp_path / 'page.md') == 1


def test_routed_build_uses_fresh_live_main_checkout(tmp_path, monkeypatch):
    from types import SimpleNamespace
    m = engine()
    commands = []
    def git(argv, **kwargs):
        commands.append(argv)
        return 'a' * 40 if 'ls-remote' in argv else ''
    monkeypatch.setattr(m.adapters, 'run', git)
    monkeypatch.setattr(m.subprocess, 'run', lambda argv, **kwargs: commands.append(argv) or SimpleNamespace(returncode=0))
    config = {'route': {'router': '/router', 'host': 'dedicated', 'local_scratch': str(tmp_path / 'transfer'),
                        'remote_scratch': '/remote/scratch'}, 'targets': [{'id': 'visr', 'app': '/old/app'}]}
    m.routed_refresh(config, tmp_path / 'summary.json', tmp_path / 'page.md')
    checkout = next(argv for argv in commands if 'worktree' in argv and 'add' in argv)
    assert checkout[-1] == 'a' * 40
    build = next(argv for argv in commands if '--kind' in argv and 'build' in argv)
    assert build[build.index('perf-compare-refresh-build') + 1].endswith('/build-source')


def test_waits_for_quiet_without_repairing_locked_display(monkeypatch):
    m = engine()
    calls = []
    def state():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError('host-not-quiet')
        return {}
    monkeypatch.setattr(m.adapters, 'host_state', state)
    monkeypatch.setattr(m.time, 'sleep', lambda seconds: None)
    m.wait_quiet(1)
    assert len(calls) == 2
    def locked():
        raise RuntimeError('display-locked')
    monkeypatch.setattr(m.adapters, 'host_state', locked)
    with pytest.raises(RuntimeError, match='display-locked'):
        m.wait_quiet(1)


def test_public_release_metadata_does_not_require_new_github_login(monkeypatch):
    import io
    m = engine()
    def unconfigured(*args, **kwargs):
        raise RuntimeError('To get started with GitHub CLI, please run: gh auth login')
    monkeypatch.setattr(m.adapters, 'run', unconfigured)
    monkeypatch.setattr(m.urllib.request, 'urlopen', lambda *args, **kwargs: io.BytesIO(b'[{"tag_name":"v1","assets":[]}]'))
    assert m.release_metadata('example/project')[0]['tag_name'] == 'v1'


def test_public_fallback_does_not_retry_real_authorization_denial(monkeypatch):
    m = engine()
    monkeypatch.setattr(m.adapters, 'run', lambda *args, **kwargs: (_ for _ in ()).throw(m.adapters.PermissionDenied('gh api: forbidden')))
    with pytest.raises(m.adapters.PermissionDenied):
        m.release_metadata('example/project')


def test_foreground_activation_waits_for_app_transition(monkeypatch):
    m = engine()
    responses = iter(['{"pid":1}', '{"pid":42}'])
    monkeypatch.setattr(m.adapters, 'run', lambda *args, **kwargs: next(responses))
    monkeypatch.setattr(m.adapters.time, 'sleep', lambda *args: None)
    m.adapters.frontmost(42, activate=True)


def test_running_game_load_does_not_count_as_background_contention(monkeypatch):
    m = engine()
    monkeypatch.setattr(m.adapters, 'run', lambda *args, **kwargs: '')
    monkeypatch.setattr(m.adapters.os, 'getloadavg', lambda: (4, 4, 4))
    monkeypatch.setattr(m.adapters, 'thermal', lambda: {'state': 'nominal'})
    assert m.adapters.host_state(check_load=False)['load'] == 4
    snapshots = iter([{1: 0}, {1: 10}])
    monkeypatch.setattr(m.adapters, 'cpu_snapshot', lambda: next(snapshots))
    monkeypatch.setattr(m.adapters.time, 'sleep', lambda *args: None)
    with pytest.raises(RuntimeError, match='host-not-quiet'):
        m.adapters.host_state()


def test_background_cpu_excludes_only_owned_process():
    assert engine().adapters.background_cpu({1: 10, 2: 5}, {1: 70, 2: 5.5}, {1}) == 0.5


def test_background_cpu_includes_process_started_during_window():
    assert engine().adapters.background_cpu({1: 10}, {1: 70, 2: 20}, {1}) == 20


def test_load_average_tail_does_not_reject_currently_quiet_host(monkeypatch):
    m = engine()
    monkeypatch.setattr(m.adapters, 'run', lambda *args, **kwargs: '')
    monkeypatch.setattr(m.adapters.os, 'getloadavg', lambda: (10, 10, 10))
    monkeypatch.setattr(m.adapters, 'thermal', lambda: {'state': 'nominal'})
    snapshots = iter([{1: 0}, {1: 0}])
    monkeypatch.setattr(m.adapters, 'cpu_snapshot', lambda: next(snapshots))
    monkeypatch.setattr(m.adapters.time, 'sleep', lambda *args: None)
    assert m.adapters.host_state()['load'] == 10


def test_baseline_accepts_steady_load_but_rejects_material_increase():
    adapters = engine().adapters
    assert not adapters.background_changed(2.1, 2.0)
    assert adapters.background_changed(2.6, 2.0)
    assert adapters.background_changed(1.1, None)


def test_disabled_safari_is_never_fetched_or_launched(tmp_path, monkeypatch):
    m = engine()
    def forbidden(*args, **kwargs):
        pytest.fail('disabled Safari must not be contacted')
    monkeypatch.setattr(m, 'fetch', forbidden)
    monkeypatch.setattr(m.adapters, 'safari', forbidden)
    monkeypatch.setattr(m.adapters, 'host_state', lambda **kwargs: {})
    config = {'output': str(tmp_path / 'raw'), 'public_machine': 'Mac mini (M4)',
              'cpu_policy': 'baseline', 'targets': [{'id': 'opence-web',
              'unavailable_reason': 'safari-remote-automation-disabled'}]}
    summary = tmp_path / 'summary.json'
    assert m.refresh(config, summary, tmp_path / 'page.md') == 1
    import json
    record = json.loads(summary.read_text())['records'][0]
    assert record['reason'] == 'safari-remote-automation-disabled'
    assert record['machine'] == 'Mac mini (M4)' and record['os'].startswith('macOS')


def test_readiness_requires_a_complete_output_line_instead_of_console_echo():
    ready = engine().adapters.console_ready
    assert not ready('(if (> (list_count (players)) 0) (print "PERF_READY"))\r\n')
    assert not ready('perf_ready')
    assert ready('> (print "PERF_READY")\r\nperf_ready\r\n')


def test_contention_retry_keeps_only_successful_evidence_at_run_root(tmp_path, monkeypatch):
    m = engine()
    calls = []
    def attempt(target, scenario, folder, config):
        calls.append(folder)
        if len(calls) == 1:
            (folder / 'hud.log').write_text('rejected')
            raise RuntimeError('host-not-quiet')
        (folder / 'hud.log').write_text('accepted')
        return {'thermal': 'nominal'}
    monkeypatch.setattr(m.adapters, '_native', attempt)
    assert m.adapters.native({}, 'a10', tmp_path, {'cpu_policy': 'baseline'}) == {'thermal': 'nominal'}
    assert len(calls) == 2
    assert (tmp_path / 'attempt-error.txt').read_text() == 'host-not-quiet'
    assert (tmp_path / 'hud.log').read_text() == 'accepted'
    assert (tmp_path / 'rejected-hud.log').read_text() == 'rejected'


def test_baseline_excludes_game_cpu(monkeypatch):
    m = engine()
    snapshots = iter([{1: 0, 2: 0}, {1: 50, 2: 5}])
    stamps = iter([0, 5])
    monkeypatch.setattr(m.adapters, 'cpu_snapshot', lambda: next(snapshots))
    monkeypatch.setattr(m.adapters.time, 'monotonic', lambda: next(stamps))
    monkeypatch.setattr(m.adapters.time, 'sleep', lambda seconds: None)
    assert m.adapters.sample_background(owned={1}) == 1


def test_native_baseline_cannot_skip_the_quiet_gate_for_active_safari():
    with pytest.raises(ValueError, match='Safari targets to be skipped'):
        engine().validate_config({'cpu_policy': 'baseline', 'targets': [{'id': 'opence-web'}]})


def test_uncapped_display_uses_each_apps_documented_settings():
    m = engine()
    visr = m.adapters.native_display('visr', 'uncapped')
    other = m.adapters.native_display('opence-macos', 'uncapped')
    assert 'frame_rate = "unlimited"' in visr and 'vsync = false' in visr
    assert 'max_fps = -1' in other and 'vsync = false' in other
    assert 'frame_rate' not in other
    assert 'window_size = "640x480"' in visr and 'window_size = "640x480"' in other
    with pytest.raises(ValueError, match='uncapped'):
        m.adapters.native_display('unsupported', 'uncapped')


def test_uncapped_qualification_requires_matching_mode_and_delay():
    m = engine()
    target = {'sha256': 'a' * 64, 'qualification': {'sha256': 'a' * 64, 'display_hz': 60,
              'scenarios': {'a10': {'resolution': '1280×960', 'cap': 'unlimited'}}}}
    assert not m.adapters.qualification(target, 'a10', 60, 'uncapped', 90)['scene_verified']
    target['qualification'].update(frame_mode='uncapped', native_delay_seconds=90)
    assert m.adapters.qualification(target, 'a10', 60, 'uncapped', 90)['scene_verified']
    assert not m.adapters.qualification(target, 'a10', 60, 'uncapped', 0)['scene_verified']


def test_matrix_rejects_unknown_frame_modes_and_invalid_delays():
    m = engine()
    for config in ({'frame_mode': 'anything'}, {'native_delay_seconds': -1}, {'native_delay_seconds': 601}):
        with pytest.raises(ValueError):
            m.validate_config(config)


def test_later_b30_matrix_is_explicit_and_rejects_unknown_maps():
    m = engine()
    m.validate_config({'scenarios': ['b30'], 'native_delay_seconds': 90})
    for scenarios in ([], ['c40'], ['b30', 'b30']):
        with pytest.raises(ValueError):
            m.validate_config({'scenarios': scenarios, 'native_delay_seconds': 90})


def test_uncapped_proof_cannot_claim_a_numeric_cap():
    m = engine()
    target = {'sha256': 'a' * 64, 'qualification': {'sha256': 'a' * 64, 'display_hz': 60,
              'frame_mode': 'uncapped', 'scenarios': {'a10': {'resolution': '1280×960', 'cap': '60'}}}}
    assert not m.adapters.qualification(target, 'a10', 60, 'uncapped')['scene_verified']


def test_active_safari_rejects_native_only_conditions():
    m = engine()
    for change in ({'frame_mode': 'uncapped'}, {'native_delay_seconds': 90}, {'quality_preset': 'matched-stock'}):
        with pytest.raises(ValueError, match='Safari'):
            m.validate_config({'targets': [{'id': 'opence-web'}], **change})


def test_stock_quality_matches_documented_options_and_binds_proof():
    m = engine()
    visr = m.adapters.native_display('visr', 'uncapped', 'matched-stock')
    other = m.adapters.native_display('opence-macos', 'uncapped', 'matched-stock')
    assert 'shadow_map_size = 128' in visr and 'shadow_resolution = 128' in other
    assert 'effect_resolution = "xbox"' in visr and 'model_lod = "auto"' in visr
    for text in (visr, other):
        assert 'anti_aliasing = "off"' in text and 'high_res_hud = false' in text
        assert 'high_res_text = false' in text
    target = {'sha256': 'a' * 64, 'qualification': {'sha256': 'a' * 64, 'display_hz': 60,
              'scenarios': {'a10': {'resolution': '1280×960', 'cap': '60'}}}}
    assert not m.adapters.qualification(target, 'a10', 60, quality_preset='matched-stock')['scene_verified']
    target['qualification']['quality_preset'] = 'matched-stock'
    assert m.adapters.qualification(target, 'a10', 60, quality_preset='matched-stock')['scene_verified']
    assert not m.adapters.qualification(target, 'a10', 60, quality_preset='matched-stock', warmup_seconds=30)['scene_verified']


def test_native_matrix_excludes_an_individually_qualified_wrong_size(tmp_path, monkeypatch):
    m = engine()
    monkeypatch.setattr(m, 'fetch', lambda *args: {'version': 'v1', 'sha256': 'a' * 64})
    monkeypatch.setattr(m.adapters, 'host_state', lambda **kwargs: {})
    def measure(target, scenario, folder, config):
        (folder / 'hud.log').write_text('metal-HUD: 1,0,0,' + ','.join(['16', '1'] * 4000))
        return {'scene_verified': True, 'resolution': '1280×720', 'cap': '60', 'thermal': 'nominal'}
    monkeypatch.setattr(m.adapters, 'native', measure)
    config = {'output': str(tmp_path / 'raw'), 'public_machine': 'Mac mini', 'targets': [{'id': 'visr'}]}
    assert m.refresh(config, tmp_path / 'summary.json', tmp_path / 'page.md') == 1
    import json
    summary = json.loads((tmp_path / 'summary.json').read_text())
    assert not summary['records'][0]['runs']
    assert summary['records'][0]['reason'] == 'resolution-mismatch'


def test_release_route_builds_the_tag_with_its_build_number(monkeypatch):
    m = engine()
    sha = 'b' * 40
    monkeypatch.setattr(m.adapters, 'run', lambda argv, **kwargs:
                        f"{'c' * 40}\trefs/tags/visr-v0.5.1\n{sha}\trefs/tags/visr-v0.5.1^{{}}\n")
    with pytest.raises(ValueError, match='build number'):
        m.routed_source({'ref': 'refs/tags/visr-v0.5.1'})
    with pytest.raises(ValueError, match='release tag'):
        m.routed_source({'ref': 'refs/heads/feature'})
    ref, live, build, identity = m.routed_source({'ref': 'refs/tags/visr-v0.5.1', 'build_number': '20261026.31927'})
    assert live == sha and identity['source'] == 'b' * 9
    assert identity['version'] == '0.5.1' and identity['release_kind'] == 'release'
    assert build[build.index('--marketing-version') + 1] == '0.5.1'
    assert build[build.index('--build-number') + 1] == '20261026.31927'
    assert '--native-mac' in build and build[build.index('--pgo') + 1] == 'use'


def test_web_identity_reads_build_commit_and_network_version_from_page_text():
    m = engine()
    text = 'ABOUT\n\nBUILD\n276 (release)\nCOMMIT\nb09a3ea739d6\nNETWORK VERSION\n38\nDISCORD'
    assert m.adapters.web_identity(text) == {
        'version': 'build-276', 'build': '276', 'source': 'b09a3ea73',
        'release_kind': 'hosted web build (release channel)', 'network_version': '38'}
    assert m.adapters.web_identity('no about panel') == {}


def test_corece_uses_its_written_frame_and_stock_settings():
    m = engine()
    uncapped = m.adapters.native_display('corece', 'uncapped', 'matched-stock')
    assert 'frame_limit = 0\nvsync = false\n' in uncapped and 'max_fps = -1' not in uncapped
    assert 'shadow_resolution = 128' in uncapped and 'model_detail = "stock"' in uncapped
    assert 'window_scale = 1' in m.adapters.native_display('corece')


def test_validate_config_accepts_window_keys_and_rejects_unknown_ones():
    m = engine()
    m.validate_config({'windows': ['c10', 'b30']})
    m.validate_config({'windows': ['x70-bridge', 'a50-hangar']})
    for bad in ({'windows': ['c40']}, {'windows': []}, {'windows': ['c10'], 'scenarios': ['b30']},
                {'windows': ['a50-hangar'], 'native_delay_seconds': 90}):
        with pytest.raises(ValueError):
            m.validate_config(bad)


def test_native_display_by_drawable_and_port():
    m = engine()
    small = m.adapters.native_display('visr')
    assert small == m.adapters.native_display('visr', drawable='1280x960')
    assert 'window_scale = 1' in small and 'window_size = "640x480"' in small
    visr = m.adapters.native_display('visr', drawable='2560x1920')
    assert 'window_scale = 2' in visr and 'window_size' not in visr and 'screen_height = 480' in visr
    other = m.adapters.native_display('opence-macos', drawable='2560x1920')
    assert 'window_size = "1280x960"' in other and 'window_scale = 1' in other and 'screen_height = 960' in other
    core = m.adapters.native_display('corece', drawable='2560x1920')  # CoreCE ignores window_size; window_scale is its size key
    assert 'window_scale = 2' in core and 'window_size' not in core
    assert m.adapters.drawable_window('2560x1920') == (1280, 960)
    for bad in ('1920x1080', '', None):
        with pytest.raises(ValueError):
            m.adapters.native_display('visr', drawable=bad)
    m.validate_config({'drawable': '2560x1920'})
    with pytest.raises(ValueError):
        m.validate_config({'drawable': '640x480'})


def test_console_windows_are_not_measured_on_a_target_without_a_console(tmp_path, monkeypatch):
    m = engine()
    calls = []
    monkeypatch.setattr(m, 'fetch', lambda *args: {'version': 'v1', 'sha256': 'a' * 64})
    monkeypatch.setattr(m.adapters, 'host_state', lambda **kwargs: {})

    def unavailable(target, scenario, *args):
        calls.append(scenario)
        raise RuntimeError('console-unavailable')
    monkeypatch.setattr(m.adapters, 'native', unavailable)
    config = {'output': str(tmp_path / 'raw'), 'public_machine': 'Mac mini (M4)', 'windows': ['x70-bridge', 'c10'],
              'targets': [{'id': 'visr', 'console': False}]}
    m.refresh(config, tmp_path / 'summary.json', tmp_path / 'page.md')
    assert calls == ['c10']
    [record] = json.loads((tmp_path / 'summary.json').read_text())['records']
    assert record['window_status'] == {'x70-bridge': {'status': 'not_measured', 'reason': 'no unattended console'}}


def test_a_pinned_tag_selects_that_release_not_the_newest():
    m = engine()
    releases = [{'tag_name': 'build-46', 'assets': [{'name': 'a.dmg'}]}, {'tag_name': 'build-44', 'assets': [{'name': 'a.dmg'}]}]
    assert m.select_release(releases, 'a.dmg')[0] == 'build-46'
    assert m.select_release([r for r in releases if r['tag_name'] == 'build-44'], 'a.dmg')[0] == 'build-44'


def test_a_trace_without_frames_repeats_the_round_instead_of_ending_the_target(tmp_path, monkeypatch):
    m = engine()
    calls = []
    monkeypatch.setattr(m, 'fetch', lambda *args: {'version': 'v1', 'sha256': 'a' * 64})
    monkeypatch.setattr(m.adapters, 'host_state', lambda **kwargs: {})

    shims = []

    def native(target, scenario, folder, config):
        calls.append(scenario)
        shims.append(bool(config.get('metal_swap_shim')))
        (folder / 'timeline.json').write_text(json.dumps({'pid': 1, 'traces': [[]]}))
        return {'scene_verified': True, 'resolution': '1280×960', 'cap': 'unlimited'}
    monkeypatch.setattr(m.adapters, 'native', native)
    config = {'output': str(tmp_path / 'raw'), 'public_machine': 'Mac mini (M4)', 'windows': ['c10'], 'native_method': 'metalperftrace',
              'targets': [{'id': 'visr'}]}
    m.refresh(config, tmp_path / 'summary.json', tmp_path / 'page.md')
    # three attempts at round 1 (the original and two repeats), then that window is unavailable and the later rounds skip it
    assert calls == ['c10'] * 3
    assert shims == [False, True, True]  # the repeats time the swap with the shim, not the empty trace
    [record] = json.loads((tmp_path / 'summary.json').read_text())['records']
    assert [x['reason'] for x in record['rejected']] == ['no-intervals', 'no-intervals']
    assert record['window_status'] == {'c10': {'status': 'unavailable', 'reason': 'no frames in the trace'}}


def test_a_trace_with_frames_but_no_gpu_time_repeats_the_round_without_the_shim(tmp_path, monkeypatch):
    m = engine()
    shims = []
    monkeypatch.setattr(m, 'fetch', lambda *args: {'version': 'v1', 'sha256': 'a' * 64})
    monkeypatch.setattr(m.adapters, 'host_state', lambda **kwargs: {})
    frames = [{'Start Mach Continuous Time': i * 0.0167, 'Duration MCT Seconds': 0.0167} for i in range(4000)]
    layer = {'Layer ID': 1, 'On-Glass Drawable Timeline': frames, 'Configuration Timeline': [{'Width (pixels)': 1280, 'Height (pixels)': 960}]}

    def native(target, scenario, folder, config):
        shims.append(bool(config.get('metal_swap_shim')))
        (folder / 'timeline.json').write_text(json.dumps({'pid': 1, 'traces': [[{'PID': 1, 'Layers': [layer]}]]}))
        return {'scene_verified': True, 'resolution': '1280×960', 'cap': 'unlimited'}
    monkeypatch.setattr(m.adapters, 'native', native)
    config = {'output': str(tmp_path / 'raw'), 'public_machine': 'Mac mini (M4)', 'windows': ['c10'], 'native_method': 'metalperftrace',
              'targets': [{'id': 'visr'}]}
    m.refresh(config, tmp_path / 'summary.json', tmp_path / 'page.md')
    # round 1 is tried three times without the shim (it has no GPU time at all), then kept with a capture-failure note
    assert shims[:3] == [False, False, False]
    [found] = list(tmp_path.rglob('errors.json'))
    errors = json.loads(found.read_text())
    assert [e['error'] for e in errors if e['scenario'] == 'c10'][:3] == ['no-gpu-time (retrying)', 'no-gpu-time (retrying)', 'no-gpu-time']


def _glft_run(tmp_path, monkeypatch, with_pass):
    m = engine()
    monkeypatch.setattr(m, 'fetch', lambda *args: {'version': 'v1', 'sha256': 'a' * 64})
    monkeypatch.setattr(m.adapters, 'host_state', lambda **kwargs: {})
    swaps = [i * 0.0167 for i in range(4000)]

    def native(target, scenario, folder, config):
        (folder / 'glft-intervals.json').write_text(json.dumps({'intervals_ms': [16.7] * 4000, 'swaps_total': 4000, 'viewport': '1280×960'}))
        if with_pass:
            (folder / 'gpu-pass.json').write_text(json.dumps({'swaps_s': swaps, 'gpu_intervals_s': [[t, t + 0.004] for t in swaps]}))
        return {'scene_verified': True, 'resolution': '1280×960', 'cap': 'unlimited'}
    monkeypatch.setattr(m.adapters, 'native', native)
    config = {'output': str(tmp_path / 'raw'), 'public_machine': 'Mac mini (M4)', 'windows': ['c10'], 'native_method': 'metalperftrace',
              'targets': [{'id': 'chupathingy'}]}
    m.refresh(config, tmp_path / 'summary.json', tmp_path / 'page.md')
    return json.loads((tmp_path / 'summary.json').read_text())['records'][0]


def test_an_opengl_window_with_a_covering_gpu_pass_gets_gpu_time_from_glgpu(tmp_path, monkeypatch):
    record = _glft_run(tmp_path, monkeypatch, with_pass=True)
    assert abs(record['runs'][0]['metrics']['gpu_p50_ms'] - 4.0) < 0.01 and not record.get('no_gpu')


def test_an_opengl_window_without_a_gpu_pass_is_tagged_not_failed(tmp_path, monkeypatch):
    record = _glft_run(tmp_path, monkeypatch, with_pass=False)
    assert record['no_gpu'] == {'c10': 'not-yet-captured'} and 'gpu_p50_ms' not in record['runs'][0]['metrics']
    assert not list(tmp_path.rglob('errors.json')) or all(e['error'] != 'no-gpu-time' for f in tmp_path.rglob('errors.json') for e in json.loads(f.read_text()))


def test_corece_and_halo_og_size_their_window_by_scale_and_halo_og_has_uncapped_stock_settings():
    m = engine()
    for port in ('corece', 'halo-og'):
        big = m.adapters.native_display(port, 'uncapped', 'matched-stock', '2560x1920')
        assert 'window_scale = 2' in big and 'window_size' not in big and 'frame_limit = 0' in big and 'vsync = false' in big
        assert 'render_height = 0' in big
    assert 'shadow_resolution' not in m.adapters.native_display('halo-og', 'uncapped', 'matched-stock', '2560x1920')
    assert 'shadow_resolution = 128' in m.adapters.native_display('corece', 'uncapped', 'matched-stock', '2560x1920')


def test_timing_method_falls_back_to_the_metal_swap_shim_only_on_repeats():
    import adapters
    base = {'native_method': 'metalperftrace'}
    assert adapters.timing_method({'id': 'visr'}, base) == 'metalperftrace'
    assert adapters.timing_method({'id': 'visr'}, {**base, 'metal_swap_shim': True}) == 'glft-metal'
    assert adapters.timing_method({'id': 'chupathingy'}, {**base, 'metal_swap_shim': True}) == 'glft'


def test_bundle_identity_prefers_dev_description(tmp_path):
    import plistlib

    app = tmp_path / 'VISR.app'
    (app / 'Contents').mkdir(parents=True)
    info = app / 'Contents/Info.plist'
    values = {'CFBundleShortVersionString': '0.6.3', 'CFBundleVersion': '123',
              'VISRBuildDescription': '0.6.3-dev (123456789+)'}
    info.write_bytes(plistlib.dumps(values))
    assert engine().bundle_identity(app) == {'version': '0.6.3-dev (123456789+)', 'build': '123'}
    del values['VISRBuildDescription']
    info.write_bytes(plistlib.dumps(values))
    assert engine().bundle_identity(app) == {'version': '0.6.3', 'build': '123'}
