"""Every test file is run in full by some job.

A file can be left out without a sign: a job's list of files names the ones it knows, a file run as a script lists its
own tests at the end, and a test that needs a Mac skips itself on Linux. The harness folder has its own guard
(test_probe_conventions.py, Rule H).
"""
import ast
import re
import sys

import pytest
import yaml

import ci_test
import run_tests

ROOT = ci_test.ROOT
TOOLS = ROOT / 'tools'
RUNNERS = ('tools/ios_test.py', 'tools/macos_test.py')
# The calls in RUNNERS that run a program and fail with it.
RUN_CALLS = {'run', 'run_uikit_app'}
# Programs run by hand, with the reason.
MANUAL = {'tools/ios_benchmark_overlay_test.py': 'drives the overlay on a simulator that is already booted'}


def runs(source):
    """The words of each program a runner starts from a constant argument list."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in RUN_CALLS:
            words = [argument.value for argument in node.args if isinstance(argument, ast.Constant)]
            if words and words[0] == 'python3':
                yield [str(word) for word in words[1:]]


def workflow_steps(name):
    """(job, step) for every step of a workflow that has a command."""
    document = yaml.safe_load((ROOT / '.github/workflows' / name).read_text())
    return [(job, step) for job in document['jobs'].values() for step in job.get('steps', []) if 'run' in step]


def always_run(name, command):
    """Whether a workflow has a step that runs `command` and fails with it, with no condition on the step."""
    return any(command in step['run'] and not {'if', 'continue-on-error'} & set(step) and 'continue-on-error' not in job
               and not re.search(r'[|;&]', step['run']) for job, step in workflow_steps(name))


def native_runs():
    return [words for runner in RUNNERS for words in runs((ROOT / runner).read_text())]


def collected_tests(source):
    """What pytest collects from a file: its `test*` functions and its classes of tests."""
    return [node.name for node in ast.parse(source).body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith('test')
            or isinstance(node, ast.ClassDef) and (node.name.startswith('Test')
                                                   or any('TestCase' in ast.unparse(base) for base in node.bases))]


def script_problem(words, read):
    """Why running one file this way leaves out some of its tests, or None. `read` gives a file's text."""
    if words[0] == 'tools/run_tests.py' or not re.fullmatch(r'tools/test_\w+\.py', words[0]):
        return None
    source = read(words[0])
    if collected_tests(source) and 'unittest.main(' not in source:
        return f'{words[0]} has tests and is run as a script, which runs only what its last lines name; ' \
               'use tools/run_tests.py'
    return None


def test_every_top_level_test_file_is_in_a_job():
    native = {word for words in native_runs() for word in words}
    collected = set(ci_test.test_files())
    missing = [name for name in sorted(f'tools/{path.name}' for path in TOOLS.glob('test_*.py'))
               if name not in collected | native and name.removeprefix('tools/') not in ci_test.STANDALONE]
    assert not missing, f'in APPLE_PROBES of ci_test.py, but ios_test.py and macos_test.py do not run them: {missing}'
    stale = sorted(name for name in ci_test.APPLE_PROBES | ci_test.STANDALONE if not (TOOLS / name).is_file())
    assert not stale, f'listed in ci_test.py and not in tools/: {stale}'


def test_test_files_are_only_where_a_job_looks():
    known = {TOOLS, TOOLS / 'harness/tests'}
    stray = [str(path.relative_to(ROOT)) for top in ('tools', 'port', 'source') for path in (ROOT / top).rglob('test_*.py')
             if path.parent not in known]
    assert not stray, f'no job collects tests from these folders: {stray}'


def test_every_test_program_is_started_by_a_job():
    started = {word for words in native_runs() for word in words}
    workflows = '\n'.join(step['run'] for path in (ROOT / '.github/workflows').glob('*.yml')
                          for _, step in workflow_steps(path.name))
    idle = [name for name in (f'tools/{path.name}' for path in sorted(TOOLS.glob('*_test.py')))
            if name not in started and name not in workflows and name not in MANUAL]
    assert not idle, f'no job starts these: {idle}'


def test_no_job_runs_a_test_file_as_a_script_that_lists_its_own_tests():
    workflow_runs = [[word] for path in (ROOT / '.github/workflows').glob('*.yml')
                     for _, step in workflow_steps(path.name)
                     for word in re.findall(r'python3? (tools/test_\w+\.py)', step['run'])]
    problems = [script_problem(words, lambda name: (ROOT / name).read_text()) for words in native_runs() + workflow_runs]
    assert not [problem for problem in problems if problem]


def test_the_script_check_sees_a_file_that_would_lose_tests():
    listed = 'def test_a():\n    pass\n\ndef test_b():\n    pass\n\nif __name__ == "__main__":\n    test_a()\n'
    script = 'assert 1\n'
    cases = 'import unittest\nclass Cases(unittest.TestCase):\n    pass\nunittest.main()\n'
    assert 'use tools/run_tests.py' in script_problem(['tools/test_x.py'], lambda _: listed)
    assert script_problem(['tools/test_x.py'], lambda _: script) is None
    assert script_problem(['tools/test_x.py'], lambda _: cases) is None
    assert script_problem(['tools/run_tests.py', 'tools/test_x.py'], lambda _: listed) is None


def test_every_file_that_needs_a_mac_runs_on_one():
    native = {word for words in native_runs() for word in words}
    native |= {word for _, step in workflow_steps('ios.yml') for word in re.findall(r'tools/test_\w+\.py', step['run'])}
    apple = set(ci_test.apple_files())
    linux_only = [name for name in ci_test.test_files() if name not in apple | native
                  and ci_test.needs_apple_tools((ROOT / name).read_text())]
    assert not linux_only, f'only named in a comment of the Apple runners, so nothing runs them on a Mac: {linux_only}'


@pytest.mark.parametrize('test', ci_test.APPLE_SKIPS)
def test_an_allowed_skip_names_a_test_in_the_apple_list(test):
    module, name = test.split('::')
    path = module.replace('.', '/') + '.py'
    assert path in ci_test.apple_files() and name in collected_tests((ROOT / path).read_text())


def test_the_jobs_run_the_lists():
    assert always_run('ci.yml', 'tools/ci_test.py --linux --shard')
    assert always_run('ios.yml', 'python3 tools/ios_test.py')
    assert always_run('ios.yml', 'tools/ci_test.py --apple')
    assert ['tools/macos_test.py'] in native_runs() or always_run('ios.yml', 'python3 tools/macos_test.py')


@pytest.mark.parametrize('source', ["shutil.which('xcrun')", "sys.platform != 'darwin'", 'cc.build(x, apple="macosx")',
                                    "platform.system() == 'Darwin'"])
def test_a_file_that_needs_a_mac_is_seen(source):
    assert ci_test.needs_apple_tools(source)


def test_a_file_that_runs_anywhere_is_not_an_apple_file():
    assert not ci_test.needs_apple_tools('# xcrun\ncc.build(x, apple=False)\n"compiles with xcrun"\n')


def test_a_skip_in_the_apple_report_is_found_and_an_expected_failure_is_not(tmp_path):
    report = tmp_path / 'report.xml'
    report.write_text('<testsuites><testsuite><testcase classname="tools.test_a" name="test_x">'
                      '<skipped type="pytest.skip" message="needs a tool"/></testcase>'
                      '<testcase classname="tools.test_a" name="test_y"><skipped type="pytest.xfail" message="known"/>'
                      '</testcase><testcase classname="tools.test_a" name="test_z"/></testsuite></testsuites>')
    assert ci_test.skipped_tests(report) == {'tools.test_a::test_x': 'needs a tool'}


@pytest.mark.parametrize('body, status, said', [
    ('def test_a():\n    pass\n\ndef test_b(tmp_path):\n    assert tmp_path.is_dir()\n', 0, '2 passed'),
    ('def test_a():\n    pass\n\ndef test_b():\n    assert False\n', 1, 'test_b: failed'),
    ('import sys\ndef test_a():\n    sys.exit(0)\n', 1, 'test_a: failed'),
    ('import unittest\ndef test_a():\n    raise unittest.SkipTest("no tool")\n', 1, 'test_a: skipped (no tool)'),
    ('import pytest\ndef test_a():\n    pytest.skip("no tool")\n', 1, 'test_a: skipped (no tool)'),
    ('def test_a(monkeypatch):\n    pass\n', 1, 'test_a asks for monkeypatch'),
    ('import pytest\n@pytest.mark.parametrize("n", [1])\ndef test_a(n):\n    pass\n', 1, 'test_a has a pytest mark'),
    ('import unittest\nclass Cases(unittest.TestCase):\n    def test_a(self):\n        self.fail()\n', 1, 'test_a: failed'),
    ('import unittest\nclass Cases(unittest.TestCase):\n    def test_a(self):\n        pass\n', 0, '1 passed'),
    ('value = 1\n', 1, 'there is no test in this file'),
])
def test_run_tests_fails_unless_every_test_passed(tmp_path, monkeypatch, capsys, request, body, status, said):
    name = f'runner_case_{request.node.callspec.indices["body"]}'
    path = tmp_path / f'{name}.py'
    path.write_text(body)
    monkeypatch.setattr(sys, 'path', list(sys.path))
    try:
        assert run_tests.main([str(path)]) == status
    finally:
        sys.modules.pop(name, None)
    output = capsys.readouterr()
    assert said in output.out + output.err
