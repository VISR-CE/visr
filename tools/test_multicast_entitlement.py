"""The multicast entitlement is a capability Apple grants to the project's team only. The release passes
`tools/ios_build.py --multicast` for the platforms whose profiles carry it (`release.MULTICAST_PLATFORMS`), CMake adds the
key to a generated copy of the entitlements the target signs with, and the checked-in entitlements files never carry it:
a build by another team, which cannot obtain the capability, must still sign."""

import argparse
import plistlib
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ios_build  # noqa: E402
import release_signing  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
IOS_DIR = ROOT / "port" / "ios"
KEY = release_signing.MULTICAST_ENTITLEMENT


def args(**fields) -> argparse.Namespace:
    base = dict(multicast=False, tvos=False, mac=False, native_mac=False)
    return argparse.Namespace(**{**base, **fields})


@pytest.mark.parametrize("fields,expected", [
    (dict(multicast=True), True),
    (dict(), False),
    (dict(multicast=True, tvos=True), False),
    (dict(multicast=True, mac=True), False),
    (dict(multicast=True, native_mac=True), False),
])
def test_multicast_is_claimed_only_on_request_and_never_for_tvos_or_the_mac(fields: dict, expected: bool) -> None:
    assert ios_build.multicast_enabled(args(**fields)) is expected


@pytest.mark.parametrize("path", sorted(IOS_DIR.glob("*.entitlements")), ids=lambda p: p.name)
def test_checked_in_entitlements_do_not_claim_multicast(path: Path) -> None:
    # a claim here would stop every other team's build from signing; CMake adds it where it applies
    assert KEY not in plistlib.loads(path.read_bytes())


def multicast_plist(tmp_path: Path, base: dict | None) -> dict:
    """The entitlements CMake generates for a multicast build, from `port/ios/Entitlements.cmake` itself."""
    base_file = ""
    if base is not None:
        base_path = tmp_path / "base.entitlements"
        base_path.write_bytes(plistlib.dumps(base))
        base_file = base_path.as_posix()
    output = tmp_path / "VISR-multicast.entitlements"
    script = tmp_path / "generate.cmake"
    script.write_text(f'include("{(IOS_DIR / "Entitlements.cmake").as_posix()}")\n'
                      f'halo_multicast_entitlements("{output.as_posix()}" "{base_file}")\n')
    subprocess.run(["cmake", "-P", str(script)], check=True)
    return plistlib.loads(output.read_bytes())


def test_cmake_adds_the_key_to_a_copy_of_the_signing_entitlements(tmp_path: Path) -> None:
    base = {"com.apple.developer.kernel.extended-virtual-addressing": True,
            "com.apple.developer.icloud-container-identifiers": ["iCloud.example"]}
    assert multicast_plist(tmp_path, base) == {**base, KEY: True}


def test_cmake_writes_the_key_alone_when_the_target_has_no_entitlements(tmp_path: Path) -> None:
    assert multicast_plist(tmp_path, None) == {KEY: True}


@pytest.mark.parametrize("platform", ["ios", "visionos"])
def test_release_profiles_for_ios_and_visionos_must_carry_multicast(platform: str) -> None:
    profile = {"Entitlements": {"com.apple.developer.kernel.extended-virtual-addressing": True,
                                "com.apple.developer.kernel.increased-memory-limit": True}}
    with pytest.raises(ValueError, match="networking.multicast.*regenerate"):
        release_signing.validate_profile_entitlements(profile, platform)
    profile["Entitlements"][KEY] = True
    release_signing.validate_profile_entitlements(profile, platform)


def test_tvos_release_profile_does_not_need_multicast() -> None:
    release_signing.validate_profile_entitlements(
        {"Entitlements": {"com.apple.developer.kernel.extended-virtual-addressing": True}}, "tvos")


def release_build_args(platform: str, monkeypatch: pytest.MonkeyPatch) -> argparse.Namespace:
    """The command the release path runs for one platform, parsed by `tools/ios_build.py`'s own parser. The bundle ID
    is not the shipping one, so a claim keyed on it instead of on the platform would fail here."""
    from tools import release
    from tools.test_release_assets import asset_policy

    monkeypatch.setenv("APPLE_TEAM_ID", "TEAM")
    monkeypatch.setenv("APPLE_BUNDLE_ID", "com.example.other")
    policy = asset_policy()
    manifest = {"version": "0.6.0", "build_number": "20261215.1", "build_policy": policy}
    command = [str(part) for part in release.platform_build_command(platform, manifest, policy, "UUID", Path("pkg"))]
    script = next(index for index, part in enumerate(command) if part.endswith("ios_build.py"))
    return ios_build.build_parser().parse_args(command[script + 1:])


@pytest.mark.parametrize("platform,expected", [("ios", True), ("visionos", True), ("tvos", False), ("macos", False)])
def test_release_builds_claim_multicast_where_the_profile_requires_it(
    platform: str, expected: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Class guard: an entitlement the release profile check demands must also be claimed by the build the release
    path runs, so a release cannot ship an app that lacks broadcast LAN discovery."""
    claimed = ios_build.multicast_enabled(release_build_args(platform, monkeypatch))
    assert claimed is expected
    if platform == "macos":
        return
    target = {"ios": "iOS", "tvos": "tvOS", "visionos": "visionOS"}[platform]
    base = plistlib.loads((IOS_DIR / f"VISR-{target}-extended.entitlements").read_bytes())
    profile = {"Entitlements": {name: value for name, value in base.items() if value is True}}
    if claimed:
        with pytest.raises(ValueError, match=KEY):
            release_signing.validate_profile_entitlements(profile, platform)
    else:
        release_signing.validate_profile_entitlements(profile, platform)
