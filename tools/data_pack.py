#!/usr/bin/env python3
"""Build a validated, signed data snapshot offline; this tool never uploads anything.

The seed is a raw 32-byte Ed25519 seed in an owned file with mode 600 (or 400).
Inspect its public key with build/ios/probe/data-pack-sign --public-key SEED.
Only the canonical manifest bytes are signed; its SHA-256 binds the exact payload bytes.
"""
import argparse
import base64
import hashlib
import json
import lzma
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import zlib

if __package__:
    from . import benchmark_catalog
    from . import profile_check
    from . import profile_revision
    from .profile_catalog_check import check_catalog
else:
    import benchmark_catalog
    import profile_check
    import profile_revision
    from profile_catalog_check import check_catalog

ROOT = Path(__file__).resolve().parents[1]
# The device profile feed generation this source's apps read (host_profile.h, HOST_PROFILE_FEED_GENERATION):
# its shards are signed as PROFILE_FEED_DOMAIN:<target> and served from a directory of the same name.
# device-profiles-1 is what 0.4.2 to 0.5.1 read; its path is frozen. device-profiles-2 is what 0.6.0 to 0.6.3 read; it is
# retired: a new shard there would reach 0.6.3, whose duplicate stores quarantine it.
# device-profiles-3 is what 0.6.4 to 0.6.7 read; those builds expired before 0.6.12, so tools/profile_pr.py no longer
# publishes it (tools/pages_asset_overlay.py, RETIRED_PROFILE_DIRECTORIES). device-profiles-4 is what 0.6.8 to 0.6.21 read.
# device-profiles-6 is what the 0.6 line will read from 0.6.22: generation 4's keys and display.effect_limits.
# tools/profile_pr.py records its keys (GENERATIONS), and it is signed once SIGNABLE_PROFILE_GENERATIONS opens it. This
# source reads generation 5, which holds every key.
PROFILE_FEED_GENERATION = 5
PROFILE_FEED_DOMAIN = f"device-profiles-{PROFILE_FEED_GENERATION}"
DEVICE_PROFILE_DOMAINS = ("device-profiles-1", "device-profiles-2", "device-profiles-3", "device-profiles-4", "device-profiles-5",
                          "device-profiles-6")
# The device-profile generations this publisher signs shards for: an explicit set, not every generation up to
# PROFILE_FEED_GENERATION, so a release line's own generation (6 for 0.6.22) opens here while this source reads 5. A
# retired generation (tools/pages_asset_overlay.py, RETIRED_PROFILE_DIRECTORIES: 1, 2 and 3) is never signed again.
SIGNABLE_PROFILE_GENERATIONS = (4, 5)
SIGNABLE_PROFILE_DOMAINS = tuple(f"device-profiles-{generation}" for generation in SIGNABLE_PROFILE_GENERATIONS)
REVISION = profile_revision.NAME
SHADER_INDEX_LIMIT = 65536
SHADER_COMPRESSED_FILE_LIMIT = 4 * 1024 * 1024
SHADER_COMPRESSED_TOTAL_LIMIT = 16 * 1024 * 1024
MAXIMUM_SEQUENCE = 2**53 - 1
# benchmark-catalog-2 (docs/data-packs.md, "Recording catalogs"): the signed payload names one xz stream that holds
# every recording file; host_data_pack.m reads it with Apple's COMPRESSION_LZMA, which decodes this xz container.
RECORDING_ARCHIVE_NAME = "recordings"
RECORDING_ARCHIVE_HEADER = b"visr-recordings-1\n"
RECORDING_ARCHIVE_MAX_RAW = 128 * 1024 * 1024
RECORDING_ARCHIVE_MAX_COMPRESSED = 32 * 1024 * 1024
RECORDING_BLOB_DIRECTORY = "recording-blobs"
# CRC32 and a 16 MiB window: measured against COMPRESSION_LZMA, 6.27 MB for the 0.6.3 catalog (8 MiB 6.36, 64 MiB 6.23).
RECORDING_XZ = dict(format=lzma.FORMAT_XZ, check=lzma.CHECK_CRC32,
                    filters=[{"id": lzma.FILTER_LZMA2, "preset": 9 | lzma.PRESET_EXTREME, "dict_size": 16 * 1024 * 1024}])
RECORDING_MAX_FILES = 160
RECORDING_MAX_FILE_BYTES = 4 * 1024 * 1024
# Match the native route grammar: three streams and two short metadata files per
# route, plus one catalog; include per-file padding/names and both base64 layers.
_RECORDING_ENVELOPE_CONTENT_MAX = benchmark_catalog.MAXIMUM_CASES * (3 * RECORDING_MAX_FILE_BYTES + 2 * 4095) + RECORDING_MAX_FILE_BYTES
_RECORDING_PAYLOAD_MAX = ((_RECORDING_ENVELOPE_CONTENT_MAX + 2) // 3) * 4 + RECORDING_MAX_FILES * 128 + 65536
ENVELOPE_LIMITS = {"profiles": 4 * 1024 * 1024,
                   "recordings": ((_RECORDING_PAYLOAD_MAX + 2) // 3) * 4 + 65536,
                   "shaders": 16 * 1024 * 1024,
                   "latest": 16 * 1024,
                   "framings": 384 * 1024}
FRAMINGS_NAME = "map-framings.json"
FRAMINGS_MAX_BYTES = 256 * 1024
FRAMINGS_COMPATIBILITY = "map-framings-2"
LATEST_NAME = "latest-release.json"
LATEST_MAX_BYTES = 4096
LATEST_PLATFORMS = ("ios", "tvos", "visionos", "macos")
LATEST_VERSION = re.compile(r"(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})")
LEGACY_BUILTIN_SCENES = {"menu", "a10-opening", "b30-beach"}
LEGACY_MAXIMUM_ROUTES = 13
PROFILE_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\.toml")
RECORDING_NAME = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,46}[a-z0-9])?\.(?:input|actions|seeds|route|checks)")


def recording_archive(files):
    """The canonical raw archive: header, then NAME LENGTH, newline, bytes, newline for each file in name order."""
    parts = [RECORDING_ARCHIVE_HEADER]
    for name in sorted(files):
        parts += [f"{name} {len(files[name])}\n".encode("ascii"), files[name], b"\n"]
    return b"".join(parts)


def recording_archive_files(raw):
    """Strict inverse of recording_archive, as the app parses it: ascending unique names, non-empty files, no trailing bytes."""
    if not raw.startswith(RECORDING_ARCHIVE_HEADER):
        raise ValueError("recording archive header is missing")
    offset, files, previous = len(RECORDING_ARCHIVE_HEADER), {}, None
    while offset < len(raw):
        end = raw.find(b"\n", offset)
        line = raw[offset:end].decode("ascii") if end > offset else ""
        match = re.fullmatch(r"([a-z0-9][a-z0-9.-]{0,62}) ([1-9][0-9]{0,6})", line)
        if not match or not snapshot_name_allowed(match[1], "recordings", "benchmark-catalog-2:" + "0" * 64) or (previous is not None and match[1] <= previous):
            raise ValueError("recording archive entry is invalid")
        offset, size = end + 1, int(match[2])
        if raw[offset + size:offset + size + 1] != b"\n" or len(files) >= RECORDING_MAX_FILES or size > RECORDING_MAX_FILE_BYTES:
            raise ValueError("recording archive entry is truncated or too large")
        files[match[1]] = raw[offset:offset + size]
        offset, previous = offset + size + 1, match[1]
    if not files:
        raise ValueError("recording archive is empty")
    return files


def recording_blob_name(digest):
    return f"{RECORDING_BLOB_DIRECTORY}/{digest}.xz"


def compress_recording_archive(raw, directory=None):
    """(xz bytes, descriptor): reuses an already published blob of the same archive, so a republished catalog keeps its
    content address even if a different liblzma would compress it differently."""
    raw_hash = hashlib.sha256(raw).hexdigest()
    compressed = None
    for path in sorted(Path(directory).glob("*.xz")) if directory and Path(directory).is_dir() else []:
        candidate = path.read_bytes()
        try:
            if len(candidate) <= RECORDING_ARCHIVE_MAX_COMPRESSED and hashlib.sha256(lzma.decompress(candidate)).hexdigest() == raw_hash:
                compressed = candidate
                break
        except lzma.LZMAError:
            continue
    if compressed is None:
        compressed = lzma.compress(raw, **RECORDING_XZ)
    if len(raw) > RECORDING_ARCHIVE_MAX_RAW or len(compressed) > RECORDING_ARCHIVE_MAX_COMPRESSED:
        raise ValueError("recording archive exceeds its size limit")
    return compressed, ":".join((raw_hash, str(len(raw)), hashlib.sha256(compressed).hexdigest(), str(len(compressed))))


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")


def helper(name, sources, includes=(), dependencies=(), libraries=()):
    """Build shared C validation/signing code, atomically, without external crypto dependencies."""
    sources = [ROOT / source for source in sources]
    tracked = sources + [ROOT / path for path in dependencies]
    destination = ROOT / "build/ios/probe" / name
    if destination.exists() and all(source.stat().st_mtime <= destination.stat().st_mtime for source in tracked):
        return destination
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{name}-", dir=destination.parent)
    os.close(descriptor)
    try:
        subprocess.run(["cc", "-std=c11", "-D_POSIX_C_SOURCE=200809L", "-D_DARWIN_C_SOURCE=1", "-O1", "-Wall", "-Wextra", "-Werror",
                        *[f"-I{ROOT / path}" for path in includes], *map(str, sources), *libraries, "-o", temporary], check=True)
        os.chmod(temporary, 0o755)
        os.replace(temporary, destination)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return destination


def recording_helper():
    return helper("recording-pack-probe", ["port/ios/tests/recording_pack_probe.c",
        "port/ios/host/host_recording_pack.c", "port/runtime/benchmark_plan.c"], dependencies=[
        "port/ios/host/host_recording_pack.h", "port/runtime/replay_environment.h", "port/runtime/benchmark_plan.h", "port/linux/src/port_profile_keys.h",
        "port/linux/src/config_number_text.h"])


def sign_helper():
    return helper("data-pack-sign", ["tools/data_pack_sign.c", "port/third_party/monocypher/monocypher.c",
        "port/third_party/monocypher/monocypher-ed25519.c"], ["port/third_party/monocypher"], [
        "port/third_party/monocypher/monocypher.h", "port/third_party/monocypher/monocypher-ed25519.h"])


def profile_delivery_helper():
    return helper("profile-delivery-probe", ["port/ios/tests/profile_delivery_probe.c",
        "port/ios/host/host_profile.c", "port/ios/host/host_profile_catalog.c", "port/ios/host/host_profile_delivery.c",
        "port/third_party/tomlc17/tomlc17.c"], ["port/ios/host", "port/third_party/tomlc17"],
        ["port/ios/host/host_profile.h", "port/linux/src/port_profile_keys.h", "port/linux/src/halo_display.h"], libraries=["-lm"])


def device_domain(compatibility):
    """(generation, target) for a device-profiles-N:target identifier this source can sign or verify, else None"""
    if not isinstance(compatibility, str):
        return None
    domain, separator, target = compatibility.partition(":")
    if not separator or domain not in DEVICE_PROFILE_DOMAINS:
        return None
    return int(domain.rsplit("-", 1)[1]), target


def device_profile_key(platform, model, chip=""):
    if not all(isinstance(value, str) and "\0" not in value for value in (platform, model, chip)):
        raise ValueError("invalid hardware identifier")
    result = subprocess.run([str(profile_delivery_helper()), "key", platform, model, chip], capture_output=True, text=True)
    if result.returncode:
        raise ValueError("invalid or noncanonical hardware identifier")
    return result.stdout.strip()


def profile_target_parts(target):
    if not isinstance(target, str) or len(target) > 160:
        raise ValueError("invalid profile target")
    parts = target.split("/")
    if len(parts) != 3:
        raise ValueError("profile target needs platform/model/chip")
    platform, model, encoded = parts
    chip = encoded.replace("-", " ") if platform == "mac" else ""
    if device_profile_key(platform, model, chip) != target:
        raise ValueError("profile target is not canonical")
    return platform, model, chip


def tag_generation(tag):
    """The device-profile feed generation a release tag's apps read, or None for one before device shards."""
    def show(path):
        result = subprocess.run(["git", "-C", str(ROOT), "show", f"{tag}:{path}"], capture_output=True, text=True)
        return result.stdout if result.returncode == 0 else ""
    found = re.search(r"HOST_PROFILE_FEED_GENERATION = (\d+)", show("port/ios/host/host_profile.h"))
    if found:
        return int(found[1])
    return 1 if '"device-profiles-1:"' in show("port/ios/host/host_data_updates.m") else None


def released_validators(generation):
    """[(tag, probe)] for every release whose apps read this generation, each probe built from that tag's own
    profile validator, so a shard is checked by exactly the code that will admit or refuse it."""
    listed = subprocess.run(["git", "-C", str(ROOT), "tag", "--list", "visr-v*"], capture_output=True, text=True, check=True)
    result = []
    for tag in sorted(listed.stdout.split()):
        if tag_generation(tag) != generation:
            continue
        commit = subprocess.run(["git", "-C", str(ROOT), "rev-parse", f"{tag}^{{commit}}"], capture_output=True,
                                text=True, check=True).stdout.strip()
        probe = ROOT / "build/ios/probe/released" / commit / "profile-delivery-probe"
        if not probe.exists():
            probe.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="visr-released-validator-") as temporary:
                archive = subprocess.run(["git", "-C", str(ROOT), "archive", "--format=tar", commit, "--", "port/ios/host",
                    "port/ios/tests/profile_delivery_probe.c", "port/linux/src", "port/third_party/tomlc17"],
                    capture_output=True, check=True).stdout
                subprocess.run(["tar", "--extract", "--directory", temporary], input=archive, check=True)
                tree = Path(temporary)
                sources = [tree / "port/ios/tests/profile_delivery_probe.c", tree / "port/third_party/tomlc17/tomlc17.c",
                           *sorted((tree / "port/ios/host").glob("host_profile*.c"))]
                descriptor, output = tempfile.mkstemp(prefix=".profile-delivery-", dir=probe.parent)
                os.close(descriptor)
                try:
                    subprocess.run(["cc", "-std=c11", "-D_POSIX_C_SOURCE=200809L", "-D_DARWIN_C_SOURCE=1", "-O1", "-w",
                                    f"-I{tree / 'port/ios/host'}", f"-I{tree / 'port/third_party/tomlc17'}",
                                    *map(str, sources), "-lm", "-o", output], check=True)
                    os.chmod(output, 0o755)
                    os.replace(output, probe)
                finally:
                    Path(output).unlink(missing_ok=True)
        result.append((tag, probe))
    return result


def validate_with_released_apps(files, target, generation):
    """Refuse a device shard that any released app of its generation would refuse."""
    platform, model, chip = profile_target_parts(target)
    command = "validate" if generation == 1 else f"validate-{generation}"
    validators = released_validators(generation)
    with tempfile.TemporaryDirectory(prefix="visr-released-shard-") as temporary:
        folder = Path(temporary)
        for name, content in files.items():
            path = folder / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(content)
        for tag, probe in validators:
            result = subprocess.run([str(probe), command, str(folder), platform, model, chip], capture_output=True, text=True)
            if result.returncode:
                raise ValueError(f"{tag} would refuse this device-profiles-{generation} shard: "
                                 + (result.stderr.strip() or "profile snapshot rejected"))
    return [tag for tag, _ in validators]


SHADER_RECORD_SOURCES = ["port/ios/host/host_shader_pack.c", "port/runtime/shader_record.c"]
SHADER_RECORD_HEADERS = ["port/ios/host/host_shader_pack.h", "port/runtime/shader_record.h"]


def shader_pack_probe():
    """The app's shader admission (host_shader_pack.c on the shader_record.h contract), as a command"""
    return helper("shader-pack-probe", ["port/ios/tests/shader_pack_probe.c", *SHADER_RECORD_SOURCES],
                  dependencies=SHADER_RECORD_HEADERS)


def shader_record_tool():
    """tools for shader record files: check, explain, close, canonical, merge, feed, feed-url, fields (docs/data-packs.md)"""
    return helper("shader-record", ["port/ios/tests/shader_record_tool.c", "port/runtime/shader_record_close.c",
                                    *SHADER_RECORD_SOURCES], dependencies=SHADER_RECORD_HEADERS)


def validate_shaders(folder):
    result = subprocess.run([str(shader_pack_probe()), str(folder)], capture_output=True, text=True)
    if result.returncode:
        raise ValueError(result.stderr.strip() or "shader snapshot rejected")


# The oldest release whose app the shader feed must satisfy. Builds 0.6.12-0.6.14 refuse a whole snapshot that
# holds a sampler-type-5 record (their bound is 4), and keep their bundled lists when they do; 0.6.15 and later
# admit it. Raising this floor stops the gate from naming those builds; lowering it must come with a reason
# (docs/data-packs.md, "Shader feed gate").
SHADER_FEED_FLOOR_TAG = "visr-v0.6.15"
# The format the releases from the floor on read, and the formats published since. A build reads feeds of its own
# format alone: a release from before ROLES refuses a pipeline line of 14 fields, so its feed is written in its own
# format by `shader-record feed` and checked against the releases that read that format, and no others. Which
# format a release reads is asked of the release itself (release_shader_format), never listed here
# (docs/data-packs.md, "Shader feed gate").
SHADER_FEED_FLOOR_FORMAT = "shader-lists-2"
# the formats published as a signed index with compressed maps; shader-lists-1 held the files in the envelope
SHADER_INDEX_FORMATS = (SHADER_FEED_FLOOR_FORMAT, "shader-lists-3")
# where the release tags are read from (a test points it at a checkout without tags)
RELEASE_REPOSITORY = ROOT


def shader_feed_name(compatibility, given="shaders.json"):
    """The file a feed of this format is published as, beside the others: the floor's format (and shader-lists-1)
    keeps the name builds have always been given, and every later format is FORMAT.json. The app's rule to the
    letter (host_shader_feed_url in host_shader_pack.c), plain names of at most 63 characters included; a test
    holds the two together. Which formats are published is another question, shader_feed_format's, asked by
    everything that writes or checks a feed."""
    if compatibility in ("shader-lists-1", SHADER_FEED_FLOOR_FORMAT):
        return given
    if not re.fullmatch(r"[a-z0-9-]{1,63}", compatibility):
        raise ValueError(f"not a shader record format's name: {compatibility}")
    return compatibility + ".json"


def shader_feed_url(given, compatibility):
    """The URL of the feed a build of this format reads, from the shader feed URL builds are given (a release
    policy's shader_feed_url, a build's --shader-feed-url): unchanged for the floor's format."""
    directory, separator, name = given.rpartition("/")
    if not separator or not name or "://" not in directory + separator or directory.endswith(":/"):
        raise ValueError("a shader feed URL names a file: " + given)
    return directory + separator + shader_feed_name(compatibility, name)


def release_version(tag):
    found = re.fullmatch(r"visr-v(\d+)\.(\d+)\.(\d+)", tag)
    return tuple(map(int, found.groups())) if found else None


def shader_feed_format(compatibility):
    """The published format whose releases read a feed of this one: itself, or the floor's for shader-lists-1 (the
    same lines in another envelope). A format nothing is published in is refused."""
    wanted = SHADER_FEED_FLOOR_FORMAT if compatibility == "shader-lists-1" else compatibility
    if wanted not in SHADER_INDEX_FORMATS:
        raise ValueError(f"no release reads {compatibility} shader feeds")
    return wanted


def release_shader_format(commit):
    """The shader feed format the app built from this commit reads: its own SHADER_RECORD_FORMAT
    (port/runtime/shader_record.h), or HOST_SHADER_PACK_COMPATIBILITY in the releases from before that header.
    None when the commit has neither."""
    for path, name in (("port/runtime/shader_record.h", "SHADER_RECORD_FORMAT"),
                       ("port/ios/host/host_shader_pack.h", "HOST_SHADER_PACK_COMPATIBILITY")):
        shown = subprocess.run(["git", "-C", str(RELEASE_REPOSITORY), "show", f"{commit}:{path}"], capture_output=True, text=True)
        found = re.search(rf'^[ \t]*#[ \t]*define[ \t]+{name}[ \t]+"([^"]+)"', shown.stdout, re.M) if not shown.returncode else None
        if found:
            return found[1]
    return None


def released_shader_validators(compatibility=None):
    """[(tag, probe, bundled lists folder)] for every release from the floor on, or those of them that read feeds of
    this format (release_shader_format; shader-lists-1 is read as the floor's format: the same lines in another
    envelope): each probe is built from that tag's own shader_pack_probe.c and host_shader_pack.c (and the
    shader_record module, once it has one), and the folder is that tag's bundled port/shader-lists, which is the base
    its app merges a feed onto."""
    listed = subprocess.run(["git", "-C", str(RELEASE_REPOSITORY), "tag", "--list", "visr-v*"], capture_output=True, text=True, check=True)
    minimum = release_version(SHADER_FEED_FLOOR_TAG)
    wanted = None if compatibility is None else shader_feed_format(compatibility)
    tags = sorted((tag for tag in listed.stdout.split() if release_version(tag) and release_version(tag) >= minimum),
                  key=release_version)
    result = []
    for tag in tags:
        commit = subprocess.run(["git", "-C", str(RELEASE_REPOSITORY), "rev-parse", f"{tag}^{{commit}}"], capture_output=True,
                                text=True, check=True).stdout.strip()
        if wanted is not None and release_shader_format(commit) != wanted:
            continue
        cache = ROOT / "build/ios/probe/released" / commit
        probe, lists = cache / "shader-pack-probe", cache / "shader-lists"
        if not probe.exists() or not lists.is_dir():
            cache.mkdir(parents=True, exist_ok=True)
            present = subprocess.run(["git", "-C", str(RELEASE_REPOSITORY), "ls-tree", "-r", "--name-only", commit, "--",
                                      "port/runtime/shader_record.c"], capture_output=True, text=True).stdout.split()
            paths = ["port/ios/host", "port/ios/tests/shader_pack_probe.c", "port/shader-lists", *(["port/runtime"] if present else [])]
            with tempfile.TemporaryDirectory(prefix="visr-released-shaders-") as temporary:
                archive = subprocess.run(["git", "-C", str(RELEASE_REPOSITORY), "archive", "--format=tar", commit, "--", *paths],
                                         capture_output=True, check=True).stdout
                subprocess.run(["tar", "--extract", "--directory", temporary], input=archive, check=True)
                tree = Path(temporary)
                sources = [tree / "port/ios/tests/shader_pack_probe.c", tree / "port/ios/host/host_shader_pack.c"]
                if present:
                    sources.append(tree / "port/runtime/shader_record.c")
                descriptor, output = tempfile.mkstemp(prefix=".shader-pack-", dir=cache)
                os.close(descriptor)
                try:
                    subprocess.run(["cc", "-std=c11", "-D_POSIX_C_SOURCE=200809L", "-D_DARWIN_C_SOURCE=1", "-O1", "-w",
                                    *map(str, sources), "-o", output], check=True)
                    os.chmod(output, 0o755)
                    shutil.rmtree(lists, ignore_errors=True)
                    shutil.copytree(tree / "port/shader-lists", lists)
                    os.replace(output, probe)
                finally:
                    Path(output).unlink(missing_ok=True)
        result.append((tag, probe, lists))
    return result


# The lists every map's warm-up reads before its own (d3d8_device.c, SHADER_LIST_SHARED and
# SHADER_LIST_SHARED_STEREO), and the first feed format whose builds read them: a feed for an earlier format leaves
# them out, since its builds never ask for them. (A snapshot holds at most HOST_SHADER_PACK_MAX_MAPS files, 32; the
# bundle has 23 maps' lists and these.)
# (the names are shader_record.h's SHADER_RECORD_SHARED_LIST and SHADER_RECORD_SHARED_STEREO_LIST;
# tools/test_shader_record.py holds the two together)
SHARED_SHADER_LISTS = ("shared.txt", "shared-stereo.txt")
SHARED_SHADER_LISTS_SINCE = 3


def shader_feed_holds_shared_lists(compatibility):
    number = re.fullmatch(r"shader-lists-(\d+)", compatibility or "")
    return bool(number) and int(number.group(1)) >= SHARED_SHADER_LISTS_SINCE


def shader_feed_files(files, compatibility):
    """The snapshot's files as a feed of this format holds them (`shader-record feed`): for an earlier
    format, the later format's fields are dropped and the records sorted and deduplicated again, and the shared
    lists are left out. A file the format leaves unchanged keeps its bytes."""
    if not shader_feed_holds_shared_lists(compatibility):
        files = {name: content for name, content in files.items() if name not in SHARED_SHADER_LISTS}
    with tempfile.TemporaryDirectory(prefix="visr-shader-feed-") as temporary:
        source, written = Path(temporary) / "in", Path(temporary) / "out"
        source.mkdir()
        for name, content in files.items():
            (source / name).write_bytes(content)
        result = subprocess.run([str(shader_record_tool()), "feed", "--format", compatibility, "--out", str(written),
                                 str(source)], capture_output=True, text=True)
        if result.returncode:
            raise ValueError(result.stderr.strip() or f"shader snapshot cannot be written as {compatibility}")
        converted = {path.name: path.read_bytes() for path in sorted(written.glob("*.txt"))}
    if set(converted) != set(files):
        raise ValueError(f"shader snapshot written as {compatibility} lost or gained a map")
    return {name: converted[name] for name in files}


def validate_shaders_with_released_apps(folder, compatibility, require=True):
    """Refuse a shader snapshot that any release reading feeds of this format would refuse, naming the release and
    the record: each app admits the feed merged onto its own bundled lists, so each is run exactly so. Returns the
    tags that admit it, which is none while no tagged release reads the format. `require` is False only
    where a tagless checkout is expected (tests)."""
    validators = released_shader_validators(compatibility)
    if require:
        present = subprocess.run(["git", "-C", str(RELEASE_REPOSITORY), "tag", "--list", SHADER_FEED_FLOOR_TAG],
                                 capture_output=True, text=True, check=True).stdout.split()
        if not present:
            raise ValueError(f"the floor tag {SHADER_FEED_FLOOR_TAG} is not in this checkout (git fetch --tags)")
    for tag, probe, lists in validators:
        result = subprocess.run([str(probe), str(folder), str(lists)], capture_output=True, text=True)
        if result.returncode:
            raise ValueError(f"{tag} would refuse this shader snapshot: " + (result.stderr.strip() or "shader snapshot rejected"))
    return [tag for tag, _, _ in validators]


def validate_device_profiles(folder, target, generation=1):
    platform, model, chip = profile_target_parts(target)
    command = "validate" if generation == 1 else f"validate-{generation}"
    result = subprocess.run([str(profile_delivery_helper()), command, str(folder), platform, model, chip], capture_output=True, text=True)
    if result.returncode:
        raise ValueError(result.stderr.strip() or "device profile snapshot rejected")


def device_profile_snapshot(folder, platform, model, chip="", generation=1):
    """Publish one target's class, selected model, and conservative inheritance source closure; a generation-2
    shard also carries the sources' revision, which must match them (tools/profile_revision.py)."""
    target = device_profile_key(platform, model, chip)
    folder = Path(folder)
    source = snapshot(folder, "profiles")
    if generation >= 2:
        if REVISION not in source:
            raise ValueError(f"{REVISION} is missing; run tools/profile_revision.py --bump")
        profile_revision.check(folder)
    tables = {name: profile_check.load_toml(folder / name) for name in source if name.endswith(".toml") and "/" not in name}
    # Ask the actual resolver for exact/and_newer precedence; do not recreate it in Python.
    result = subprocess.run([str(profile_delivery_helper()), "select", str(folder), platform, model, chip],
                            capture_output=True, text=True, check=True)
    selected = result.stdout.splitlines()
    selected_model = selected[1] if len(selected) > 1 else ""
    keep = {name for name, table in tables.items() if table["kind"] == "class" and table["match"]["platform"] == platform}
    if selected_model:
        keep.add(selected_model)
    catalog = profile_check.load_toml(folder / "hardware/catalog.toml")
    hardware, fallbacks = [], []
    if not selected_model:
        candidates = [h for h in catalog["hardware"] if h["platform"] == platform and
                      (not h.get("models") or model in h["models"]) and (not h.get("chips") or chip in h["chips"])]
        if candidates:
            current = candidates[0]
            by_id = {h["id"]: h for h in catalog["hardware"]}
            fallbacks = [f for f in catalog["fallback"] if by_id[f["hardware"]]["platform"] == platform and
                         by_id[f["hardware"]].get("tier", 0) <= current.get("tier", 0)]
            identifiers = {current["id"]} | {f["hardware"] for f in fallbacks}
            hardware = [h for h in catalog["hardware"] if h["id"] in identifiers]
            keep.update(f["profile"] for f in fallbacks)
    lines = ["schema = 1", "version = " + json.dumps(catalog["version"])]
    for name, values in (("hardware", hardware), ("fallback", fallbacks)):
        if not values:
            lines.append(name + " = []")
    for name, values in (("hardware", hardware), ("fallback", fallbacks)):
        for table in values:
            lines.append("[[" + name + "]]")
            lines.extend(key + " = " + json.dumps(value, ensure_ascii=True) for key, value in table.items())
    files = {name: source[name] for name in sorted(keep)}
    files["hardware/catalog.toml"] = ("\n".join(lines) + "\n").encode("ascii")
    if generation >= 2:
        files[REVISION] = source[REVISION]
    with tempfile.TemporaryDirectory(prefix="visr-device-profile-") as temporary:
        root = Path(temporary)
        for name, content in files.items():
            path = root / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(content)
        validate_device_profiles(root, target, generation)
    return files


def validate_recordings(folder, compatibility=None):
    result = subprocess.run([str(recording_helper()), str(folder)], capture_output=True, text=True)
    if result.returncode not in (0, 1):
        raise RuntimeError(result.stderr.strip() or "recording validator failed")
    if result.returncode:
        raise ValueError(result.stderr.strip() or "recording snapshot rejected")
    catalog_path = Path(folder) / benchmark_catalog.CATALOG_NAME
    if compatibility and compatibility.startswith(("benchmark-catalog-1:", "benchmark-catalog-2:")):
        benchmark_catalog.load_catalog(folder)
    elif catalog_path.exists():
        raise ValueError("benchmark-catalog.json requires benchmark-catalog-1 or -2 compatibility")
    else:
        # Preserve the exact old-client feed contract in the publisher only. New app code has no built-in case IDs.
        routes = sorted(Path(folder).glob("*.route"))
        if len(routes) > LEGACY_MAXIMUM_ROUTES:
            raise ValueError("benchmark-replay-1 snapshots support at most 13 routes")
        for route in routes:
            scene = route.stem
            for line in route.read_text(encoding="ascii").splitlines():
                if line.startswith("scene = "):
                    scene = line[8:]
                    break
            if scene in LEGACY_BUILTIN_SCENES:
                raise ValueError(f"{route.name}: scene conflicts with a legacy benchmark case")


def validate_profiles(folder):
    tables = {}
    problems = []
    keys = profile_check.profile_keys()
    for path in sorted(folder.glob("*.toml")):
        errors, table = profile_check.check_profile(path, keys)
        if table is not None:
            name = table.get("name")
            if (not isinstance(name, str) or not name or len(name.encode("utf-8")) >= 64
                    or any(ord(character) < 32 or ord(character) == 127 for character in name)):
                errors.append("name must be 1 to 63 UTF-8 bytes without ASCII control characters")
        problems.extend(f"{path.name}: {error}" for error in errors)
        if not errors:
            tables[path.name] = table
    problems.extend(profile_check.check_set(tables))
    problems.extend(check_catalog(folder / "hardware/catalog.toml", tables))
    if (folder / REVISION).exists():
        try:
            profile_revision.read(folder)
        except ValueError as error:
            problems.append(str(error))
    if problems:
        raise ValueError("profile snapshot rejected: " + "; ".join(problems))


def read_regular(directory, name, maximum):
    """Read through the held parent descriptor; never follow a file symlink or block on a FIFO."""
    descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= maximum:
            raise ValueError(f"{name}: not a bounded regular file")
        with os.fdopen(descriptor, "rb", closefd=False) as stream:
            data = stream.read(maximum + 1)
        if len(data) != info.st_size:
            raise ValueError(f"{name}: file changed while reading")
        return data
    finally:
        os.close(descriptor)


def validate_latest_record(data):
    """The latest-release record (docs/data-packs.md, "Latest release record"): two levels of JSON, platform -> version."""
    if not isinstance(data, bytes) or not 0 < len(data) <= LATEST_MAX_BYTES:
        raise ValueError(f"{LATEST_NAME}: not a bounded file")

    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"{LATEST_NAME}: duplicate key")
            result[key] = value
        return result

    try:
        record = json.loads(data.decode("utf-8"), object_pairs_hook=unique)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"{LATEST_NAME}: invalid JSON") from error
    if not isinstance(record, dict) or set(record) != {"schema", "platforms"} or type(record["schema"]) is not int or record["schema"] != 1:
        raise ValueError(f"{LATEST_NAME}: invalid fields")
    platforms = record["platforms"]
    if not isinstance(platforms, dict) or not platforms or not set(platforms) <= set(LATEST_PLATFORMS):
        raise ValueError(f"{LATEST_NAME}: platforms must name at least one of {', '.join(LATEST_PLATFORMS)}")
    for version in platforms.values():
        if not isinstance(version, str) or not LATEST_VERSION.fullmatch(version):
            raise ValueError(f"{LATEST_NAME}: versions must look like 0.6.0")
    return record


def validate_framings_record(data):
    """The framings feed file (docs/data-packs.md, "Map framings"): the map-framing format, keyed only by custom-map hash."""
    if not isinstance(data, bytes) or not 0 < len(data) <= FRAMINGS_MAX_BYTES:
        raise ValueError(f"{FRAMINGS_NAME}: not a bounded file")

    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"{FRAMINGS_NAME}: duplicate key")
            result[key] = value
        return result

    def constant(name):
        raise ValueError(f"{FRAMINGS_NAME}: {name} is not allowed")

    try:
        record = json.loads(data.decode("utf-8"), object_pairs_hook=unique, parse_constant=constant)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"{FRAMINGS_NAME}: invalid JSON") from error
    if __package__:
        from . import map_framing
    else:
        import map_framing
    errors = map_framing.validate(record)
    if errors:
        raise ValueError(f"{FRAMINGS_NAME}: " + "; ".join(errors[:4]))
    for key in record["maps"]:
        if not re.fullmatch(r"blake2b:[0-9a-f]{64}", key):
            raise ValueError(f"{FRAMINGS_NAME}: the feed carries only blake2b:<64 lowercase hex> keys")
    return record


def snapshot_limits(kind):
    if kind == "framings":
        return 1, FRAMINGS_MAX_BYTES, FRAMINGS_MAX_BYTES
    if kind == "latest":
        return 1, LATEST_MAX_BYTES, LATEST_MAX_BYTES
    if kind == "shaders":
        return 32, 4 * 1024 * 1024, 16 * 1024 * 1024
    return ((129, 64 * 1024, 2 * 1024 * 1024) if kind == "profiles"
        else (RECORDING_MAX_FILES, RECORDING_MAX_FILE_BYTES, RECORDING_MAX_FILES * RECORDING_MAX_FILE_BYTES))


def snapshot_name_allowed(name, kind, compatibility=None):
    if not isinstance(name, str):
        return False
    if kind == "latest":
        return name == LATEST_NAME
    if kind == "framings":
        return name == FRAMINGS_NAME
    if kind == "shaders":
        return re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}\.txt", name) is not None
    if kind == "profiles":
        device = device_domain(compatibility)
        if name == REVISION:
            # a profile source folder (no compatibility) or a generation-2 shard; the apps that read
            # device-profiles-1 and the whole-set profiles-1/2 packs refuse it
            return compatibility is None or (device is not None and device[0] >= 2)
        return name == "hardware/catalog.toml" or (device is not None and name == "capacity.toml") or (len(name) < 64 and PROFILE_NAME.fullmatch(name) and name != "device-profile.toml")
    return ((compatibility and compatibility.startswith(("benchmark-catalog-1:", "benchmark-catalog-2:")) and name == benchmark_catalog.CATALOG_NAME)
        or RECORDING_NAME.fullmatch(name))


def snapshot(folder, kind, compatibility=None):
    """Snapshot only allowed files, then validate those exact bytes in a private temporary folder."""
    maximum_files, maximum_file, maximum_total = snapshot_limits(kind)
    files = {}
    descriptor = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for name in sorted(os.listdir(descriptor)):
            if kind == "profiles" and name == "hardware":
                hardware = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
                try:
                    names = sorted(os.listdir(hardware))
                    revision = snapshot_name_allowed(REVISION, kind, compatibility)
                    # The whole-set profiles-1/2 packs predate revisions: sign the profile sources without it, as before.
                    if not revision and compatibility in ("profiles-1", "profiles-2") and "revision.toml" in names:
                        names.remove("revision.toml")
                    if names not in (["catalog.toml"], ["catalog.toml", "revision.toml"]) or (
                            "revision.toml" in names and not revision):
                        raise ValueError("hardware must contain only catalog.toml" + (" and revision.toml" if revision else ""))
                    files["hardware/catalog.toml"] = read_regular(hardware, "catalog.toml", maximum_file)
                    if "revision.toml" in names:
                        files[REVISION] = read_regular(hardware, "revision.toml", profile_revision.LIMIT)
                finally:
                    os.close(hardware)
            else:
                if kind == "profiles":
                    # Repository documentation is never part of a published snapshot. Links are still rejected.
                    if name in ("README.md", "TEMPLATE.toml"):
                        read_regular(descriptor, name, maximum_file)
                        continue
                    allowed = snapshot_name_allowed(name, kind, compatibility)
                else:
                    allowed = snapshot_name_allowed(name, kind, compatibility)
                if not allowed:
                    raise ValueError(f"{name}: file is not allowed in a {kind} snapshot")
                files[name] = read_regular(descriptor, name, maximum_file)
            total = sum(map(len, files.values()))
            if len(files) > maximum_files or total > maximum_total:
                raise ValueError("snapshot exceeds its file count or total size limit")
    finally:
        os.close(descriptor)
    if not files:
        raise ValueError("snapshot is empty")
    with tempfile.TemporaryDirectory(prefix="visr-pack-validate-") as temporary:
        validated = Path(temporary)
        for name, content in files.items():
            target = validated / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        if kind == "latest":
            validate_latest_record(files[LATEST_NAME])
        elif kind == "framings":
            validate_framings_record(files[FRAMINGS_NAME])
        elif kind == "shaders":
            validate_shaders(validated)
        elif kind == "profiles":
            device = device_domain(compatibility)
            if device:
                validate_device_profiles(validated, device[1], device[0])
            else:
                validate_profiles(validated)
        else:
            validate_recordings(validated, compatibility)
        if kind == "profiles" and compatibility == "profiles-1":
            for name in files:
                if name == "hardware/catalog.toml":
                    continue
                profile = profile_check.load_toml(validated / name)
                if "external" in profile or "and_newer" in profile.get("match", {}):
                    raise ValueError("profiles-1 snapshots cannot contain external sections or and_newer rules; publish as profiles-2")
    return files


def atomic_write(path, contents):
    path = Path(path)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(contents)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kind", required=True, choices=("profiles", "recordings", "shaders", "latest", "framings"))
    parser.add_argument("--channel", required=True, choices=("stable", "tester"))
    parser.add_argument("--sequence", required=True, type=int)
    parser.add_argument("--compatibility", required=True)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--released-apps", choices=("require", "skip"), default="require",
                        help="a shader feed is checked against every release from the floor on, built from the tags in "
                             "this checkout (git fetch --tags); skip is for a checkout without tags, such as CI's, "
                             "and never for a feed that is published")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--signing-key", required=True, type=Path)
    parser.add_argument("--notes", default="")
    parser.add_argument("--device-platform")
    parser.add_argument("--device-model")
    parser.add_argument("--device-chip", default="")
    parser.add_argument("--minimum-engine", type=int, default=1)
    parser.add_argument("--maximum-engine", type=int, default=1)
    args = parser.parse_args(arguments)
    if not 1 <= args.sequence <= MAXIMUM_SEQUENCE:
        raise ValueError("sequence must be a positive integer at most 2^53 - 1")
    if args.minimum_engine != 1 or args.maximum_engine != 1:
        raise ValueError("this publisher supports only minimum_engine = maximum_engine = 1")
    signable = ", ".join(f"{domain}:" for domain in SIGNABLE_PROFILE_DOMAINS)
    expected = ("(?:" + "|".join(map(re.escape, SIGNABLE_PROFILE_DOMAINS)) + r"):.+|profiles-[12]" if args.kind == "profiles" else
                "|".join(map(re.escape, ("shader-lists-1", *SHADER_INDEX_FORMATS))) if args.kind == "shaders" else "latest-release-1" if args.kind == "latest" else FRAMINGS_COMPATIBILITY if args.kind == "framings" else r"benchmark-(?:replay-1|catalog-[12]):[0-9a-f]{64}")
    if not re.fullmatch(expected, args.compatibility):
        raise ValueError(f"compatibility must be one of {signable} plus a target, profiles-1 or profiles-2, "
                         "benchmark-replay-1:/benchmark-catalog-1:/benchmark-catalog-2: plus the exact lowercase guest SHA-256, latest-release-1, or map-framings-2")
    if len(args.notes.encode("utf-8")) > 4096:
        raise ValueError("notes must be at most 4096 UTF-8 bytes")
    device = device_domain(args.compatibility) if args.kind == "profiles" else None
    if device:
        platform, model, chip = profile_target_parts(device[1])
        if (args.device_platform is not None and args.device_platform != platform) or (args.device_model is not None and args.device_model != model) or (args.device_chip and args.device_chip != chip):
            raise ValueError("device arguments differ from signed compatibility target")
        files = device_profile_snapshot(args.input, platform, model, chip, device[0])
        checked = validate_with_released_apps(files, device[1], device[0])
        print(f"Released apps that admit this shard: {', '.join(checked) or f'none yet read device-profiles-{device[0]}'}")
    else:
        if args.device_platform or args.device_model or args.device_chip:
            raise ValueError(f"device arguments require a {signable} compatibility")
        files = snapshot(args.input, args.kind, args.compatibility)
        if args.kind == "shaders":
            # a feed is published where the builds of its format look for it
            shader_feed_format(args.compatibility)
            if args.output.name != shader_feed_name(args.compatibility):
                raise ValueError(f"a {args.compatibility} shader feed is published as {shader_feed_name(args.compatibility)}, "
                                 f"not {args.output.name}")
            files = shader_feed_files(files, args.compatibility)
            with tempfile.TemporaryDirectory(prefix="visr-released-shader-snapshot-") as temporary:
                for name, content in files.items():
                    (Path(temporary) / name).write_bytes(content)
                if args.released_apps == "require":
                    checked = validate_shaders_with_released_apps(temporary, args.compatibility)
                    print(f"Released apps that admit this snapshot: {', '.join(checked) or f'none yet read {args.compatibility}'}")
                else:
                    print("Released-app check skipped (--released-apps skip)")
    assets = {}
    if args.kind == "shaders" and args.compatibility in SHADER_INDEX_FORMATS:
        encoded = {}
        compressed_total = 0
        for name, content in files.items():
            compressed = zlib.compress(content, level=9)
            if len(compressed) > SHADER_COMPRESSED_FILE_LIMIT:
                raise ValueError("compressed shader map exceeds its size limit")
            compressed_total += len(compressed)
            digest = hashlib.sha256(compressed).hexdigest()
            assets[digest + ".zlib"] = compressed
            encoded[name] = ":".join((hashlib.sha256(content).hexdigest(), str(len(content)), digest, str(len(compressed))))
        if compressed_total > SHADER_COMPRESSED_TOTAL_LIMIT:
            raise ValueError("compressed shader maps exceed total size limit")
        payload = canonical({"files": encoded})
    elif args.kind == "recordings" and args.compatibility.startswith("benchmark-catalog-2:"):
        compressed, descriptor = compress_recording_archive(recording_archive(files), args.output.parent / RECORDING_BLOB_DIRECTORY)
        assets[recording_blob_name(descriptor.split(":")[2])] = compressed
        payload = canonical({"files": {RECORDING_ARCHIVE_NAME: descriptor}})
    else:
        payload = canonical({"files": {name: base64.b64encode(content).decode("ascii") for name, content in files.items()}})
    manifest = canonical({"schema": 1, "kind": args.kind, "channel": args.channel, "sequence": args.sequence,
        "minimum_engine": args.minimum_engine, "maximum_engine": args.maximum_engine,
        "compatibility": args.compatibility, "sha256": hashlib.sha256(payload).hexdigest(), "notes": args.notes})
    with tempfile.TemporaryDirectory(prefix="visr-pack-sign-") as temporary:
        manifest_path = Path(temporary) / "manifest.json"
        manifest_path.write_bytes(manifest)
        signature = subprocess.check_output([str(sign_helper()), "--sign", str(args.signing_key), str(manifest_path)])
    if len(signature) != 64:
        raise ValueError("signer returned an invalid Ed25519 signature")
    envelope = canonical({name: base64.b64encode(value).decode("ascii")
        for name, value in (("manifest", manifest), ("signature", signature), ("payload", payload))})
    # the app refuses a larger download before it checks the signature (host_data_pack.m, envelopeLimit)
    if len(envelope) + 1 > ENVELOPE_LIMITS[args.kind] and not assets:
        raise ValueError(f"envelope exceeds the app's {ENVELOPE_LIMITS[args.kind]} byte download limit")
    if assets:
        if len(envelope) + 1 > SHADER_INDEX_LIMIT:
            raise ValueError("index exceeds its download limit")
        # Publish immutable content before the index that references it. Retain old assets
        # so an interrupted publisher never invalidates an already served index.
        for name, content in assets.items():
            destination = (args.output.parent / name).parent if "/" in name else args.output.parent / "shader-maps"
            destination.mkdir(exist_ok=True)
            if destination.is_symlink() or not destination.is_dir():
                raise ValueError("asset directory must be a regular directory")
            atomic_write(destination / Path(name).name, content)
    atomic_write(args.output, envelope + b"\n")
    print(f"Wrote {args.kind} sequence {args.sequence}: {len(files)} files, {len(envelope) + 1} bytes")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        print(f"data_pack: {error}", file=sys.stderr)
        sys.exit(1)
