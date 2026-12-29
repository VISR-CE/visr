#!/usr/bin/env python3
"""Build and run the UIKit menu probe as a small Mac Catalyst app (no game data)."""
import os
import plistlib
import subprocess
from probe_timeouts import APP_PROBE_RUN_SECONDS
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import uikit_probe_app
from probekit import cc

def main():
    ROOT = Path(__file__).resolve().parents[1]
    BUILD = ROOT / 'build/ios/benchmark-menu-probe'
    APP = BUILD / 'BenchmarkMenuProbe.app'
    CONTENTS = APP / 'Contents'
    MACOS = CONTENTS / 'MacOS'
    MACOS.mkdir(parents=True, exist_ok=True)
    SDK = subprocess.check_output(['xcrun', '--sdk', 'macosx', '--show-sdk-path'], text=True).strip()
    # Mac Catalyst: the macOS SDK (xcrun --sdk macosx) with the iOS target and its UIKit frameworks
    cc.build(['port/ios/tests/benchmark_menu_probe.m', 'port/ios/host/host_startup.c',
              'port/ios/host/host_startup_platform.m', 'port/ios/host/host_main_thread.c'],
             output=MACOS / 'BenchmarkMenuProbe', apple=True, sdk='macosx', target='arm64-apple-ios15.0-macabi',
             includes=['port/ios/host', 'port/runtime', 'port/runtime/include'], defines=['HALO_BENCHMARK_CLOUD=1'],
             options=['-fobjc-arc', '-fblocks', '-iframework', f'{SDK}/System/iOSSupport/System/Library/Frameworks',
                      *(part for name in ('UIKit', 'Foundation', 'CoreText', 'CoreGraphics', 'QuartzCore')
                        for part in ('-framework', name))], cwd=ROOT)
    with (CONTENTS / 'Info.plist').open('wb') as output:
        plistlib.dump(dict(CFBundleExecutable='BenchmarkMenuProbe', CFBundleIdentifier='org.visr.tests.benchmark-menu',
                           CFBundleName='BenchmarkMenuProbe', CFBundlePackageType='APPL',
                           LSRequiresIPhoneOS=True, UIApplicationSupportsIndirectInputEvents=True,
                           UIApplicationSceneManifest=dict(UIApplicationSupportsMultipleScenes=False,
                               UISceneConfigurations={'UIWindowSceneSessionRoleApplication': [dict(
                                   UISceneConfigurationName='Default', UISceneDelegateClassName='ProbeDelegate')]})), output)
    subprocess.run(['codesign', '--force', '--sign', '-', str(APP)], check=True)
    result = subprocess.run([str(MACOS / 'BenchmarkMenuProbe')], cwd=ROOT, timeout=APP_PROBE_RUN_SECONDS, capture_output=True, text=True,
                            env={**os.environ, 'DYLD_FRAMEWORK_PATH': '/System/iOSSupport/System/Library/Frameworks'})
    print(result.stdout, end='')
    uikit_probe_app.require_start(result, 'benchmark menu probe')
    if result.returncode != 0:
        sys.stderr.write(result.stderr[-4000:])
        sys.exit(f'benchmark menu probe: exit {result.returncode}')


if __name__ == '__main__':
    main()
