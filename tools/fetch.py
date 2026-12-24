#!/usr/bin/env python3
"""The one path build scripts and workflows download through.

tools/downloads.json pins every file by SHA-256 and lists where it can be fetched. A verified copy is kept in
build/downloads, which GitHub's builds cache; it is hashed again on every use, so a damaged cache entry is fetched again
instead of compiled. Each round tries every source once, so one site being down costs one failed attempt.

An entry with "git" instead of "sha256" is a repository at a pinned commit. Its shallow copy is kept the same way, and
git checks every object against its hash when the working tree is made from it.

tools/test_fetch.py fails when a build script or workflow downloads any other way.

Usage: fetch.py NAME [--extract DIR | --output FILE]   fetch one pinned file and print where it is
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "tools/downloads.json"
CACHE = ROOT / "build/downloads"
# seconds before each round of attempts
ROUNDS = (0, 5, 20)


class FetchError(OSError):
    """a pinned file that no source could supply"""


def entry(name: str) -> dict:
    entries = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if name not in entries:
        raise FetchError(f"{name} is not in {MANIFEST.name}")
    return entries[name]


def digest(path: Path) -> str:
    with open(path, "rb") as file:
        value = hashlib.sha256()
        while block := file.read(1 << 20):
            value.update(block)
    return value.hexdigest()


def attempt(name: str, sources: list, action) -> None:
    """call action(source) for each source in turn, for every round, until one succeeds"""
    failures = []
    for delay in ROUNDS:
        if delay:
            print(f"{name}: no source answered; trying again in {delay} s", file=sys.stderr, flush=True)
            time.sleep(delay)
        for source in sources:
            print(f"Downloading {source}", file=sys.stderr, flush=True)
            try:
                action(source)
                return
            except OSError as error:
                failures.append(f"{source}: {error}")
                print(f"  failed: {error}", file=sys.stderr, flush=True)
    raise FetchError(f"cannot fetch {name}:\n  " + "\n  ".join(dict.fromkeys(failures)))


def transfer(url: str, target: Path) -> None:
    """one attempt at one URL; a stalled connection is given up after 30 s"""
    code = subprocess.run(["curl", "--silent", "--show-error", "--fail", "--location", "--proto", "=https",
                           "--connect-timeout", "15", "--speed-limit", "1000", "--speed-time", "30", "--max-time", "600",
                           "--output", str(target), url]).returncode
    if code:
        raise FetchError(f"curl exit {code}")


def save(name: str, urls: list, target: Path, sha256: str | None) -> None:
    """download to a temporary file beside target, which only a complete, matching file replaces"""
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".fetch-", dir=target.parent) as folder:
        partial = Path(folder) / "file"

        def download(url: str) -> None:
            partial.unlink(missing_ok=True)
            transfer(url, partial)
            if sha256 and (found := digest(partial)) != sha256:
                raise FetchError(f"SHA-256 is {found}, not the pinned {sha256}")

        attempt(name, urls, download)
        os.replace(partial, target)


def cached(name: str) -> Path:
    """the verified copy of a pinned file in build/downloads, downloaded if it is missing or damaged"""
    pin = entry(name)
    path = CACHE / name
    if path.is_file():
        if digest(path) == pin["sha256"]:
            return path
        print(f"{path} does not match its pinned SHA-256; fetching it again", file=sys.stderr, flush=True)
    save(name, pin["urls"], path, pin["sha256"])
    return path


def place(name: str, target: Path) -> None:
    """a pinned file at target; one already there and intact is left alone"""
    if target.is_file() and digest(target) == entry(name)["sha256"]:
        return
    source = cached(name)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)


def extract(name: str, folder: Path) -> None:
    """unpack a pinned archive into folder. Each of its top-level entries appears complete or not at all, so an
    interrupted run cannot leave part of a source tree that later builds would take for the whole."""
    archive = cached(name)
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".extract-", dir=folder) as scratch:
        if zipfile.is_zipfile(archive):
            with zipfile.ZipFile(archive) as packed:
                packed.extractall(scratch)
        else:
            with tarfile.open(archive) as packed:
                packed.extractall(scratch, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))
        for item in sorted(Path(scratch).iterdir()):
            target = folder / item.name
            if target.is_dir():
                shutil.rmtree(target)
            os.replace(item, target)


def head(git_dir: Path) -> str | None:
    result = subprocess.run(["git", "--git-dir", str(git_dir), "rev-parse", "--verify", "--quiet", "HEAD^{commit}"],
                            capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else None


def clone(source: str, tag: str, commit: str, target: Path, *options: str) -> None:
    """a shallow clone of tag that must be commit; target appears only when it is complete"""
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".clone-", dir=target.parent) as folder:
        partial = Path(folder) / "clone"
        code = subprocess.run(["git", "-c", "advice.detachedHead=false", "-c", "http.lowSpeedLimit=1000",
                               "-c", "http.lowSpeedTime=30", "clone", "--quiet", "--depth", "1", "--branch", tag, *options,
                               source, str(partial)]).returncode
        if code:
            raise FetchError(f"git clone exit {code}")
        found = head(partial if "--bare" in options else partial / ".git")
        if found != commit:
            raise FetchError(f"{tag} is {found}, not the pinned {commit}")
        if target.exists():
            shutil.rmtree(target)
        os.replace(partial, target)


def checkout(name: str, target: Path) -> None:
    """the pinned commit's working tree at target, made from the copy in build/downloads"""
    pin = entry(name)
    tag, commit = pin["tag"], pin["commit"]
    if target.is_dir():
        found = head(target / ".git")
        # a tree copied without its .git folder cannot be checked
        if found not in (None, commit):
            raise FetchError(f"{target} is at {found}, not the pinned {commit}: delete it to fetch it again")
        return
    mirror = CACHE / name
    if mirror.is_dir():
        try:
            clone(mirror.as_uri(), tag, commit, target)
            return
        except OSError as error:
            print(f"{mirror} is damaged ({error}); fetching it again", file=sys.stderr, flush=True)
    attempt(name, pin["git"], lambda url: clone(url, tag, commit, mirror, "--bare"))
    clone(mirror.as_uri(), tag, commit, target)


def unpinned(url: str, target: Path) -> None:
    """download a file whose version is only known at build time, so no checksum can be recorded. An existing file is
    kept. Each caller is listed with its reason in tools/test_fetch.py."""
    if not target.is_file():
        save(target.name, [url], target, None)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("name", help="an entry of tools/downloads.json")
    where = parser.add_mutually_exclusive_group()
    where.add_argument("--extract", type=Path, metavar="DIR", help="unpack the archive into DIR")
    where.add_argument("--output", type=Path, metavar="FILE", help="copy the file to FILE")
    args = parser.parse_args()
    try:
        if args.extract:
            extract(args.name, args.extract)
        elif args.output:
            place(args.name, args.output)
        print(args.extract or args.output or cached(args.name))
    except FetchError as error:
        raise SystemExit(f"fetch.py: {error}") from error


if __name__ == "__main__":
    main()
