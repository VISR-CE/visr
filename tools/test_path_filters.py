#!/usr/bin/env python3
"""a filter on folder names reads the path below the folder it walks, never the whole path

`"build" in path.parts` on an absolute path also matches the folders the repository sits in, so a checkout under a
folder named build (or tests, or third_party) silently drops every file and the check passes or fails for the wrong
reason. Test `path.relative_to(ROOT).parts`, or `path.is_relative_to(ROOT / "folder")`.
"""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"

WALKS = {"glob", "rglob", "iterdir"}


def is_walk(node):
    return any(isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr in WALKS
               for call in ast.walk(node))


def names(target):
    return {node.id for node in ast.walk(target) if isinstance(node, ast.Name)}


def walked_names(tree):
    """the names bound to the paths of a walk: by a loop or a comprehension over one, or over a name that holds one"""
    held = {name for node in ast.walk(tree) if isinstance(node, ast.Assign) and is_walk(node.value)
            for target in node.targets for name in names(target)}
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.For, ast.comprehension)):
            if is_walk(node.iter) or names(node.iter) & held:
                found |= names(node.target)
    return found


def whole_path(node, walked):
    """whether an expression is every component, or the whole text, of a walked path"""
    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Name) and node.func.id in {"str", "set"} and len(node.args) == 1:
            inner = node.args[0]
            return isinstance(inner, ast.Name) and inner.id in walked or whole_path(inner, walked)
        node = node.func if isinstance(node.func, ast.Attribute) and node.func.attr == "as_posix" else None
    return (isinstance(node, ast.Attribute) and node.attr in {"parts", "as_posix"}
            and isinstance(node.value, ast.Name) and node.value.id in walked)


def absolute_filters(text):
    """the lines that look for a folder name in a walked path without making it relative first"""
    tree = ast.parse(text)
    walked = walked_names(tree)
    lines = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare) and isinstance(node.ops[0], (ast.In, ast.NotIn)):
            sides = node.comparators
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitAnd):
            sides = [node.left, node.right]
        else:
            continue
        if any(whole_path(side, walked) for side in sides):
            lines.add(node.lineno)
    return sorted(lines)


def test_the_check_tells_the_forms_apart():
    loop = "for path in sorted((ROOT / 'port').rglob('*')):\n    if {}: pass\n"
    for bad in ("'build' in path.parts", "'build' not in path.parts", "'/tests/' in path.as_posix()",
                "'/tests/' in str(path)", "{'tests', 'build'} & set(path.parts)"):
        assert absolute_filters(loop.format(bad)) == [2], bad
    assert absolute_filters("x = [p for p in app.rglob('*') if 'build' in p.parts]\n") == [1]
    assert absolute_filters("SOURCES = sorted(ROOT.rglob('*'))\nfor path in SOURCES:\n    'build' in path.parts\n") == [3]
    for good in ("'build' in path.relative_to(ROOT).parts", "path.is_relative_to(ROOT / 'build')",
                 "'build' in path.name", "'/tests/' in path.relative_to(ROOT).as_posix()",
                 "{'tests'} & set(path.relative_to(ROOT).parts)"):
        assert absolute_filters(loop.format(good)) == [], good
    assert absolute_filters("def f(path):\n    return 'build' in path.parts\n") == []


def test_no_folder_filter_reads_the_whole_path():
    bad = [f"{path.relative_to(ROOT)}:{line}" for path in sorted(TOOLS.rglob("*.py"))
           for line in absolute_filters(path.read_text())]
    assert not bad, "filters that also match the folders above the checkout:\n" + "\n".join(bad)


if __name__ == "__main__":
    test_the_check_tells_the_forms_apart()
    test_no_folder_filter_reads_the_whole_path()
