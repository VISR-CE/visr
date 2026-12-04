"""Pages data updates remain signed, path-bound and durable across deployments."""

from email.message import Message
import hashlib
import json
import subprocess

import pytest

from tools import pages_asset_overlay as overlay

PROFILE = "docs/site/packs/tester/profiles/ios/iPhone18,1/_.json"
PROFILE_2 = "docs/site/packs/tester/device-profiles-2/ios/iPhone18,1/_.json"
# (a generation launchable builds read: profiles/ and device-profiles-3/ are retired)
PROFILE_4 = "docs/site/packs/tester/device-profiles-4/ios/iPhone18,1/_.json"
SHADER = "docs/site/packs/tester/shaders.json"
RECORDING = "docs/site/packs/tester/recordings.json"


def test_only_signed_asset_paths_are_admitted():
    assert overlay.allowed_asset(PROFILE) == ("profile", "ios/iPhone18,1/_")
    assert overlay.allowed_asset(PROFILE_2) == ("profile", "ios/iPhone18,1/_")
    assert overlay.allowed_asset(PROFILE_2.replace("/device-profiles-2/", "/device-profiles-3/")) == ("profile", "ios/iPhone18,1/_")
    assert overlay.allowed_asset(PROFILE_2.replace("/device-profiles-2/", "/device-profiles-4/")) == ("profile", "ios/iPhone18,1/_")
    assert overlay.allowed_asset(PROFILE_2.replace("/device-profiles-2/", "/device-profiles-5/")) == ("profile", "ios/iPhone18,1/_")
    assert overlay.allowed_asset(SHADER) == ("shader", None)
    assert overlay.allowed_asset(SHADER.replace("shaders.json", "shader-lists-3.json")) == ("shader", None)
    assert overlay.allowed_asset(RECORDING) == ("recording", None)
    for path in [
        "docs/site/index.html",
        "docs/site/packs/tester/publication.json",
        "docs/site/packs/stable/shaders.json",
        SHADER.replace("shaders.json", "shader-lists-2.json"),
        SHADER.replace("shaders.json", "shader-lists-4.json"),
        PROFILE.replace("iPhone18,1", ".."),
        PROFILE.replace("/_", "/Apple-M4"),
        PROFILE.replace("/profiles/", "/device-profiles-7/"),
        PROFILE.replace("/profiles/", "/shader-maps/"),
    ]:
        with pytest.raises(ValueError):
            overlay.allowed_asset(path)


def test_receipt_rejects_unknown_fields_duplicates_hashes_and_paths():
    good = {"schema": 1, "assets": {RECORDING: "a" * 64}}
    assert overlay.parse_receipt(json.dumps(good).encode()) == good["assets"]
    for bad in [
        b'{"schema":1,"schema":1,"assets":{}}',
        json.dumps({**good, "command": "run"}).encode(),
        json.dumps({"schema": 1, "assets": {RECORDING: "bad"}}).encode(),
        json.dumps(
            {"schema": 1, "assets": {"docs/site/index.html": "a" * 64}}
        ).encode(),
        json.dumps({"schema": 1, "assets": {}}).encode(),
    ]:
        with pytest.raises(ValueError):
            overlay.parse_receipt(bad)


def envelope(domain, sequence, tag):
    return json.dumps(
        {"compatibility": domain, "sequence": sequence, "tag": tag}
    ).encode()


def test_successive_independent_updates_survive_normal_source_deployment(
    tmp_path, monkeypatch
):
    (tmp_path / "docs/site").mkdir(parents=True)
    (tmp_path / "docs/site/index.html").write_text("reviewed main site")
    monkeypatch.setattr(overlay, "ROOT", tmp_path)
    monkeypatch.setattr(overlay, "trusted_source", lambda: "a" * 40)
    monkeypatch.setattr(overlay, "source_assets", lambda: {})
    monkeypatch.setattr(overlay, "verify_asset", lambda path, data: json.loads(data))
    live = {
        PROFILE: envelope("device-profiles-1:ios/iPhone18,1/_", 1, "p1"),
        SHADER: envelope("shader-lists-1", 1, "s1"),
        RECORDING: envelope("benchmark-catalog-1:" + "a" * 64, 1, "r1"),
    }
    initial_source = dict(live)
    monkeypatch.setattr(overlay, "source_assets", lambda: dict(initial_source))
    monkeypatch.setattr(overlay, "live_assets", lambda: dict(live))
    candidate = {}
    monkeypatch.setattr(overlay, "candidate_assets", lambda commit: dict(candidate))
    for i, (path, domain) in enumerate(
        [
            (PROFILE, "device-profiles-1:ios/iPhone18,1/_"),
            (SHADER, "shader-lists-1"),
            (RECORDING, "benchmark-catalog-1:" + "b" * 64),
        ],
        1,
    ):
        candidate.clear()
        candidate[path] = envelope(domain, 2, "update" + str(i))
        result = overlay.stage_site(
            asset_commit="b" * 40, destination=tmp_path / ("stage" + str(i))
        )
        live[path] = candidate[path]
        for name, data in live.items():
            assert (result / name.removeprefix("docs/site/")).read_bytes() == data
    candidate.clear()
    result = overlay.stage_site(destination=tmp_path / "normal-push")
    assert (result / "index.html").read_text() == "reviewed main site"
    for name, data in live.items():
        assert (result / name.removeprefix("docs/site/")).read_bytes() == data
    receipt = json.loads((result / "packs/tester/publication.json").read_bytes())
    assert receipt["assets"] == {
        name: hashlib.sha256(data).hexdigest() for name, data in live.items()
    }
    updated = envelope("benchmark-catalog-1:" + "c" * 64, 3, "legacy-input")
    monkeypatch.setattr(
        overlay.legacy, "overlay", lambda commit: (RECORDING, updated, 3)
    )
    result = overlay.stage_site(
        recording_commit="b" * 40, destination=tmp_path / "legacy-input"
    )
    assert (result / RECORDING.removeprefix("docs/site/")).read_bytes() == updated
    for name in (PROFILE, SHADER):
        assert (result / name.removeprefix("docs/site/")).read_bytes() == live[name]
    candidate[SHADER] = envelope("shader-lists-1", 1, "rollback")
    with pytest.raises(ValueError, match="sequence"):
        overlay.stage_site(asset_commit="b" * 40, destination=tmp_path / "bad")
    assert not (tmp_path / "bad").exists()


def test_live_receipt_hash_missing_asset_and_invalid_signature_fail(monkeypatch):
    raw = envelope("benchmark-catalog-1:" + "a" * 64, 1, "r1")
    receipt = json.dumps(
        {"schema": 1, "assets": {RECORDING: hashlib.sha256(raw).hexdigest()}}
    ).encode()
    responses = {
        overlay.RECEIPT: receipt,
        overlay.MARKER: overlay.MARKER_DATA,
        RECORDING: raw,
    }

    def fetch(path, maximum, **kwargs):
        if path not in responses:
            raise ValueError("missing asset")
        return responses[path]

    monkeypatch.setattr(overlay, "fetch", fetch)
    monkeypatch.setattr(overlay, "verify_asset", lambda path, data: json.loads(data))
    assert overlay.live_assets() == {RECORDING: raw}
    responses[RECORDING] = raw + b" "
    with pytest.raises(ValueError, match="hash"):
        overlay.live_assets()
    responses.pop(RECORDING)
    with pytest.raises(ValueError, match="missing"):
        overlay.live_assets()
    responses[RECORDING] = raw

    def invalid(path, data):
        raise ValueError("invalid signature")

    monkeypatch.setattr(overlay, "verify_asset", invalid)
    with pytest.raises(ValueError, match="signature"):
        overlay.live_assets()


def test_receipt_transition_preserves_live_recording_and_later_missing_receipt_fails(
    monkeypatch,
):
    raw = envelope("benchmark-catalog-1:" + "a" * 64, 1, "r1")
    responses = {overlay.RECEIPT: None, overlay.MARKER: None, RECORDING: raw}
    monkeypatch.setattr(
        overlay, "fetch", lambda path, maximum, **kwargs: responses[path]
    )
    monkeypatch.setattr(overlay, "verify_asset", lambda path, data: json.loads(data))
    assert overlay.live_assets() == {RECORDING: raw}
    responses[overlay.MARKER] = overlay.MARKER_DATA
    with pytest.raises(ValueError, match="receipt is missing"):
        overlay.live_assets()
    responses[overlay.RECEIPT] = b"not json"
    with pytest.raises(ValueError, match="invalid JSON"):
        overlay.live_assets()


def test_real_signed_shaders_and_profile_shards_bind_the_path(tmp_path, monkeypatch):
    from cryptography.exceptions import InvalidSignature
    from tools import release_validation as validation
    from tools.test_release_assets import signed_envelope

    text = (
        "vs 0000000000000001 0 0\nps 2fba1332b14beb55 "
        + "00" * 252
        + "\n"
        + "pipeline 0000000000000001.0.0 2fba1332b14beb55 0 0 0 0 15 15 1 "
        + "00" * 16
        + " 0 0\n"
    )
    shader, _ = signed_envelope(
        monkeypatch, "shaders", "shader-lists-1", {"a10.txt": text.encode()}
    )
    assert overlay.verify_asset(SHADER, shader) == {
        "compatibility": "shader-lists-1",
        "sequence": 1,
    }
    bad = json.loads(shader)
    bad["signature"] = "A" * 86 + "=="
    with pytest.raises((InvalidSignature, ValueError)):
        overlay.verify_asset(SHADER, json.dumps(bad).encode())
    files = validation.packs.data_pack.device_profile_snapshot(
        validation.packs.data_pack.ROOT / "profiles", "ios", "iPhone18,1"
    )
    profile, _ = signed_envelope(
        monkeypatch, "profiles", "device-profiles-1:ios/iPhone18,1/_", files
    )
    assert overlay.verify_asset(PROFILE, profile)["sequence"] == 1
    with pytest.raises(ValueError, match="compatibility"):
        overlay.verify_asset(PROFILE.replace("iPhone18,1", "iPhone18,2"), profile)
    with pytest.raises(ValueError, match="compatibility"):
        overlay.verify_asset(SHADER, profile)


def test_a_shader_feed_is_bound_to_its_formats_path_and_the_maps_to_every_index(tmp_path, monkeypatch):
    """a build of format N fetches a feed of format M: each format's feed has one path, the one its builds derive,
    and the shared maps are exactly those the feeds of all formats name"""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    from tools import data_pack
    from tools import release_validation as validation

    seed = tmp_path / "seed"
    seed.write_bytes(bytes(range(32)))
    seed.chmod(0o600)
    public = Ed25519PrivateKey.from_private_bytes(bytes(range(32))).public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()
    monkeypatch.setattr(validation, "DATA_PACK_PUBLIC_KEY", public)
    pipeline = "pipeline 0000000000000001.0.0 2fba1332b14beb55 0 0 0 0 15 15 1 " + "00" * 16 + " 0 0"
    source = tmp_path / "lists"
    source.mkdir()
    (source / "a10.txt").write_text("vs 0000000000000001 0 0\nps 2fba1332b14beb55 " + "00" * 252 + f"\n{pipeline}\n{pipeline} 4\n")
    (source / "b30.txt").write_text("vs 0000000000000001 0 0\n")
    assets, paths = {}, {}
    for compatibility in data_pack.SHADER_INDEX_FORMATS:
        output = tmp_path / compatibility / data_pack.shader_feed_name(compatibility)
        output.parent.mkdir()
        data_pack.main(["--kind", "shaders", "--channel", "tester", "--sequence", "1", "--compatibility", compatibility,
                        "--input", str(source), "--output", str(output), "--signing-key", str(seed), "--released-apps", "skip"])
        paths[compatibility] = overlay.PREFIX + output.name
        assets[paths[compatibility]] = output.read_bytes()
        for path in (output.parent / "shader-maps").iterdir():
            assets[overlay.PREFIX + "shader-maps/" + path.name] = path.read_bytes()
    assert paths == {"shader-lists-2": SHADER, "shader-lists-3": overlay.PREFIX + "shader-lists-3.json"}
    assert set(overlay.SHADER_FEEDS) == set(paths.values())
    for compatibility, path in paths.items():
        assert overlay.verify_asset(path, assets[path])["compatibility"] == compatibility
        other = next(value for value in paths.values() if value != path)
        with pytest.raises(ValueError, match="filename differs from its signed format"):
            overlay.verify_asset(other, assets[path])
    # b30 is one map in both formats; a10 differs (ROLES dropped for the older builds), so three maps in all
    maps = {path for path in assets if "/shader-maps/" in path}
    indexes = overlay.shader_indexes(assets)
    assert len(maps) == 3 and len(indexes[paths["shader-lists-2"]] & indexes[paths["shader-lists-3"]]) == 1
    overlay.verify_shader_bundle(assets)
    only_new = next(iter(indexes[paths["shader-lists-3"]] - indexes[paths["shader-lists-2"]]))
    with pytest.raises(ValueError):
        overlay.verify_shader_bundle({path: raw for path, raw in assets.items() if path != only_new})
    with pytest.raises(ValueError, match="differ from the signed index"):
        overlay.verify_shader_bundle({path: raw for path, raw in assets.items() if path != paths["shader-lists-3"]})


def test_real_signed_recording_catalog_binds_filename_guest(tmp_path, monkeypatch):
    from tools import data_pack
    from tools.test_benchmark_catalog import _recording, _write_catalog, _cases
    from tools.test_release_assets import signed_envelope

    _recording(tmp_path)
    _write_catalog(tmp_path, _cases())
    domain = "benchmark-catalog-1:" + "a" * 64
    files = data_pack.snapshot(tmp_path, "recordings", domain)
    raw, _ = signed_envelope(monkeypatch, "recordings", domain, files)
    assert overlay.verify_asset(RECORDING, raw)["compatibility"] == domain
    with pytest.raises(ValueError, match="filename"):
        overlay.verify_asset(
            "docs/site/packs/tester/recordings-" + "b" * 64 + ".json", raw
        )


def test_candidate_git_boundary_rejects_parent_site_paths_and_symlinks(monkeypatch):
    source, commit = "a" * 40, "b" * 40
    for key, value in {
        "GITHUB_ACTIONS": "true",
        "GITHUB_REF": "refs/heads/main",
        "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_SHA": source,
        "GITHUB_REPOSITORY": "example/visr",
    }.items():
        monkeypatch.setenv(key, value)
    state = {"path": SHADER, "parent": source, "mode": "100644"}
    raw = envelope("shader-lists-1", 2, "s2")
    calls = []

    def git(*args):
        calls.append(args)
        if args == ("rev-parse", "HEAD"):
            return source.encode()
        if args[0] in {"status", "fetch"}:
            return b""
        if args[0] == "rev-list":
            return (commit + " " + state["parent"]).encode()
        if args[0] == "diff":
            return state["path"].encode() + b"\0"
        if args[0] == "ls-tree":
            return (state["mode"] + " blob " + "c" * 40 + " " + state["path"]).encode()
        if args[:2] == ("cat-file", "-s"):
            return str(len(raw)).encode()
        if args[:2] == ("cat-file", "blob"):
            return raw
        raise AssertionError(args)

    monkeypatch.setattr(overlay.legacy, "git", git)
    monkeypatch.setattr(overlay, "verify_asset", lambda path, data: json.loads(data))
    assert overlay.candidate_assets(commit) == {SHADER: raw}
    assert any(
        x[:5]
        == (
            "fetch",
            "--no-tags",
            "--depth=2",
            "--no-write-fetch-head",
            "https://github.com/example/visr.git",
        )
        for x in calls
    )
    state["parent"] = "d" * 40
    with pytest.raises(ValueError, match="parent"):
        overlay.candidate_assets(commit)
    state["parent"] = source
    state["path"] = "docs/site/index.html"
    with pytest.raises(ValueError, match="asset paths"):
        overlay.candidate_assets(commit)
    state["path"] = SHADER
    state["mode"] = "120000"
    with pytest.raises(ValueError, match="regular"):
        overlay.candidate_assets(commit)


def test_https_fetch_rejects_redirect_and_oversize(monkeypatch):
    import urllib.error

    class Opener:
        def open(self, url, timeout):
            assert url.startswith("https://") and timeout == 45
            raise urllib.error.HTTPError(url, 302, "redirect", Message(), None)

    monkeypatch.setattr(overlay.urllib.request, "build_opener", lambda guard: Opener())
    with pytest.raises(ValueError, match="unavailable"):
        overlay.fetch(RECORDING, 8)

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self, maximum):
            assert maximum == 9
            return b"x" * 9

    monkeypatch.setattr(Opener, "open", lambda *args, **kwargs: Response())
    with pytest.raises(ValueError, match="bounded"):
        overlay.fetch(RECORDING, 8)


def test_first_profile_only_update_emits_valid_metadata_and_survives_redeploy(
    tmp_path, monkeypatch
):
    real_live_assets = overlay.live_assets
    (tmp_path / "docs/site").mkdir(parents=True)
    (tmp_path / "docs/site/index.html").write_text("main site")
    monkeypatch.setattr(overlay, "ROOT", tmp_path)
    monkeypatch.setattr(overlay, "trusted_source", lambda: "a" * 40)
    monkeypatch.setattr(overlay, "source_assets", lambda: {})
    monkeypatch.setattr(overlay, "verify_asset", lambda path, data: json.loads(data))
    recording = envelope("benchmark-catalog-1:" + "a" * 64, 1, "recording")
    profile = envelope("device-profiles-4:ios/iPhone18,1/_", 1, "profile")
    monkeypatch.setattr(overlay, "live_assets", lambda: {RECORDING: recording})
    monkeypatch.setattr(overlay, "candidate_assets", lambda commit: {PROFILE_4: profile})
    first = overlay.stage_site(asset_commit="b" * 40, destination=tmp_path / "first")
    receipt = (first / "packs/tester/publication.json").read_bytes()
    assert overlay.parse_receipt(receipt) == {
        RECORDING: hashlib.sha256(recording).hexdigest(),
        PROFILE_4: hashlib.sha256(profile).hexdigest(),
    }
    assert (
        first / "packs/tester/publication-format.txt"
    ).read_bytes() == overlay.MARKER_DATA
    responses = {
        overlay.RECEIPT: receipt,
        overlay.MARKER: overlay.MARKER_DATA,
        RECORDING: recording,
        PROFILE_4: profile,
    }

    def fetch(path, maximum, **kwargs):
        return responses[path]

    monkeypatch.setattr(overlay, "fetch", fetch)
    # Exercise actual receipt/marker/hash validation on the next source deployment.
    monkeypatch.setattr(overlay, "live_assets", real_live_assets)
    second = overlay.stage_site(destination=tmp_path / "normal")
    assert (second / PROFILE_4.removeprefix("docs/site/")).read_bytes() == profile
    assert (second / RECORDING.removeprefix("docs/site/")).read_bytes() == recording
    responses[overlay.MARKER] = None
    with pytest.raises(ValueError, match="marker is missing"):
        overlay.live_assets()
    responses[overlay.MARKER] = b"wrong"
    with pytest.raises(ValueError, match="marker is missing or invalid"):
        overlay.live_assets()


def test_generation_two_shards_bind_their_directory_and_keep_their_revision(monkeypatch):
    from tools import release_validation as validation
    from tools.test_release_assets import signed_envelope

    data_pack = validation.packs.data_pack
    files = data_pack.device_profile_snapshot(data_pack.ROOT / "profiles", "ios", "iPhone18,1", generation=2)
    profile, _ = signed_envelope(monkeypatch, "profiles", "device-profiles-2:ios/iPhone18,1/_", files)
    revision = overlay.profile_revision.check()
    assert overlay.verify_asset(PROFILE_2, profile) == {
        "compatibility": "device-profiles-2:ios/iPhone18,1/_", "sequence": 1, "revision": revision}
    # each directory admits only its own generation
    with pytest.raises(ValueError, match="compatibility"):
        overlay.verify_asset(PROFILE, profile)
    old_files = data_pack.device_profile_snapshot(data_pack.ROOT / "profiles", "ios", "iPhone18,1")
    old, _ = signed_envelope(monkeypatch, "profiles", "device-profiles-1:ios/iPhone18,1/_", old_files)
    with pytest.raises(ValueError, match="compatibility"):
        overlay.verify_asset(PROFILE_2, old)


def test_a_lower_profile_revision_cannot_replace_a_published_shard(monkeypatch):
    shards = {
        b"new": {"compatibility": "device-profiles-2:ios/iPhone18,1/_", "sequence": 2, "revision": 5},
        b"rollback": {"compatibility": "device-profiles-2:ios/iPhone18,1/_", "sequence": 3, "revision": 4},
        b"next": {"compatibility": "device-profiles-2:ios/iPhone18,1/_", "sequence": 3, "revision": 6},
    }
    monkeypatch.setattr(overlay, "verify_asset", lambda path, data: shards[data])
    with pytest.raises(ValueError, match="revision"):
        overlay.advance(PROFILE_2, b"new", b"rollback")
    overlay.advance(PROFILE_2, b"new", b"next")


def test_a_retired_recording_feed_leaves_the_site_but_other_live_feeds_stay(tmp_path, monkeypatch):
    (tmp_path / "docs/site").mkdir(parents=True)
    retired = sorted(overlay.RETIRED_FEEDS)[0]
    other = "docs/site/packs/tester/recordings-" + "9" * 64 + ".json"
    live = {
        RECORDING: envelope("benchmark-catalog-1:" + "a" * 64, 1, "r"),
        retired: envelope("benchmark-catalog-1:" + "b" * 64, 1, "old"),
        other: envelope("benchmark-catalog-1:" + "9" * 64, 1, "kept"),
    }
    monkeypatch.setattr(overlay, "ROOT", tmp_path)
    monkeypatch.setattr(overlay, "trusted_source", lambda: "a" * 40)
    monkeypatch.setattr(overlay, "verify_asset", lambda path, data: json.loads(data))
    monkeypatch.setattr(overlay, "source_assets", lambda: {RECORDING: live[RECORDING]})
    monkeypatch.setattr(overlay, "live_assets", lambda: dict(live))
    result = overlay.stage_site(destination=tmp_path / "stage")
    assert not (result / retired.removeprefix("docs/site/")).exists()
    assert (result / other.removeprefix("docs/site/")).read_bytes() == live[other]
    receipt = json.loads((result / "packs/tester/publication.json").read_bytes())
    assert retired not in receipt["assets"] and other in receipt["assets"]

def test_retired_profile_generations_leave_the_site_and_generation_four_stays(tmp_path, monkeypatch):
    (tmp_path / "docs/site").mkdir(parents=True)
    shard = "docs/site/packs/tester/device-profiles-2/ios/iPad16,3/_.json"
    # generations 1 and 3 served only builds that expired before 0.6.12
    expired = ("docs/site/packs/tester/profiles/ios/iPad13,4/_.json", "docs/site/packs/tester/device-profiles-3/ios/iPad13,4/_.json")
    frozen = "docs/site/packs/tester/device-profiles-4/ios/iPad13,4/_.json"
    live = {
        RECORDING: envelope("benchmark-catalog-1:" + "a" * 64, 1, "r"),
        shard: envelope("device-profiles-2:ios/iPad16,3/_", 1793231748, "quarantined by 0.6.3"),
        expired[0]: envelope("device-profiles-1:ios/iPad13,4/_", 1, "expired"),
        expired[1]: envelope("device-profiles-3:ios/iPad13,4/_", 1, "expired"),
        frozen: envelope("device-profiles-4:ios/iPad13,4/_", 1, "kept"),
    }
    monkeypatch.setattr(overlay, "ROOT", tmp_path)
    monkeypatch.setattr(overlay, "trusted_source", lambda: "a" * 40)
    monkeypatch.setattr(overlay, "verify_asset", lambda path, data: json.loads(data))
    monkeypatch.setattr(overlay, "source_assets", lambda: {RECORDING: live[RECORDING]})
    monkeypatch.setattr(overlay, "live_assets", lambda: dict(live))
    result = overlay.stage_site(destination=tmp_path / "stage")
    for path in (shard, *expired):
        assert not (result / path.removeprefix("docs/site/")).exists(), path
    assert (result / frozen.removeprefix("docs/site/")).read_bytes() == live[frozen]
    assert (result / RECORDING.removeprefix("docs/site/")).read_bytes() == live[RECORDING]
    receipt = json.loads((result / "packs/tester/publication.json").read_bytes())
    assert not {shard, *expired} & set(receipt["assets"]) and frozen in receipt["assets"]

def test_a_catalog_two_feed_publishes_with_exactly_the_archive_it_names(tmp_path, monkeypatch):
    import data_pack
    import test_data_pack
    guest = "a" * 64
    arguments = test_data_pack.catalog_two_arguments(tmp_path)
    arguments[arguments.index("--compatibility") + 1] = "benchmark-catalog-2:" + guest
    data_pack.main(arguments)
    public = subprocess.check_output([str(data_pack.sign_helper()), "--public-key", str(tmp_path / "seed")]).decode().strip()
    monkeypatch.setattr(overlay.validation, "DATA_PACK_PUBLIC_KEY", public)
    feed = (tmp_path / "recordings-x.json").read_bytes()
    path = "docs/site/packs/tester/recordings-2-" + guest + ".json"
    [blob_file] = (tmp_path / "recording-blobs").iterdir()
    blob = blob_file.read_bytes()
    blob_path = "docs/site/packs/tester/recording-blobs/" + blob_file.name
    assert overlay.allowed_asset(blob_path) == ("recording-blob", None)
    overlay.verify_recording_bundle({path: feed, blob_path: blob})
    overlay.verify_recording_bundle({})
    with pytest.raises(ValueError, match="signed format"):
        overlay.verify_asset("docs/site/packs/tester/recordings-" + guest + ".json", feed)
    with pytest.raises(ValueError, match="missing"):
        overlay.verify_recording_bundle({path: feed})
    with pytest.raises(ValueError, match="differ from the signed indexes"):
        overlay.verify_recording_bundle({blob_path: blob})
    with pytest.raises(ValueError, match="content hash"):
        overlay.verify_asset(blob_path.replace(blob_file.stem, "0" * 64), blob)
    damaged = blob[:-1] + bytes([blob[-1] ^ 1])
    with pytest.raises(ValueError):
        overlay.verify_recording_bundle({path: feed, blob_path: damaged})
