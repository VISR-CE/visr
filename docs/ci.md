# Continuous integration

Pull requests and pushes to `main` run the portable tooling suite on Ubuntu
24.04 with Python 3.11 and 3.14. Shared source and build changes also compile
a complete 32-bit x86 Linux release in an Arch container, then check its ELF
header and the recorded network format. The Apple workflow runs native
regressions and builds on ARM64 `macos-26` on pushes to `main` and
`release/**` and on non-draft pull requests into `main`, skipping changes to
Markdown, `docs/`, `research/`, the site and Pages tooling, and the other
workflows. These workflows can also be started manually. New pushes cancel
older runs for the same branch, except on `main` and `release/**`.

The PR jobs use read-only repository permissions and do not require signing
identities, Apple accounts, cloud containers or repository secrets. Checkout
credentials are not persisted. They do not install or launch an app on a
physical device. Branch protection and required status checks are repository
settings; adding these files does not configure them.

## Test inventory

| Existing target | Runner and dependencies | Automation and coverage |
| --- | --- | --- |
| Top-level `tools/test_*.py` unit tests for build helpers, guest embedding, bridges, Mac runner orchestration, texture policy, profiles, settings, routes, replay formats and shader lists | Ubuntu, Python, pytest, jsonschema, C compiler, OpenSSL | PR gate in `Tooling / portable`; synthetic fixtures and mocked launch paths. Does not launch a simulator, game or network broker. |
| `test_bmp_files.py`, `test_cache_file_formats.py` | Ubuntu, clang | PR gate; compiles the real parsers and tests generated malformed/valid inputs. Retail map cases keep their existing missing-asset skips. |
| `test_data_pack.py`, `test_profile_newer.py` | Ubuntu, C compiler | PR gate; compiles shared validators and tests Ed25519 with temporary test keys. No production signing keys. |
| `test_linux_port.py` | Ubuntu, clang, 32-bit libc headers, `nm` | PR gate for tooling and header/link probes. Tests requiring a configured complete build or maps retain their explicit existing skips. |
| `test_cinematic_titles.py` | Ubuntu, clang, 32-bit C runtime, pinned pytest | Targeted PR and `main` push gate for the extracted `cinematic_render` function. The cinematic harness validation branch also runs it on push. Its stereo film-bar and prompt HUD checks include negative controls. |
| `test_death_timing.py`, `test_light_storage.py` | Ubuntu, clang, lld, x86 32-bit ELF execution | PR gate as standalone programs, including ordinary/full-LTO storage links. These programs are not pytest test functions. `test_death_timing.py` also runs on macOS, in `ci_test.py --apple`. `test_text_scale_clip.py`, the third standalone program, compiles through `xcrun` and runs only there. |
| `ci_build.py linux release` | Ubuntu 24.04, Arch container with clang/lld, 32-bit glibc and SDL3 | PR and `main` push gate for changes to shared source, port, build tools or its workflow. Compiles and links the complete native Linux game, verifies an ELF32 x86 executable, and runs the recorded network format, signed lobby, Unicode line-break, orphaned-sound, co-op queue-reset and Monitor-scaling probes. No game data or game launch. |
| `settings_schema.py --check`, `profile_check.py`, `profile_catalog_check.py` | Ubuntu, Python 3.11+ | PR gate for generated schema/reference drift and shipped profile/catalog policy. `test_profile_check.py` and `test_route_check.py` also execute their assertions during pytest collection. |
| `tools/ios_test.py` | ARM64 macOS, Xcode, Homebrew LLVM/lld, SDL3, pkgconf | Existing PR gate in `iOS / apple`, run once. Guest ABI, layout, memory, audio handoff, config/profile/data pack, network, timing, stereo math, capture/replay validators, sanitizers, XISO parser and Metal compilation probes. Uses synthetic inputs, not game maps. |
| The files in `APPLE_PROBES` of `ci_test.py` | macOS, `xcrun`, SDL3 where needed | Run by `ios_test.py`; excluded from the Ubuntu target because they invoke Apple's compiler driver. `ios_test.py` runs a file with test functions through `run_tests.py`, which does not need pytest and runs every test in it. `ci_test.py` ends by naming the files it did not run and the command that runs them. |
| `ci_test.py --apple` | ARM64 macOS, Xcode, uv | PR gate in the `iOS` steps of `iOS / apple`. Runs `APPLE_FILES` of `ci_test.py`: the test files with a Mac-only skip that no other step of the job runs. Then runs the standalone programs that are not in `LINUX_ONLY`. A skip fails the step, and `test_every_test_runs.py` fails when a file with a Mac-only skip is missing from the list. |
| `ci_test.py --guest-build` | ARM64 macOS, Homebrew LLVM, a guest build in `build/ios/guest` | PR gate in the `iOS` steps of `iOS / apple`, right after the device build. Runs `GUEST_BUILD_TESTS` of `ci_test.py`: the tests that compile or read the guest's objects and skip without a build. A skip fails the step. |
| `bink_test.py --if-present` | macOS, Xcode | Existing native gate compiles the decoder. Movie decoding is unavailable without a legally supplied movie/disc image; successful compilation does not establish decoding coverage. |
| `ios_build.py --unsigned` and `--simulator`, with iOS/tvOS/visionOS selectors | ARM64 macOS, Xcode device and simulator SDKs, Homebrew build dependencies | Existing automatic builds and artifacts for all three platforms. iOS and tvOS fail the workflow on error. The visionOS steps keep their pre-existing advisory `continue-on-error` until a successful hosted run is reviewed and the policy is changed. |
| `ios_build.py --mac` | ARM64 macOS, Xcode Mac Catalyst SDK | The Mac Catalyst test host (the Mac runner and OpenGL ES reference runs; never shipped). Part of the `iOS` steps; reuses its guest build and tools. Build only, no game launch. |
| `tools/macos_test.py` | ARM64 macOS, Xcode, SDL3, pkgconf | AppKit import publication and rollback, service thread guards and event preservation, and native/mobile window flags. Runs from `ios_test.py` and the `macOS` steps of `iOS / apple`; synthetic inputs, no app launch. |
| `ios_build.py --native-mac --renderer metal` | ARM64 macOS, Xcode macOS SDK | The `macOS` steps of `iOS / apple` build the AppKit host with the shared Apple source cache. Build only, no game launch. |
| `ci_build.py linux debug/release`, `test_linux_port.py`, `tools/harness`, `test_light_storage.py` | Arch container on Ubuntu, multilib clang/lld/SDL3 | `Upstream desktop` workflow: pushes to `main` that change `source` or `port/linux`, `port/runtime` or `port/windows`, weekly, and by hand. Its debug build and hand-picked harness modules remain separate from the release compile gate. |
| `ci_build.py windows debug/release`, `test_light_storage.py` | Windows 2025, LLVM, Visual Studio x86 libraries/SDK, ninja, ccache | The same `Upstream desktop` workflow; it runs after the push, so it is not a PR gate. `test_windows_headers.py` catches some of its failures on other systems. |
| Shader translator golden comparisons, `mac_run.py`, `replay_check.py`, renderer frame comparisons, multiplayer sessions | Controlled Apple hardware, GPU-specific baselines, legally held game assets, recordings and display session | Physical/private validation. Keep outside public Actions. Tests of their parsers and orchestration are in the portable/native suites; rendered output and real synchronization are not. |
| Device benchmarks, cloud-save integration, controller/head tracking, external displays, audio output, thermal/performance measurements | Exact physical device and suitable accounts/peripherals | Attended device validation. Hosted compile/probe success does not replace these checks. |

The portable target collects only the top level of `tools/`, adding new unit
test modules automatically. It leaves out the files in `APPLE_PROBES` and
`STANDALONE` of `ci_test.py`, which other jobs run; `test_every_test_runs.py` fails when a test file is not in any job. It does not recursively
collect `tools/harness`: the `Tooling / harness` job runs `pytest tools/harness/tests` on both Python versions,
which compiles the 32-bit probes. It leaves out only the tests listed, with their reasons, in
`tools/harness/tests/conftest.py`. A test skipped there fails the job unless the same file
lists it in `ALLOWED_SKIPS`.

## Parallel parts

`Tooling / portable` runs as four parts for each Python version, each with
`ci_test.py --linux --shard N/4`. Test files are never split. They are assigned
by the measured seconds in `tools/ci_test_weights.json`; a file not listed there
(any new one) is assigned automatically with a small default weight, so the file
needs an edit only when the parts drift out of balance. The first part also runs
ruff and the checks that are not pytest tests. `tools/test_ci_shards.py` checks
that the parts of the count in `ci.yml` together hold every file exactly once.

The `Tooling / tooling` job depends on `workflows`, every `portable` part and
`harness`. It fails when any of them fails, is canceled or is skipped, so it is
the one name to require for the whole workflow.

## Run the same checks locally

```sh
uv run --no-project --with-requirements tools/requirements-ci.txt python tools/ci_test.py
# On Linux, also exercise the standalone native linker/death probes:
uv run --no-project --with-requirements tools/requirements-ci.txt python tools/ci_test.py --linux
# One of the parts CI runs; without --shard, everything runs:
uv run --no-project --with-requirements tools/requirements-ci.txt python tools/ci_test.py --linux --shard 1/4
# On a Mac, the files that skip themselves on Linux:
uv run --no-project --with-requirements tools/requirements-ci.txt python tools/ci_test.py --apple
# On a Mac with a guest build, the tests that read its objects:
uv run --no-project --with-requirements tools/requirements-ci.txt python tools/ci_test.py --guest-build
python3 tools/ios_test.py
```

`tools/requirements-ci.in` defines test dependencies; `requirements-ci.txt`
pins their transitive versions. Refresh deliberately with:

```sh
uv pip compile --python-version 3.11 --no-header --output-file tools/requirements-ci.txt tools/requirements-ci.in
```

A test that skips itself on Linux fails the portable jobs. Three kinds of skip pass: a file that a step of `iOS /
apple` runs (`APPLE_FILES` and `OTHER_APPLE_RUNS` in `ci_test.py`), a test in `GUEST_BUILD_TESTS`, and a test in
`ALLOWED_SKIPS`, which gives the reason no job can run it. The portable jobs fetch the `visr-v*` tags first, because
the tests that compare a commit with released versions skip without them. A `ci_test.py` run without `--linux` does
not fail on a skip, so a computer that lacks a tool can still run the suite.

The workflow validator runs pinned `actionlint` over every workflow. The
portable jobs upload one JUnit report for each part, including its skip
reasons, for seven days. Apple builds retain their existing unsigned IPA/checksum and simulator
ZIP artifacts for fourteen days. Manual upstream artifacts expire after
three days. Missing expected artifacts fail their upload steps.

## Apple toolchain and cost

The Apple workflow selects
`/Applications/Xcode_26.6.app/Contents/Developer` explicitly and checks the
required SDK paths before building. The [published macOS 26 ARM64 runner
inventory](https://github.com/actions/runner-images/blob/main/images/macos/macos-26-arm64-Readme.md)
lists Xcode 26.6 and iOS, tvOS and visionOS 26.5 device/simulator SDKs as of
October 16, 2026. It does not promise the locally used Xcode 27.2 beta. An
image change that removes the selected version fails clearly; the workflow
does not download a beta Xcode or sign into an Apple account. Native
`ios_test.py` also needs the visionOS SDK for its stereo shader compile.
If the Metal compiler is absent, the job installs Apple's documented
`MetalToolchain` component for the selected Xcode, then verifies it again.

All Apple platforms build in one `apple` job on one runner, in named steps
(`iOS - ...`, `macOS - ...`, `tvOS - ...`, `visionOS - ...`), so checkout, the
source cache and toolchain setup run once. Hosted macOS runners are scarce, and
one job waits in line once instead of four times.
Only downloaded third-party sources are cached (see [Downloads](#downloads)).
Build products, game assets and signing state are not cached. The upstream desktop workflow retains its manual trigger
and compiler caches. There is no new scheduled build or private runner.

## Downloads

Build scripts and workflows download through `tools/fetch.py`.
`tools/downloads.json` pins each file's version and SHA-256 and lists its
sources: a second one only where it serves the identical file, otherwise
`one_source` says why there is none. Every source is tried once, for up to
three rounds, so one website being down does not fail a build.

Verified files are kept in `build/downloads`, which the Apple and Windows
builds cache between runs under a key made from `tools/downloads.json`. A
file is hashed again each time it is used, so a damaged cache entry is
fetched again. SDL's source is a git repository at a pinned commit, because
its release tarball builds a different version string. With `build/downloads`
filled, a local build works offline. The release workflow downloads the same
pinned files without the cache.

To change a version, edit `tools/downloads.json` and the name that uses it;
get the checksum from a file you have checked against the project's own
release. A new SDL pin stops every build folder that still holds the older
SDL tree, with a message to delete it: delete `build/third_party/SDL3` there
and build again. `tools/test_fetch.py` fails when a build script or workflow downloads
any other way, and lists the exceptions with their reasons: package managers
(apt, pacman, Homebrew, uv, Go), Apple's Metal toolchain, the pinned feeds
tree and tools that read live data.

## First hosted run

The first published run must verify both Ubuntu Python versions, the
standalone ELF probes, the Arch container's 32-bit headers and SDL3, the
complete Linux release link and ELF check, Xcode/SDK availability, all seven
Apple builds and their artifact paths. Local validation cannot prove GitHub
image behavior.
Review the visionOS result before proposing removal of its existing
advisory status. Do not treat a skipped missing-map/movie test as a measured
pass or infer real game rendering from a build.

Never upload game maps, disc images, extracted textures/movies, gameplay
captures or private recordings to public CI artifacts. Public jobs produce
synthetic fixtures and app binaries without game data. Signing, App Store
uploads and publication belong to a separately approved release workflow.
