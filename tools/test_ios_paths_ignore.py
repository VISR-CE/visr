"""Keep the iOS workflow's paths-ignore list off every file the Apple build and test path reads.

A path on that list lets a change to it skip the Apple builds, so the list may only name files
nothing in `tools/ios_build.py`, `tools/ios_test.py`, the CMake projects, the release scripts or
the iOS workflow itself reads. The closure below starts from those entry points and follows Python
imports and file names mentioned in the text, which errs toward protecting too much.
"""

import ast
import re
import sys
from functools import lru_cache
from pathlib import Path, PurePosixPath

import pytest
import yaml

import ci_test

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from probekit import source as probe_source  # noqa: E402

WORKFLOW = ROOT / ".github" / "workflows" / "ios.yml"

# Entry points of the Apple build and test path, and file families that must never skip it.
ENTRY_POINTS = (
    "tools/ios_build.py",
    "tools/ios_test.py",
    "tools/ios_guest_build.py",
    "tools/macos_test.py",
    "tools/host_syntax_check.py",
    "tools/guest_signatures.py",
    "tools/game_flags.py",
)
# The iOS workflow runs this with --apple, which reads the files `ci_test.apple_files` lists.
CI_TEST = "tools/ci_test.py"
PROTECTED_PREFIXES = ("port/", "source/", "profiles/", "pgo/", "cost-model/", "tools/route_checks/")
PROTECTED_TOOLS = re.compile(r"tools/(release[^/]*|guest_signatures[^/]*|game_flags[^/]*|ios_[^/]*|macos_[^/]*)$")
# Files outside tools/ whose text can name a tools/ file on the build path.
BUILD_INPUT_SUFFIXES = ("CMakeLists.txt", ".cmake", ".sh", ".py", ".xcconfig", ".pbxproj", "Makefile")
NAME_REFERENCE = re.compile(
    r"([A-Za-z0-9_.-]+\.(?:py|sh|txt|json|toml|cmake|c|h|swift|plist|xml|csv|tsv|yml|yaml))")


def github_glob(pattern: str) -> re.Pattern:
    """Translate a GitHub Actions path filter: `**` crosses `/`, `*` and `?` do not."""
    out = []
    index = 0
    while index < len(pattern):
        char = pattern[index]
        if pattern.startswith("**", index):
            out.append(".*")
            index += 2
            continue
        if char == "*":
            out.append("[^/]*")
        elif char == "?":
            out.append("[^/]")
        else:
            out.append(re.escape(char))
        index += 1
    return re.compile("".join(out) + r"\Z")


def ignore_lists() -> dict:
    triggers = yaml.safe_load(WORKFLOW.read_text())[True]  # PyYAML reads the `on` key as True.
    return {event: triggers[event]["paths-ignore"] for event in ("push", "pull_request")}


@lru_cache(maxsize=None)
def tracked() -> tuple:
    return tuple(probe_source.tracked())


PATHS_IGNORE_BLOCK = re.compile(r"^(\s*)paths-ignore:\n(?:\1\s+(?:-|#).*\n)*", re.MULTILINE)
WORKFLOW_COMMENT = re.compile(r"^\s*#.*$", re.MULTILINE)


def references(path: str, tools_by_name: dict, modules: dict) -> set:
    """Tools files `path` uses: file names in non-Python build inputs, and imports and string constants in Python.

    Python comments and docstrings are left out on purpose: they name scripts they only describe, and following them
    pulls the site and feed tooling into the closure through prose.
    """
    own_name = PurePosixPath(path).name

    def named(name: str) -> set:
        # A script naming its own file (usage lines, manifests) is not a reference to a same-named tools/ file.
        return set() if name == own_name else set(tools_by_name.get(name, ()))

    try:
        text = (ROOT / path).read_text(errors="replace")
    except (OSError, UnicodeDecodeError):
        return set()
    if not path.endswith(".py"):
        if path.startswith(".github/workflows/"):
            # A workflow's own paths-ignore entries name files it skips, and its comments
            # name files it describes; neither is a file it reads.
            text = PATHS_IGNORE_BLOCK.sub("", text)
            text = WORKFLOW_COMMENT.sub("", text)
        found = set()
        for match in NAME_REFERENCE.finditer(text):
            found.update(named(match.group(1)))
        return found
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return set()
    docstrings = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr)}
    found = set()
    for node in ast.walk(tree):
        names = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names = [node.module] + [f"{node.module}.{alias.name}" for alias in node.names]
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            names = [node.value]
            for match in NAME_REFERENCE.finditer(node.value):
                found.update(named(match.group(1)))
        for name in names:
            parts = name.split(".")
            if parts[0] == "tools":
                parts = parts[1:]
            if parts and parts[0] in modules:
                found.add(modules[parts[0]])
    return found


@lru_cache(maxsize=None)
def build_closure() -> frozenset:
    files = tracked()
    tools = [path for path in files if path.startswith("tools/")]
    tools_by_name: dict = {}
    for path in tools:
        tools_by_name.setdefault(PurePosixPath(path).name, set()).add(path)
    modules = {PurePosixPath(path).stem: path for path in tools if path.endswith(".py") and path.count("/") == 1}
    seeds = set(ENTRY_POINTS) | {".github/workflows/ios.yml"}
    for path in files:
        if path.startswith(("tools/", "docs/", "research/", ".github/")):
            continue
        if path.endswith(BUILD_INPUT_SUFFIXES):
            seeds.add(path)
    seen: set = set()
    todo = list(seeds)
    while todo:
        path = todo.pop()
        if path in seen:
            continue
        seen.add(path)
        if path == CI_TEST:
            # Its other names are the site's and the harness's checks, which only the Linux jobs run.
            todo.extend(set(ci_test.apple_files()) - seen)
            continue
        todo.extend(references(path, tools_by_name, modules) - seen)
    return frozenset(path for path in seen if path.startswith("tools/"))


def test_push_and_pull_request_lists_match():
    lists = ignore_lists()
    assert lists["push"] == lists["pull_request"]


@pytest.mark.parametrize(("pattern", "path", "matches"), [
    ("**.md", "README.md", True),
    ("**.md", "port/ios/README.md", True),
    ("docs/**", "docs/site/index.html", True),
    ("tools/site_*", "tools/site_shots.py", True),
    ("tools/site_*", "tools/site_dir/file.py", False),
    ("tools/generic_compare/**", "tools/generic_compare/a/b.py", True),
    ("tools/pages_*", "tools/pagesx.py", False),
])
def test_github_glob(pattern, path, matches):
    assert bool(github_glob(pattern).match(path)) is matches


def test_closure_reaches_known_build_tools():
    closure = build_closure()
    for path in ENTRY_POINTS:
        assert path in closure
    # ios_test.py runs these by path; a closure that misses them is broken.
    assert "tools/route_check.py" in closure
    # The workflow runs the tooling tests that need Apple's tools through ci_test.py.
    assert "tools/ci_test.py" in closure
    assert "tools/test_c_locale.py" in closure
    # Nothing names guest_epoch.py by path: only the relative import in ios_guest_build.py reaches it, so this
    # fails if the closure stops following imports. The closure does not expand globs: a file the build reaches
    # only through a pattern has to be covered by PROTECTED_TOOLS or PROTECTED_PREFIXES.
    assert "tools/guest_epoch.py" in closure


def test_skip_list_leaves_the_apple_build_path_alone():
    patterns = [github_glob(pattern) for pattern in ignore_lists()["push"]]
    closure = build_closure()
    # Markdown under the protected folders stays skippable (the long-standing `**.md` entry): no build or test step
    # reads a .md file, while Python tools in the closure are protected wherever they live.
    protected = [path for path in tracked()
                 if path in closure or PROTECTED_TOOLS.match(path) or path.endswith(("CMakeLists.txt", ".cmake"))
                 or (path.startswith(PROTECTED_PREFIXES) and not path.endswith(".md"))]
    skipped = sorted(path for path in protected if any(pattern.match(path) for pattern in patterns))
    assert not skipped, f"paths-ignore would skip the Apple build for files it reads: {skipped}"
