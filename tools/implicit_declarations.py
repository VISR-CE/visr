#!/usr/bin/env python3
"""Find the functions the guest's C sources call without a declaration.

The game's sources build as gnu89 with warnings off (tools/ios_guest_build.py), so a call to a function the file
never declared compiles silently as an implicit declaration: `int name()`. Such a call passes every float as a
double, passes a variadic function's arguments in registers where the Apple ABI wants them on the stack, and reads
the result as an int. That is wrong for any function whose parameters or result are not plain integers or
pointers, and nothing reports it.

This reads the guest compile commands from the configured build (`ninja -t compdb`, after `configure.py --ios`),
compiles each source for syntax only with that one warning on, and compares what it finds with the ledger
(tools/implicit_declarations_ledger.txt): the calls already in the tree, each checked to take and return only
integers and pointers and not to be variadic. A call that is not in the ledger fails the check: include the
function's header (or declare it) instead of adding a line. A ledger line the tree no longer has fails too.

    python3 tools/implicit_declarations.py --check
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
LEDGER = ROOT / "tools" / "implicit_declarations_ledger.txt"
WARNING = re.compile(r"^(\S+?):\d+:\d+: (?:warning|error): (?:implicit declaration of function|call to undeclared function) '(\w+)'",
                     re.MULTILINE)
# flags that take the next argument with them, dropped with it
DROPPED_WITH_VALUE = {"-o", "-MF", "-MT", "-MQ"}
DROPPED = {"-c", "-S", "-w", "-MD", "-MMD", "-MP"}


def syntax_command(command: list[str]) -> list[str]:
    """The compile command as a syntax check that reports implicit declarations and nothing else. `-w` goes: it
    silences every warning, including one a later flag asks for."""
    kept: list[str] = []
    skip = False
    for argument in command:
        if skip:
            skip = False
        elif argument in DROPPED_WITH_VALUE:
            skip = True
        elif argument in DROPPED or argument.startswith(("-MF", "-W", "-O")):
            continue
        else:
            kept.append(argument)
    return [kept[0], "-fsyntax-only", "-O0", "-Wno-everything", "-Wimplicit-function-declaration", *kept[1:]]


def scan(command: list[str], cwd: Path) -> tuple[int, set[tuple[str, str]], str]:
    """(exit status, {(file, function)} called without a declaration, the compiler's messages)"""
    result = subprocess.run(syntax_command(command), cwd=cwd, capture_output=True, text=True)
    return result.returncode, {(file, name) for file, name in WARNING.findall(result.stderr)}, result.stderr


def guest_commands(root: Path) -> list[tuple[str, list[str]]]:
    """(source, compile command) of each C source the configured Apple guest compiles"""
    if not (root / "build.ninja").exists():
        raise SystemExit("implicit_declarations: no build.ninja; configure first (python3 configure.py --ios, or any tools/ios_build.py build)")
    database = json.loads(subprocess.run(["ninja", "-t", "compdb"], cwd=root, check=True, capture_output=True, text=True).stdout)
    commands = []
    for entry in database:
        file = entry["file"]
        if file.endswith(".c") and "build/ios/guest/obj/" in entry["command"]:
            # the compile; an assembly conversion and the assembler may follow it
            commands.append((file, shlex.split(entry["command"].split(" && ")[0])))
    if not commands:
        raise SystemExit("implicit_declarations: the configured build has no guest compile (build/ios/guest/obj): configure with python3 configure.py --ios")
    return commands


def read_ledger(path: Path = LEDGER) -> set[tuple[str, str]]:
    entries = set()
    for line in path.read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            file, name = line.split()
            entries.add((file, name))
    return entries


def compare(found: set[tuple[str, str]], ledger: set[tuple[str, str]]) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """(calls that are not in the ledger, ledger lines the tree no longer has)"""
    return sorted(found - ledger), sorted(ledger - found)


def sweep(root: Path, jobs: int) -> tuple[set[tuple[str, str]], list[str]]:
    """every implicit declaration of the guest's sources, and the sources that did not compile"""
    commands = [(file, command) for file, command in guest_commands(root) if (root / file).exists()]
    found: set[tuple[str, str]] = set()
    failed: list[str] = []
    with ThreadPoolExecutor(jobs) as pool:
        for (file, _), (status, calls, messages) in zip(commands, pool.map(lambda item: scan(item[1], root), commands)):
            found |= calls
            if status:
                failed.append(f"{file}: {messages.strip().splitlines()[0] if messages.strip() else 'failed'}")
    return found, failed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="fail on a call that is not in the ledger, or a stale ledger line")
    parser.add_argument("--list", action="store_true", help="print every implicit declaration found, in the ledger's form")
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    args = parser.parse_args()
    found, failed = sweep(ROOT, args.jobs)
    if args.list:
        for file, name in sorted(found):
            print(f"{file} {name}")
    new, stale = compare(found, read_ledger())
    for line in failed:
        print(f"implicit_declarations: did not compile: {line}", file=sys.stderr)
    for file, name in new:
        print(f"implicit_declarations: {file} calls {name} without a declaration: include its header", file=sys.stderr)
    for file, name in stale:
        print(f"implicit_declarations: stale ledger line: {file} {name}", file=sys.stderr)
    if args.check and (new or stale or failed):
        raise SystemExit(1)
    print(f"implicit_declarations: {len(found)} known calls, {len(new)} new, {len(stale)} stale")


if __name__ == "__main__":
    main()
