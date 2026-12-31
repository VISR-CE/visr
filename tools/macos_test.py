#!/usr/bin/env python3
"""Run asset-free native AppKit probes without launching the application."""
from pathlib import Path
import shlex
import subprocess

from probekit import cc

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'build/macos/probe'
# every probe here: the macOS SDK's clang (cc.build's sdk="macosx"), these flags first, then each probe's own
COMMON = ['-O2', '-mmacosx-version-min=14.0', '-DHALO_IOS=1', '-Iport/macos', '-Iport/ios/host', '-Iport/runtime',
          '-Iport/runtime/include', '-Wl,-dead_strip']


def run(*arguments):
    print('+ ' + shlex.join(str(argument) for argument in arguments), flush=True)
    subprocess.run([str(argument) for argument in arguments], cwd=ROOT, check=True)


def mac_probe(name, sources, flags):
    """Build probe `name` from `sources` through cc.build with COMMON and `flags` (no host stubs: these define their
    own boundaries), echo its command as run() does, then run it."""
    sources, flags, output = [str(source) for source in sources], [*COMMON, *map(str, flags)], BUILD / name
    cc.runner_build('macos_test.py', sources, output=output, flags=flags, apple=True, sdk='macosx', cwd=ROOT, echo=True)
    run(output)


def main():
    BUILD.mkdir(parents=True, exist_ok=True)
    sdl_flags = shlex.split(subprocess.check_output(
        ['pkg-config', '--cflags', '--libs', 'sdl3'], text=True))
    objc = ['-fobjc-arc', '-fblocks', '-framework', 'AppKit']
    # Keep the startup probe asset-free; use the production thread, timer, and exit bodies.
    source = (ROOT / 'port/ios/host/host_main.m').read_text()
    crash = (ROOT / 'port/ios/host/host_crash.c').read_text()
    def definition(text, signature):
        start = text.index(signature)
        opening = text.index('{', start)
        depth = 1
        end = opening + 1
        while depth:
            depth += (text[end] == '{') - (text[end] == '}')
            end += 1
        return text[start:end]
    def declaration(name):
        return next(line for line in source.splitlines()
                    if line.startswith('static ') and line.endswith(f' {name};'))
    entered = source.index('    static int entered;')
    entered_end = source.index('    #endif\n    @autoreleasepool', entered)
    (BUILD / 'extra_scene.inc').write_text('\n'.join([
        declaration('extra_scene_pending'),
        declaration('extra_scene_watch'),
        declaration('extra_scene_hop_queued'),
        definition(source, 'void host_extra_scene_restore_watch(void)'),
        definition(source, 'void host_extra_scene_poll(void)'),
        'static int scene_start(void) {\n' + source[entered:entered_end] + '\nreturn 0;\n}',
    ]))
    mac_probe('extra-scene-probe', ['port/ios/tests/extra_scene_probe.m', 'port/ios/host/host_main_thread.c'],
              ['-Wall', '-Wextra', '-Werror', *objc, f'-I{BUILD}', '-framework', 'CoreFoundation'])
    (BUILD / 'game_thread_start.inc').write_text('\n'.join([
        definition(crash, 'int host_crash_thread_install(void)'),
        declaration('exit_begun'),
        definition(source, 'static void exit_once(int code)'),
        definition(source, 'void host_exit(int code)'),
        definition(source, 'static void quit_request(void)'),
        definition(source, 'static void quit_signal(int number)'),
        source[source.index('struct game_thread_start {'):source.index('#endif /* supported game thread startup */')],
    ]))
    for native, tv, name in ((1, 0, 'game-thread-start-probe'),
                            (0, 0, 'ios-game-thread-start-probe'),
                            (0, 1, 'tvos-game-thread-start-probe')):
        mac_probe(name, ['port/ios/tests/game_thread_start_probe.m', 'port/ios/host/host_main_thread.c',
                         'port/ios/host/host_quit_signals.c'],
                  ['-Wall', '-Wextra', '-Werror', f'-DHALO_NATIVE_MAC={native}', f'-DGAME_THREAD_PROBE_TV={tv}', *objc,
                   f'-I{BUILD}', '-framework', 'CoreFoundation'])
    # These include the real implementation and replace only its SDL/file boundaries.
    mac_probe('import-probe', ['tools/macos_import_test.m', 'port/ios/host/host_main_thread.c'],
              ['-DHALO_NATIVE_MAC=1', *objc, '-framework', 'UniformTypeIdentifiers'])
    mac_probe('services-probe', ['tools/macos_services_test.m', 'port/ios/host/host_frame_counter_stats.c',
                                 'port/ios/host/host_main_thread.c', 'port/ios/host/host_startup.c',
                                 'port/ios/host/host_startup_platform.m'],
              ['-DHALO_NATIVE_MAC=1', *objc, '-framework', 'QuartzCore', '-framework', 'CoreGraphics', *sdl_flags])
    run('python3', 'tools/run_tests.py', 'tools/test_menu_display_rate.py')
    mac_probe('shortcuts-probe', ['tools/macos_shortcuts_test.c'], sdl_flags)
    run('python3', 'tools/test_mac_shortcuts.py')
    # Verify both the native overrides and the shared host's original mobile flags.
    for native, name in ((1, 'window-native-probe'), (0, 'window-mobile-probe')):
        mac_probe(name, ['tools/macos_window_test.c', 'port/ios/host/host_config.c', 'port/ios/host/host_main_thread.c',
                   'port/third_party/tomlc17/tomlc17.c'],
                  [f'-DHALO_NATIVE_MAC={native}', '-Iport/third_party/tomlc17', *sdl_flags])


if __name__ == '__main__':
    main()
