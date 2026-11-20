"""The multicast entitlement is a capability Apple grants to the project's team only. `tools/ios_build.py` therefore
claims it only for builds that team signs (`multicast_enabled`), CMake adds the key to a generated copy of the entitlements
the target signs with, and the checked-in entitlements files never carry it: a build by another team, which cannot
obtain the capability, must still sign."""

import argparse
import plistlib
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ios_build  # noqa: E402
import release_signing  # noqa: E402

IOS_DIR = Path(__file__).resolve().parent.parent / "port" / "ios"
KEY = release_signing.MULTICAST_ENTITLEMENT


def args(**fields) -> argparse.Namespace:
    base = dict(team=None, app_store_package=None, bundle_id=ios_build.SHIPPING_BUNDLE_ID, multicast=False,
                tvos=False, mac=False, native_mac=False)
    return argparse.Namespace(**{**base, **fields})


@pytest.mark.parametrize("fields,expected", [
    (dict(team="TEAM"), True),
    (dict(app_store_package="x.ipa", team="TEAM"), True),
    (dict(), False),                                           # unsigned or simulator: nothing to claim
    (dict(team="TEAM", bundle_id="com.example.visr"), False),  # another team's bundle ID
    (dict(team="TEAM", bundle_id="com.example.visr", multicast=True), True),
    (dict(multicast=True), True),
    (dict(team="TEAM", tvos=True), False),
    (dict(team="TEAM", multicast=True, tvos=True), False),
    (dict(team="TEAM", mac=True), False),
    (dict(team="TEAM", native_mac=True, multicast=True), False),
])
def test_multicast_is_claimed_only_for_builds_the_project_team_signs(fields: dict, expected: bool) -> None:
    assert ios_build.multicast_enabled(args(**fields)) is expected


@pytest.mark.parametrize("path", sorted(IOS_DIR.glob("*.entitlements")), ids=lambda p: p.name)
def test_checked_in_entitlements_do_not_claim_multicast(path: Path) -> None:
    # a claim here would stop every other team's build from signing; CMake adds it where it applies
    assert KEY not in plistlib.loads(path.read_bytes())


def test_cmake_adds_the_key_to_a_generated_copy_and_defines_the_broadcast_switch() -> None:
    cmake = (IOS_DIR / "CMakeLists.txt").read_text()
    assert "HALO_MULTICAST" in cmake and "VISR-multicast.entitlements" in cmake
    assert "HALO_MULTICAST_ENTITLED=1" in cmake and "NOT HALO_TVOS" in cmake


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
