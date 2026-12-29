"""tools/fetch.py, and the rule that build scripts and workflows download only through it.

The guard reads scripts line by line for the usual ways to download. It does not see a program named only by a variable,
`gh api`, `docker pull`, .NET's WebClient, what a `uses:` action fetches, Makefiles, or scripts without a known suffix.
An exception counts lines, so swapping one download for another in a listed file is left to review.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
from urllib.parse import urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import fetch, ios_build, ios_guest_build, windows_build  # noqa: E402

GIT = r"\bgit\b.{0,80}?"
DIRECT = {
    # any use of urllib.request, an import included: an opener downloads without `urlopen`
    "python": (r"\burllib\.request\b|\bfrom\s+urllib\s+import\b.*\brequest\b|\b(?:urlopen|urlretrieve|HTTPSConnection)\b"
               r"|\bhttp\.client\b|^\s*(?:import|from)\s+(?:requests|urllib3|httpx|aiohttp)\b"),
    # as a command word, whatever follows it
    "command": r"(?:^|[\s;&|(`'\"/])(?:curl|wget|aria2c)(?=['\"\s]|$)",
    "powershell": r"\b(?:Invoke-WebRequest|Invoke-RestMethod|iwr|Start-BitsTransfer)\b",
    "git": GIT + r"(?:(?<=['\"\s])(?:clone|submodule)(?=['\"\s])|\bremote\W+add\b)|" + GIT + r"\bfetch\b.{0,40}https?://",
    "github": r"\bgh\W+release\W+download\b",
    "cmake": r"\b(?:FetchContent|ExternalProject)|\bfile\s*\(\s*DOWNLOAD\b",
}
# Package managers check what they install and choose their own mirrors. Any workflow may use these.
PACKAGES = {
    "apt": (r"\bapt(?:-get)? install\b|\bci_install\.py apt\b", "Ubuntu's packages, signed, from the runner's own mirror list"),
    "pacman": (r"\bpacman --sync\b", "Arch's packages, signed, from the container's mirror list"),
    "homebrew": (r"\bbrew install\b|\bci_install\.py brew\b", "bottles checked against their formula and served by GitHub's registry"),
    "uv": (r"\buv run\b", "requirements pinned by version; uv retries, and setup-uv caches them"),
    "go": (r"\bgo run\b", "a pinned module checked against Go's checksum database"),
    "xcode": (r"\bxcodebuild -downloadComponent\b", "Apple's Metal toolchain, which only Apple's tool can install"),
}
FORBIDDEN_PACKAGES = r"\b(?:pip3? install|npm (?:ci|install)|npx|cargo install|gem install|choco install|winget install)\b"
# (file, kind) -> how many lines may, and why
EXCEPTIONS = {
    ("tools/feeds_store.py", "python"): (4, "compares with what the feed host serves now, and uploads to it"),
    ("tools/pages_asset_overlay.py", "python"): (2, "reads the feeds and receipt now published, so new ones cannot roll them back"),
    ("tools/pages_recording_overlay.py", "python"): (2, "reads the recording feed now published, so a new one cannot roll it back"),
    ("tools/release_validation.py", "python"): (5, "checks the live feeds and their archives before a release, by signature and signed size"),
    ("tools/visr_feeds_tree.py", "git"): (1, "test data: one pinned commit of a repository on GitHub, with its own cache"),
    ("tools/latest_release.py", "python"): (2, "reads the current release from GitHub's API; live data has no checksum"),
    ("tools/release.py", "python"): (13, "calls the APIs of GitHub, App Store Connect and the release-note model while releasing"),
    ("tools/profile_pr.py", "git"): (2, "pushes pictures to this repository's own assets branch"),
    ("tools/probekit/strict/refresh_lists.py", "command"): (1, "run by hand to remake a committed list; pins its own checksums"),
    ("tools/perf_compare/adapters.py", "python"): (3, "benchmark tool, run by hand; reads live release data"),
    ("tools/perf_compare/refresh.py", "python"): (4, "benchmark tool, run by hand; reads live release data"),
    ("tools/perf_compare/refresh.py", "git"): (1, "benchmark tool, run by hand; fetches this repository"),
    ("tools/perf_compare/refresh.py", "github"): (1, "benchmark tool, run by hand; the newest release is the point"),
    ("tools/perf_compare/sheet_fetch.py", "python"): (2, "benchmark tool, run by hand; reads a live sheet"),
    ("tools/feeds_store.py", "package"): (2, "uploads feeds by hand with Cloudflare's own tool at a pinned version"),
    ("tools/site_og_image.py", "package"): (1, "its docstring names the package it needs; it installs nothing"),
    (".github/workflows/release.yml", "git"): (3, "Homebrew's formulas at a pinned commit, from GitHub"),
}


def scripts(root: Path) -> list[Path]:
    """every build script, tool and workflow; not tests, nor code kept as others wrote it"""
    found = [path for folder in (".github", "tools", "port", "site") for path in (root / folder).rglob("*")
             if path.suffix in (".py", ".sh", ".ps1", ".yml", ".yaml", ".cmake") or path.name == "CMakeLists.txt"]
    found += [*root.glob("*.py"), *root.glob("*.sh")]
    return sorted(path for path in found if not path.name.startswith("test_") and path != root / "tools/fetch.py"
                  and not {"third_party", "tests", "__pycache__"} & set(path.relative_to(root).parts))


def downloads(root: Path) -> dict[tuple[str, str], list[str]]:
    found: dict[tuple[str, str], list[str]] = {}
    patterns = {**DIRECT, "package": FORBIDDEN_PACKAGES}
    for path in scripts(root):
        name = path.relative_to(root).as_posix()
        kinds = dict(patterns)
        if not name.startswith(".github/"):
            kinds.update({kind: pattern for kind, (pattern, _) in PACKAGES.items() if kind != "uv"})
        for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if line.lstrip().startswith(("#", "//")):
                continue
            for kind, pattern in kinds.items():
                if re.search(pattern, line):
                    found.setdefault((name, kind), []).append(f"{name}:{number}: {line.strip()}")
    return found


def test_build_scripts_and_workflows_download_only_through_fetch():
    found = downloads(ROOT)
    extra = [line for key, lines in found.items() if len(lines) > EXCEPTIONS.get(key, (0,))[0] for line in lines]
    assert not extra, "download through tools/fetch.py, or add an exception with its reason:\n" + "\n".join(extra)
    stale = {key: count for key, (count, _) in EXCEPTIONS.items() if len(found.get(key, ())) < count}
    assert not stale, f"these exceptions no longer match anything: {stale}"


def test_every_allowed_package_manager_is_still_used():
    workflows = "\n".join(path.read_text() for path in (ROOT / ".github/workflows").glob("*.yml"))
    assert [kind for kind, (pattern, _) in PACKAGES.items() if not re.search(pattern, workflows)] == []


@pytest.mark.parametrize("name, line", [
    ("tools/x.py", 'subprocess.run(["curl", "-o", path, url])'),
    ("tools/x.py", "data = urllib.request.urlopen(url).read()"),
    ("tools/x.py", 'subprocess.run(["git", "clone", "-q", url])'),
    ("tools/x.py", 'subprocess.run(["brew", "install"]) or os.system("brew install cmake")'),
    ("tools/x.py", "import urllib.request"),
    ("tools/x.py", "from urllib import parse, request"),
    ("tools/x.py", "data = urllib.request.build_opener(NoRedirect()).open(url).read()"),
    ("tools/x.py", "opener = urllib.request.build_opener()"),
    ("tools/x.py", "import requests"),
    ("tools/x.sh", "wget https://example.org/a.zip"),
    ("tools/x.sh", 'wget "$URL"'),
    ("tools/x.sh", "curl $URL > a.zip"),
    ("tools/x.sh", 'curl "$URL" --output a.zip'),
    ("tools/x.sh", "curl \\"),
    ("tools/x.sh", '/usr/bin/curl "${URL}"'),
    (".github/workflows/x.yml", '        run: curl "$URL" | tar xz'),
    (".github/workflows/x.yml", "        run: curl ${{ env.URL }} | tar xz"),
    ("tools/x.sh", "data=$(curl --fail https://example.org/a.zip)"),
    (".github/workflows/x.yml", "        run: curl --location https://example.org/a.zip"),
    (".github/workflows/x.yml", "          Invoke-WebRequest -OutFile a.zip https://example.org/a.zip"),
    (".github/workflows/x.yml", "          pip install something"),
    ("port/ios/CMakeLists.txt", "FetchContent_Declare(sdl URL https://example.org/a.zip)"),
])
def test_the_guard_sees_each_way_to_download(tmp_path, name, line):
    path = tmp_path / name
    path.parent.mkdir(parents=True)
    path.write_text(line + "\n")
    assert downloads(tmp_path)


def test_unpinned_downloads_have_a_reason():
    """The profile runtime matches whichever clang is installed, so its version is not known here. Only a build that
    trains a Windows profile needs it, which no workflow does."""
    callers = {path.relative_to(ROOT).as_posix() for path in scripts(ROOT) if "fetch.unpinned(" in path.read_text(errors="replace")}
    assert callers == {"tools/windows_build.py"}


def test_every_download_is_pinned_and_has_a_second_source_or_a_reason():
    for name, pin in json.loads(fetch.MANIFEST.read_text()).items():
        sources = pin.get("git") or pin["urls"]
        if "git" in pin:
            assert re.fullmatch(r"[0-9a-f]{40}", pin["commit"]) and pin["tag"], name
        else:
            assert re.fullmatch(r"[0-9a-f]{64}", pin["sha256"]), name
        assert all(url.startswith("https://") for url in sources), name
        assert (len({urlsplit(url).hostname for url in sources}) > 1) != bool(pin.get("one_source")), name


def test_every_name_the_builds_use_is_in_the_manifest():
    names = [ios_guest_build.MUSL_ARCHIVE, ios_guest_build.SDL_REPOSITORY, windows_build.SDL_ARCHIVE,
             *(f"khronos/{name}" for name in ios_build.HEADERS)]
    for workflow in (ROOT / ".github/workflows").glob("*.yml"):
        names += re.findall(r"tools/fetch\.py (\S+) --", workflow.read_text())
    assert sorted(names) == sorted(json.loads(fetch.MANIFEST.read_text()))


def test_workflows_cache_the_verified_downloads_not_unpacked_trees():
    for name in ("build.yml", "ios.yml"):
        text = (ROOT / ".github/workflows" / name).read_text()
        assert "path: build/downloads\n" in text and "hashFiles('tools/downloads.json')" in text
        assert "third_party" not in text


GOOD = b"the pinned file"
SOURCES = ["https://one.example/file", "https://two.example/file"]


@pytest.fixture
def pinned(monkeypatch, tmp_path):
    """a manifest with one file, and what each URL serves: bytes, or None for a site that is down"""
    served, asked = {}, []
    manifest = tmp_path / "downloads.json"
    manifest.write_text(json.dumps({"file": {"sha256": hashlib.sha256(GOOD).hexdigest(), "urls": SOURCES}}))
    monkeypatch.setattr(fetch, "MANIFEST", manifest)
    monkeypatch.setattr(fetch, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(fetch, "ROUNDS", (0, 0))

    def transfer(url, target):
        asked.append(url)
        if served.get(url) is None:
            raise fetch.FetchError("down")
        target.write_bytes(served[url])

    monkeypatch.setattr(fetch, "transfer", transfer)
    return served, asked


@pytest.mark.parametrize("first", [None, b"an error page"])
def test_a_source_that_is_down_or_wrong_gives_way_to_the_next(pinned, first):
    served, asked = pinned
    served.update(zip(SOURCES, (first, GOOD)))
    assert fetch.cached("file").read_bytes() == GOOD
    assert asked == SOURCES


def test_a_verified_copy_needs_no_network_and_a_damaged_one_is_fetched_again(pinned):
    served, asked = pinned
    served[SOURCES[0]] = GOOD
    path = fetch.cached("file")
    fetch.cached("file")
    assert len(asked) == 1
    path.write_bytes(b"damaged")
    assert fetch.cached("file").read_bytes() == GOOD
    assert len(asked) == 2


def test_every_source_is_tried_each_round_and_nothing_unverified_is_kept(pinned):
    served, asked = pinned
    served[SOURCES[1]] = b"an error page"
    with pytest.raises(fetch.FetchError, match="one.example.*\n.*two.example.*not the pinned"):
        fetch.cached("file")
    assert asked == SOURCES * 2
    assert not [path for path in fetch.CACHE.rglob("*")]


def test_a_placed_file_is_checked_and_replaced_when_damaged(pinned, tmp_path):
    pinned[0][SOURCES[0]] = GOOD
    target = tmp_path / "include/file"
    fetch.place("file", target)
    target.write_bytes(b"damaged")
    fetch.place("file", target)
    assert target.read_bytes() == GOOD


def test_an_archive_is_unpacked_whole(pinned, tmp_path, monkeypatch):
    source = tmp_path / "tree-1"
    source.mkdir()
    (source / "a.c").write_text("int a;\n")
    archive = tmp_path / "tree.tar.gz"
    with tarfile.open(archive, "w:gz") as packed:
        packed.add(source, "tree-1")
    fetch.MANIFEST.write_text(json.dumps({"tree": {"sha256": fetch.digest(archive), "urls": SOURCES}}))
    pinned[0][SOURCES[0]] = archive.read_bytes()
    fetch.extract("tree", tmp_path / "out")
    assert [path.relative_to(tmp_path / "out").as_posix() for path in sorted((tmp_path / "out").rglob("*"))] == ["tree-1", "tree-1/a.c"]


@pytest.fixture
def repository(monkeypatch, tmp_path):
    for variable in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(variable, raising=False)
    origin = tmp_path / "origin"

    def git(*arguments):
        return subprocess.run(["git", "-C", str(origin), "-c", "user.name=t", "-c", "user.email=t@example.org",
                               "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *arguments],
                              check=True, capture_output=True, text=True).stdout.strip()

    origin.mkdir()
    git("init", "--quiet")
    (origin / "a.c").write_text("int a;\n")
    git("add", "a.c")
    git("commit", "--quiet", "--no-verify", "--message", "first")
    git("tag", "--annotate", "--message", "v1", "v1")
    manifest = tmp_path / "downloads.json"
    pin = {"tag": "v1", "commit": git("rev-parse", "HEAD"), "git": [origin.as_uri()]}
    manifest.write_text(json.dumps({"x.git": pin}))
    monkeypatch.setattr(fetch, "MANIFEST", manifest)
    monkeypatch.setattr(fetch, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(fetch, "ROUNDS", (0,))
    return origin, manifest, pin


def test_a_repository_is_checked_out_offline_from_its_copy_with_its_tag(repository, tmp_path):
    origin, _, pin = repository
    fetch.checkout("x.git", tmp_path / "first")
    shutil.rmtree(origin)
    fetch.checkout("x.git", tmp_path / "second")
    fetch.checkout("x.git", tmp_path / "second")
    # SDL builds this description into its version string
    described = subprocess.check_output(["git", "-C", str(tmp_path / "second"), "describe", "--tags", "--long"], text=True)
    assert described.startswith("v1-0-g") and pin["commit"].startswith(described.strip()[6:])


def test_a_damaged_repository_copy_is_fetched_again(repository, tmp_path):
    fetch.checkout("x.git", tmp_path / "first")
    for path in (fetch.CACHE / "x.git/objects").rglob("*"):
        if path.is_file():
            path.chmod(0o644)
            path.write_bytes(b"damaged")
    fetch.checkout("x.git", tmp_path / "second")
    assert (tmp_path / "second/a.c").read_text() == "int a;\n"


def test_a_moved_tag_and_an_old_tree_are_refused(repository, tmp_path):
    _, manifest, pin = repository
    fetch.checkout("x.git", tmp_path / "tree")
    manifest.write_text(json.dumps({"x.git": {**pin, "commit": "0" * 40}}))
    with pytest.raises(fetch.FetchError, match="delete it"):
        fetch.checkout("x.git", tmp_path / "tree")
    with pytest.raises(fetch.FetchError, match="not the pinned"):
        fetch.checkout("x.git", tmp_path / "new")
    assert not (tmp_path / "new").exists()
