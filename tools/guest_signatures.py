#!/usr/bin/env python3
"""Compare every declaration the guest's sources call through with the definition it reaches.

The game's sources each compile alone, and many declare another file's functions themselves. Nothing compares such a
prototype with the definition: a wrong one passes a float where an integer is read, or a pointer to a smaller struct,
and links silently. This compiles every guest source to LLVM IR with its C types attached (`-fsanitize=cfi-icall`
writes each function's type, for a declaration as for a definition), then holds each declaration to its definition:

- a prototype whose arguments or result differ from the definition's in the machine's registers (a count, a width, a
  sign, a float against an integer) fails, with no exceptions;
- a call through an old-style `name()` declaration fails when its arguments are not what the definition takes;
- a prototype that differs only in what a pointer points at is counted in tools/guest_signatures_ledger.txt, with the
  warnings of tools/game_flags.py that the tree still has (GAME_COUNTED_WARNINGS). The ledger only shrinks: more than
  it says fails, and so does fewer, until its line says the smaller number.

It reads the compile commands of the configured Apple build (`python3 configure.py --ios`, or any tools/ios_build.py
build) and links nothing. About a minute on two cores.

    python3 tools/guest_signatures.py --check
    python3 tools/guest_signatures.py --write-ledger    # after removing some
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys

if __package__:
    from .game_flags import GAME_COUNTED_WARNINGS
else:
    from game_flags import GAME_COUNTED_WARNINGS

ROOT = Path(__file__).resolve().parents[1]
LEDGER = ROOT / "tools" / "guest_signatures_ledger.txt"
PROTOTYPE = "prototype"
# C gives `main` two forms, and the start code calls either with both arguments
EXEMPT = {"main"}
DROPPED_WITH_VALUE = {"-o", "-MF", "-MT", "-MQ"}
DROPPED = {"-c", "-S", "-w", "-MD", "-MMD", "-MP"}

WARNING = re.compile(r"^(\S.*?):\d+:\d+: warning: .*\[-W([\w-]+)\]$", re.MULTILINE)
TYPE_NAME = re.compile(r'^!(\d+) = !\{i64 0, !"(_ZTSF[^"]*)"\}', re.MULTILINE)
TYPE_REFERENCE = re.compile(r"!type !(\d+)")
ALIAS = re.compile(r"^@__guest_alias_(\w+) = ", re.M)    # weak_alias and strong_alias, as the guest's musl writes them
MUSL = "third_party/musl"
FUNCTION = re.compile(r'^(?:define|declare)\b(.*?)@"?([\w.$]+)"?\((.*)$')
CALL = re.compile(r'\bcall (.*?)@"?([\w.$]+)"?\((.*)$')
EXTENSIONS = ("zeroext", "signext")


def bare_command(command: list[str]) -> list[str]:
    """The compile command without its outputs, warnings and optimization. `-w` goes: it silences every warning,
    including one a later flag asks for."""
    kept: list[str] = []
    skip = False
    for argument in command:
        if skip:
            skip = False
        elif argument in DROPPED_WITH_VALUE:
            skip = True
        elif argument in DROPPED or argument.startswith(("-MF", "-W", "-O", "-flto", "-fprofile")):
            continue
        else:
            kept.append(argument)
    return kept


def ir_command(command: list[str]) -> list[str]:
    """The compile command, to unoptimized IR on standard output, with C types, only the counted warnings and the errors
    the compile itself asks for: what the build refuses (an undeclared call) does not compile here either"""
    compiler, *flags = bare_command(command)
    refused = [argument for argument in command if argument.startswith(("-Werror=", "-Wno-")) and argument != "-Wno-everything"]
    return [compiler, "-S", "-emit-llvm", "-o", "-", "-O0", "-Xclang", "-fsanitize=cfi-icall", "-fno-caret-diagnostics",
            "-Wno-everything", *refused, *(f"-W{kind}" for kind in GAME_COUNTED_WARNINGS), *flags]


def syntax_command(command: list[str]) -> list[str]:
    """The compile command as a syntax check that warns of nothing (tools/saved_game_layout.py adds what it reads)"""
    compiler, *flags = bare_command(command)
    return [compiler, "-fsyntax-only", "-O0", "-Wno-everything", *flags]


def without_environment(command: list[str]) -> list[str]:
    """The command without the `env NAME=value ...` in front of it (tools/guest_epoch.py sets a unit's clock that way)"""
    if command[:1] != ["env"]:
        return command
    start = next((i for i, word in enumerate(command) if i and not re.match(r"[A-Za-z_]\w*=", word)), len(command))
    return command[start:]


def guest_commands(root: Path) -> list[tuple[str, list[str]]]:
    """(source, compile command) of each C source the configured Apple guest compiles"""
    if not (root / "build.ninja").exists():
        raise SystemExit("guest_signatures: no build.ninja; configure first (python3 configure.py --ios, or any tools/ios_build.py build)")
    database = json.loads(subprocess.run(["ninja", "-t", "compdb"], cwd=root, check=True, capture_output=True, text=True).stdout)
    commands = []
    for entry in database:
        file = entry["file"]
        if file.endswith(".c") and "build/ios/guest/obj/" in entry["command"]:
            # the compile; an assembly conversion and the assembler may follow it
            commands.append((file, without_environment(shlex.split(entry["command"].split(" && ")[0]))))
    if not commands:
        raise SystemExit("guest_signatures: the configured build has no guest compile (build/ios/guest/obj): configure with python3 configure.py --ios")
    return commands


def split_arguments(text: str) -> list[str]:
    """The arguments of a parameter or argument list that starts after its `(`, up to the matching `)`"""
    arguments, depth, start = [], 0, 0
    for index, character in enumerate(text):
        if character in "([{<":
            depth += 1
        elif character in ")]}>":
            if depth == 0:
                arguments.append(text[start:index])
                break
            depth -= 1
        elif character == "," and depth == 0:
            arguments.append(text[start:index])
            start = index + 1
    return [argument.strip() for argument in arguments if argument.strip()]


def machine_type(text: str) -> str:
    """An IR parameter, argument or result as the registers see it: its type and how a narrow one is extended"""
    words = re.sub(r"\([^)]*\)", "", text).split()
    extension = next((word for word in words if word in EXTENSIONS), "")
    aggregate = min((at for at in map(text.find, "[{<") if at >= 0), default=None)
    if aggregate is not None:    # passed by value: all of its text, to the bracket that ends it
        value = text[aggregate:max(map(text.rfind, "]}>")) + 1]
    else:
        named = next((word for word in words if word.startswith(("%struct.", "%union."))), None)
        plain = next((word for word in words if re.fullmatch(r"ptr|void|float|double|half|i\d+|\.\.\.", word)), "")
        value = named or plain
    return f"{extension} {value}".strip()


@dataclass(frozen=True)
class Signature:
    type_name: str | None    # the C type, mangled
    result: str
    parameters: tuple[str, ...]

    @property
    def unprototyped(self) -> bool:
        """`name()`: no parameter list to hold a call to (`name(...)` cannot be written without a parameter)"""
        return self.parameters == ("...",)


@dataclass
class Unit:
    source: str
    definitions: dict[str, tuple[Signature, bool]] = field(default_factory=dict)    # and whether it is weak
    declarations: dict[str, Signature] = field(default_factory=dict)
    aliases: set[str] = field(default_factory=set)    # the names it gives its functions with weak_alias or strong_alias
    calls: list[tuple[str, str, tuple[str, ...]]] = field(default_factory=list)    # through name(): name, result, arguments
    warnings: Counter = field(default_factory=Counter)
    error: str = ""


def parse_ir(unit: Unit, text: str) -> Unit:
    type_names = dict(TYPE_NAME.findall(text))
    unit.aliases = set(ALIAS.findall(text))
    calls = []
    for line in text.splitlines():
        if line.startswith(("define", "declare")):
            match = FUNCTION.match(line)
            if not match or match[2].startswith("llvm."):
                continue
            reference = TYPE_REFERENCE.search(line)
            head = TYPE_REFERENCE.sub("", match[1])
            signature = Signature(type_names.get(reference[1]) if reference else None, machine_type(head),
                                  tuple(machine_type(argument) for argument in split_arguments(match[3])))
            if line.startswith("declare"):
                unit.declarations[match[2]] = signature
            elif not re.search(r"\b(internal|private)\b", head):
                unit.definitions[match[2]] = (signature, "weak" in head or "linkonce" in head)
        elif " call " in line and (match := CALL.search(line)) and not match[2].startswith("llvm."):
            calls.append((match[2], machine_type(match[1].replace("(...)", "")),
                          tuple(machine_type(argument) for argument in split_arguments(match[3]))))
    unit.calls = [call for call in calls if call[0] in unit.declarations and unit.declarations[call[0]].unprototyped]
    return unit


def compile_unit(source: str, command: list[str], root: Path) -> Unit:
    unit = Unit(source)
    result = subprocess.run(ir_command(command), cwd=root, capture_output=True, text=True, errors="replace")
    if result.returncode:
        unit.error = (result.stderr.strip().splitlines() or ["failed"])[0]
        return unit
    for _, kind in WARNING.findall(result.stderr):
        unit.warnings[kind] += 1
    return parse_ir(unit, result.stdout)


def demangle(names: set[str], compiler: str) -> dict[str, str]:
    """{mangled type: C type}, with `long` written as the `int` it is on the guest"""
    ordered = sorted(names)
    if not ordered:
        return {}
    beside = Path(compiler).parent / "llvm-cxxfilt"
    tool = str(beside) if beside.exists() else shutil.which("c++filt") or shutil.which("llvm-cxxfilt")
    if not tool:
        raise SystemExit("guest_signatures: needs llvm-cxxfilt or c++filt")
    output = subprocess.run([tool], input="\n".join(ordered), check=True, capture_output=True, text=True).stdout.splitlines()
    types = {}
    for name, text in zip(ordered, output, strict=True):
        text = re.sub(r"^typeinfo name for ", "", text)
        text = text.replace("long long", "int64").replace("unsigned long", "unsigned int")
        types[name] = text.replace("long", "int")    # (inside a name too, on both sides alike)
    return types


@dataclass
class Findings:
    failures: list[str] = field(default_factory=list)
    counts: Counter = field(default_factory=Counter)    # (kind, file, name) -> number, as the ledger has them
    checked: int = 0
    undefined: set[str] = field(default_factory=set)


def call_matches(result: str, arguments: tuple[str, ...], definition: Signature) -> bool:
    """Whether a call through `name()` puts each argument where the definition reads it. An integer up to 32 bits and
    a pointer take the same register, and a definition extends the narrow result it returns."""
    def register(machine: str) -> str:
        value = machine.split(maxsplit=1)[-1] if machine else ""
        return "word" if value in ("ptr", "i32", "i16", "i8", "i1") else value

    if "..." in definition.parameters:
        return False
    if [register(argument) for argument in arguments] != [register(parameter) for parameter in definition.parameters]:
        return False
    return definition.result == "void" or register(result) == register(definition.result)


def compare(units: list[Unit], compiler: str) -> Findings:
    findings = Findings()
    definitions: dict[str, tuple[str, Signature]] = {}
    weak: dict[str, tuple[str, Signature]] = {}
    for unit in units:
        for name, (signature, is_weak) in unit.definitions.items():
            (weak if is_weak else definitions).setdefault(name, (unit.source, signature))
    definitions = {**weak, **definitions}
    names = {signature.type_name for unit in units for signature in unit.declarations.values()}
    names |= {signature.type_name for _, signature in definitions.values()}
    types = demangle(names - {None}, compiler)
    # a function the guest's C does not define (the host's, the assembler's, musl's weak aliases of its internal
    # names) has only its declarations to agree
    for unit in units:
        for name, signature in unit.declarations.items():
            if name not in definitions and not signature.unprototyped:
                findings.undefined.add(name)
                definitions[name] = (unit.source, signature)
    for unit in units:
        for name, declared in sorted(unit.declarations.items()):
            if name in EXEMPT or name not in definitions or declared.unprototyped:
                continue
            findings.checked += 1
            where, defined = definitions[name]
            declared_type, defined_type = types.get(declared.type_name), types.get(defined.type_name)
            if declared_type and declared_type == defined_type:
                continue
            if (declared.result, declared.parameters) != (defined.result, defined.parameters):
                findings.failures.append(f"{unit.source} declares {name} as {declared_type}, but {where} has it as "
                                         f"{defined_type}: include its header, or correct the prototype")
            elif declared_type and defined_type:
                findings.counts[PROTOTYPE, unit.source, name] += 1
        for name, result, arguments in unit.calls:
            if name not in definitions:
                if not arguments:    # musl's calls to its own hooks: nothing passed, and nothing to hold it to
                    continue
                findings.failures.append(f"{unit.source} calls {name} through a declaration without parameters, and the "
                                         f"guest does not define it: declare its parameters")
            elif not call_matches(result, arguments, definitions[name][1]):
                where, defined = definitions[name]
                findings.failures.append(f"{unit.source} calls {name}({', '.join(arguments)}) through a declaration without "
                                         f"parameters, but {where} has it as {types.get(defined.type_name)}: include its header")
        for kind, number in unit.warnings.items():
            findings.counts[kind, unit.source, "-"] += number
    findings.failures = sorted(set(findings.failures))
    return findings


def read_ledger(path: Path = LEDGER) -> Counter:
    """{(kind, file, name): number}; a file's name may hold spaces, so the fields are split by tabs"""
    counts: Counter = Counter()
    for line in path.read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            kind, file, name, number = line.split("\t")
            counts[kind, file, name] = int(number)
    return counts


def write_ledger(counts: Counter, path: Path = LEDGER) -> None:
    header = [line for line in path.read_text().splitlines() if line.startswith("#")] if path.exists() else []
    lines = ["\t".join((*key, str(number))) for key, number in sorted(counts.items())]
    path.write_text("\n".join([*header, *lines]) + "\n")


def compare_ledger(found: Counter, ledger: Counter) -> tuple[list[str], list[str]]:
    """(what the tree has more of than the ledger, what it has less of)"""
    grown, shrunk = [], []
    for key in sorted(set(found) | set(ledger)):
        kind, file, name = key
        subject = f"{file}: {name} ({kind})" if kind == PROTOTYPE else f"{file}: {kind}"
        if found[key] > ledger[key]:
            grown.append(f"{subject}: {found[key]}, and the ledger allows {ledger[key]}")
        elif found[key] < ledger[key]:
            shrunk.append(f"{subject}: {found[key]}, and the ledger still says {ledger[key]}")
    return grown, shrunk


GENERATED_IMPORTS = "build/ios/guest/gen/posix_imports.list"


def host_names(root: Path) -> set[str]:
    """What the guest imports from the host: the lists tools/ios_guest_build.py makes the import table from"""
    lists = [*sorted((root / "port/runtime").glob("host_imports*.list")), root / GENERATED_IMPORTS]
    return {line.strip() for path in lists for line in path.read_text().splitlines() if not line.startswith("#")} - {""}


def missing(units: list[Unit], undefined: set[str], host: set[str]) -> list[str]:
    """The functions the game's or the port's C uses and nothing defines: a prototype without its function compiles, and
    only the app's link refuses it. A name musl's C uses too is musl's (its assembler has it), and SDL's are in the
    halves of files the host shares with the guest, which the link drops"""
    known = host.union(*(unit.aliases for unit in units), *(unit.declarations for unit in units if MUSL in unit.source))
    users: dict[str, str] = {}
    for unit in units:
        for name in unit.declarations:
            users.setdefault(name, unit.source)
    return [f"{users[name]} uses {name}, which nothing defines: add its function, or drop the prototype"
            for name in sorted(undefined - known) if not name.startswith("SDL_")]


def undefined_names(units: list[Unit], undefined: set[str], root: Path) -> tuple[list[str], list[str]]:
    """(the functions nothing defines, why they could not be told). A tree that is configured and not built lacks the
    generated imports and sources, and a name one of those would define looks like one nothing does: nothing is judged
    there, and the reason goes with the sources that did not compile, which --check fails on"""
    if not (root / GENERATED_IMPORTS).exists():
        return [], [f"{GENERATED_IMPORTS}: not built, so the functions nothing defines are not checked"]
    if any(unit.error for unit in units):
        return [], []
    return missing(units, undefined, host_names(root)), []


def sweep(root: Path, jobs: int) -> tuple[Findings, list[str]]:
    """the findings over the whole guest, and what kept it from being whole: the sources that did not compile, and the
    generated list that is not there"""
    commands = guest_commands(root)
    with ThreadPoolExecutor(jobs) as pool:
        units = list(pool.map(lambda item: compile_unit(item[0], item[1], root), commands))
    findings = compare(units, commands[0][1][0])
    failures, unchecked = undefined_names(units, findings.undefined, root)
    findings.failures += failures
    return findings, [*(f"{unit.source}: {unit.error}" for unit in units if unit.error), *unchecked]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="fail on a finding, or on a ledger the tree no longer matches")
    parser.add_argument("--write-ledger", action="store_true", help="write the ledger's numbers from the tree (never to raise one)")
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    args = parser.parse_args()
    findings, failed = sweep(ROOT, args.jobs)
    ledger = read_ledger() if LEDGER.exists() else Counter()
    grown, shrunk = compare_ledger(findings.counts, ledger)
    if args.write_ledger:
        if failed or (grown and ledger):
            raise SystemExit("guest_signatures: not written: " + "; ".join([*failed, *grown]))
        write_ledger(findings.counts)
        grown, shrunk = [], []
    problems = [*(f"incomplete: {line}" for line in failed), *findings.failures, *grown,
                *(f"{line}: lower it (--write-ledger)" for line in shrunk)]
    for line in problems:
        print(f"guest_signatures: {line}", file=sys.stderr)
    print(f"guest_signatures: {findings.checked} declarations checked, {len(findings.failures)} wrong, "
          f"{sum(findings.counts.values())} counted, {len(findings.undefined)} functions defined outside the guest's C")
    if args.check and problems:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
