"""Every test file is run in full by some job.

A file can be left out without a sign: a job's list of files names the ones it knows, a file run as a script lists its
own tests at the end, and a test that needs a Mac skips itself on Linux. The harness folder has its own guard
(test_probe_conventions.py, Rule H).
"""
import ast
import functools
import re
import subprocess
import sys
from pathlib import Path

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
MANUAL = {'tools/ios_benchmark_overlay_test.py': 'drives the overlay on a simulator that is already booted',
          'tools/test_import_layout.py': 'creates a simulator and needs `--output`; it has no test functions'}
SKIP_CALLS = {'skip', 'skipif', 'skipIf', 'skipUnless', 'skipTest', 'SkipTest'}
# A call with one of these set to True needs Xcode or macOS, and `cc.build` and `run_probe` skip the test without it...
APPLE_OPTIONS = {'apple', 'darwin_only'}
# ...except these, which only put a command line together.
COMMAND_BUILDERS = {'command', 'choose_compiler'}
APPLE_WORDS = re.compile(r'darwin|xcrun|ditto|apple|macos|foundation|xcode|llvm|sdl3', re.IGNORECASE)
# Files whose skip only sounds Mac-only, with the reason they need no Mac.
RUNS_ON_LINUX = {'tools/test_ios_guest_build.py': 'the condition is `os.name != "posix"`, so the Linux job runs it',
                 'tools/test_probekit_cc.py': 'its Apple builds run a stand-in for xcrun'}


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


def called_name(call):
    return ast.unparse(call.func).split('.')[-1]


def imported_helpers(tree):
    """The names a file calls to reach a function of another file in tools/ that skips off macOS."""
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for name in node.names:
                names |= {f'{name.asname or name.name}.{helper}' for helper in helpers_that_skip(name.name)}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names |= {name.asname or name.name for name in node.names if name.name in helpers_that_skip(node.module)}
    return names


@functools.lru_cache(maxsize=None)
def helpers_that_skip(module):
    """The functions of tools/<module>.py that skip the calling test off macOS, whatever they are called with. A skip that
    a parameter decides (`run_probe`'s `darwin_only`) is the caller's: APPLE_OPTIONS finds it there."""
    path = TOOLS / f'{module}.py'
    if not path.is_file():
        return frozenset()
    source = path.read_text()
    lines = mac_only_skips(source, follow=False)
    return frozenset(node.name for node in ast.parse(source).body if isinstance(node, ast.FunctionDef)
                     and not APPLE_OPTIONS & {argument.arg for argument in node.args.args + node.args.kwonlyargs}
                     and any(node.lineno <= line <= node.end_lineno for line in lines))


def mac_only_skips(source, follow=True):
    """The lines that skip a test off macOS: a skip whose own words, or the `if` around it, name Apple's platform or tools,
    an Apple build (`cc.build(apple=True)` skips with no Xcode), and a call to a helper in tools/ that does either
    itself (`follow`)."""
    tree = ast.parse(source)
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    helpers = imported_helpers(tree) if follow else set()
    lines = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if ast.unparse(node.func) in helpers or called_name(node) not in COMMAND_BUILDERS and any(
                word.arg in APPLE_OPTIONS and isinstance(word.value, ast.Constant) and word.value.value is True
                for word in node.keywords):
            lines.append(node.lineno)
        if called_name(node) not in SKIP_CALLS:
            continue
        words, parent = ast.unparse(node), parents.get(node)
        while parent and not isinstance(parent, (ast.If, ast.FunctionDef)):
            parent = parents.get(parent)
        if isinstance(parent, ast.If):
            words += ast.unparse(parent.test)
        if APPLE_WORDS.search(words):
            lines.append(node.lineno)
    return sorted(set(lines))


def run_by_the_apple_job():
    """The test files the Apple job runs by name, outside `ci_test.py --apple`."""
    return ({word for words in native_runs() for word in words}
            | {word for _, step in workflow_steps('ios.yml') for word in re.findall(r'tools/test_\w+\.py', step['run'])})


def test_every_file_with_a_mac_only_skip_runs_on_a_mac():
    covered = set(ci_test.apple_files()) | run_by_the_apple_job() | set(RUNS_ON_LINUX) | set(MANUAL)
    missing = [name for name in ci_test.test_files() if name not in covered and mac_only_skips((ROOT / name).read_text())]
    assert not missing, f'no job runs their Mac-only tests; add them to APPLE_FILES in tools/ci_test.py: {missing}'


def test_the_apple_list_has_only_files_that_need_it():
    listed = ci_test.apple_files()
    assert listed == sorted(set(listed)) and set(listed) <= set(ci_test.test_files())
    assert not set(listed) & run_by_the_apple_job(), 'the Apple job already runs these'
    idle = [name for name in listed + list(RUNS_ON_LINUX) if not mac_only_skips((ROOT / name).read_text())]
    assert not idle, f'no Mac-only skip is left in these: {idle}'
    empty = [name for name in listed if not collected_tests((ROOT / name).read_text())]
    assert not empty, f'pytest collects nothing from these, so listing them runs nothing; see STANDALONE: {empty}'


def linux_run(monkeypatch, skipped, *arguments):
    """The exit status of a Linux job whose tests all pass or skip, with these skips in its report."""
    monkeypatch.setattr(ci_test, 'run', lambda *arguments, **_: None)
    monkeypatch.setattr(ci_test, 'skipped_tests', lambda report: skipped)
    monkeypatch.setattr(sys, 'platform', 'linux')
    monkeypatch.setattr(sys, 'argv', ['ci_test.py', *(arguments or ['--linux'])])
    return ci_test.main()


def test_a_skip_nobody_explained_fails_the_linux_jobs(monkeypatch, capsys):
    skipped = {'test_new.py::test_a': 'no release tag'}
    assert linux_run(monkeypatch, skipped) == 1
    assert 'test_new.py::test_a was skipped, so no job runs it: no release tag' in capsys.readouterr().err
    assert linux_run(monkeypatch, skipped, '--linux', '--shard', '2/4') == 1
    assert linux_run(monkeypatch, skipped, '--shard', '2/4') == 0, 'a run by hand may lack a tool'


def test_a_skip_another_job_makes_up_for_or_the_list_explains_passes_on_linux(monkeypatch):
    explained = [f'{ci_test.APPLE_FILES[0]}::test_a', f'{ci_test.OTHER_APPLE_RUNS[0]}::Cases::test_a',
                 *ci_test.GUEST_BUILD_TESTS, *ci_test.ALLOWED_SKIPS, f'{next(iter(ci_test.ALLOWED_SKIPS))}[one.two]']
    for reason in ('needs macOS', 'no LLVM clang at /opt/homebrew/opt/llvm/bin/clang'):
        assert linux_run(monkeypatch, {test: reason for test in explained}) == 0


def test_an_apple_file_that_skips_for_something_else_fails_on_linux(monkeypatch, capsys):
    """The Apple job makes up for a missing Mac. Any other reason means the Linux job lost a tool it should have."""
    for file in (ci_test.APPLE_FILES[0], ci_test.OTHER_APPLE_RUNS[0]):
        for reason in ('no C compiler', 'tools/test_a.py:12: A C compiler is required', 'no guest compile commands', ''):
            assert linux_run(monkeypatch, {f'{file}::test_a': reason}) == 1
            assert f'{file}::test_a was skipped' in capsys.readouterr().err


def test_the_other_apple_runs_are_run_by_the_apple_job():
    listed = [f'tools/{name}' for name in ci_test.OTHER_APPLE_RUNS]
    assert listed == sorted(set(listed)) and set(listed) <= run_by_the_apple_job()


def test_every_test_named_for_its_skip_exists_and_runs_nowhere_else():
    """A renamed test leaves its entry behind, and an entry for a file the Apple job runs hides nothing."""
    names = [*ci_test.ALLOWED_SKIPS, *ci_test.GUEST_BUILD_TESTS]
    assert len(names) == len(set(names))
    wrong = []
    for name in names:
        file, *_, test = name.split('::')
        if not re.search(rf'^\s*def {test}\(', (ROOT / 'tools' / file).read_text(), re.MULTILINE):
            wrong.append(name)
    assert not wrong, f'no such test: {wrong}'
    elsewhere = {*ci_test.APPLE_FILES, *ci_test.OTHER_APPLE_RUNS}
    assert not [name for name in ci_test.ALLOWED_SKIPS if name.split('::')[0] in elsewhere]
    assert all(reason.strip() for reason in ci_test.ALLOWED_SKIPS.values())


def test_the_guest_build_run_fails_on_a_skip_and_the_apple_run_leaves_its_tests_out(monkeypatch, capsys):
    commands = []
    monkeypatch.setattr(ci_test, 'run', lambda *arguments, **options: commands.append((arguments, options.get('env'))))
    monkeypatch.setattr(ci_test, 'guest_build_environment', lambda: {'PATH': 'llvm'})
    monkeypatch.setattr(ci_test, 'skipped_tests', lambda report: {})
    assert ci_test.run_guest_build([], None) == 0
    (words, environment), = commands
    assert {f'tools/{test}' for test in ci_test.GUEST_BUILD_TESTS} <= set(words) and environment == {'PATH': 'llvm'}
    commands.clear()
    assert ci_test.run_apple([], None) == 0
    assert {f'--deselect=tools/{test}' for test in ci_test.GUEST_BUILD_TESTS} <= set(commands[0][0])
    monkeypatch.setattr(ci_test, 'skipped_tests', lambda report: {'test_array_bounds.py::test_a': 'no build.ninja'})
    assert ci_test.run_guest_build([], None) == 1
    assert 'no build.ninja' in capsys.readouterr().err


def test_each_standalone_program_runs_on_the_systems_it_can(monkeypatch):
    assert ci_test.LINUX_ONLY | ci_test.MAC_ONLY < ci_test.STANDALONE and not ci_test.LINUX_ONLY & ci_test.MAC_ONLY
    assert not ci_test.STANDALONE & set(ci_test.test_files())
    commands = []
    monkeypatch.setattr(ci_test, 'run', lambda *arguments, **_: commands.append(arguments[1:]))
    monkeypatch.setattr(ci_test, 'skipped_tests', lambda report: {})
    assert ci_test.run_apple([], None) == 0
    assert commands[1:] == [(f'tools/{name}',) for name in sorted(ci_test.STANDALONE - ci_test.LINUX_ONLY)]
    commands.clear()
    monkeypatch.setattr(sys, 'platform', 'linux')
    monkeypatch.setattr(sys, 'argv', ['ci_test.py', '--linux'])
    assert ci_test.main() == 0
    expected = [(f'tools/{name}',) for name in sorted(ci_test.STANDALONE - ci_test.MAC_ONLY)]
    assert commands[-len(expected):] == expected and not {(f'tools/{name}',) for name in ci_test.MAC_ONLY} & set(commands)


@pytest.mark.parametrize('platform, arguments', [('linux', ['--linux']), ('linux', []), ('darwin', []), ('darwin', ['--apple']),
                                                 ('darwin', ['--guest-build'])])
def test_a_passing_run_names_every_file_it_left_out(monkeypatch, capsys, platform, arguments):
    ran = set()
    monkeypatch.setattr(ci_test, 'run', lambda *command, **_: ran.update(Path(part).name for part in command))
    monkeypatch.setattr(ci_test, 'skipped_tests', lambda report: {})
    monkeypatch.setattr(ci_test, 'guest_build_environment', dict)
    monkeypatch.setattr(sys, 'platform', platform)
    monkeypatch.setattr(sys, 'argv', ['ci_test.py', *arguments])
    assert ci_test.main() == 0
    said = capsys.readouterr().out
    pytest_files = {Path(name).name for name in ci_test.test_files()}
    for name in sorted(ci_test.APPLE_PROBES | ci_test.STANDALONE):
        assert (name in ran) != (name in said), f'{name}: ran {name in ran}, named as left out {name in said}'
    left = pytest_files - ran
    assert not left or f'did not run {len(left)} test files' in said


def test_a_part_says_there_are_other_parts():
    assert 'part 2 of 4' in '\n'.join(ci_test.not_run(linux=True, part=(2, 4)))


def test_the_jobs_run_the_lists():
    assert always_run('ci.yml', 'tools/ci_test.py --linux --shard')
    assert always_run('ios.yml', 'python3 tools/ios_test.py')
    assert always_run('ios.yml', 'tools/ci_test.py --apple')
    assert always_run('ios.yml', 'tools/ci_test.py --guest-build')
    assert ['tools/macos_test.py'] in native_runs() or always_run('ios.yml', 'python3 tools/macos_test.py')


@pytest.mark.parametrize('source', [
    "@pytest.mark.skipif(sys.platform != 'darwin', reason='x')\ndef test_a(): pass",
    "def test_a():\n    if not shutil.which('xcrun'):\n        raise unittest.SkipTest('no tool')",
    "def test_a():\n    if not found:\n        pytest.skip('needs Foundation')",
    "@unittest.skipUnless(cc.available(apple=True), 'no compiler')\nclass A(unittest.TestCase): pass",
    "def test_a():\n    cc.build([source], output=binary, apple=True)",
    "class A(unittest.TestCase):\n    def test_a(self):\n        run_probe(self, ['a.c'], darwin_only=True)",
    "class A(unittest.TestCase):\n    def test_a(self):\n        if sys.platform != 'darwin':\n            self.skipTest('x')",
    "import menu_probe_build as menus\ndef test_a():\n    menus.build_probe(folder, probe)",
    "from menu_probe_build import build_probe\ndef test_a():\n    build_probe(folder, probe)"])
def test_a_mac_only_skip_is_seen(source):
    assert mac_only_skips(source)


@pytest.mark.parametrize('source', [
    "# xcrun\ndef test_a():\n    if not shutil.which('cc'):\n        pytest.skip('no C compiler')",
    "def test_a():\n    if sys.platform == 'darwin':\n        flags = ['-arch']",
    "def test_a():\n    cc.build(source, apple=False)",
    "def test_a():\n    cc.build(source, apple=apple)",
    "def test_a():\n    assert cc.command(['a.c'], output='a', apple=True)[0] == 'xcrun'",
    "from c_probe import run_probe\nclass A(unittest.TestCase):\n    def test_a(self):\n        run_probe(self, ['a.c'])",
    "import menu_probe_build\ndef test_a():\n    assert menu_probe_build.__doc__"])
def test_another_skip_is_not_a_mac_only_one(source):
    assert not mac_only_skips(source)


def test_the_jobs_that_need_release_tags_fetch_them_first():
    """A checkout is one commit deep and has no tags, and the tests that read a release skip without its tag."""
    jobs = yaml.safe_load((ROOT / '.github/workflows/ci.yml').read_text())['jobs'].values()
    commands = [[step.get('run', '') for step in job['steps']] for job in jobs]
    linux = [steps for steps in commands if any('tools/ci_test.py --linux' in text for text in steps)]
    assert linux
    for steps in linux:
        fetch = [at for at, text in enumerate(steps) if text.startswith('git fetch ') and 'refs/tags/visr-v*' in text]
        assert fetch and fetch[0] < next(at for at, text in enumerate(steps) if 'tools/ci_test.py --linux' in text)


def test_a_skip_in_a_report_is_found_and_an_expected_failure_is_not(tmp_path):
    report = tmp_path / 'report.xml'
    report.write_text('<testsuites><testsuite><testcase classname="tools.test_a" name="test_x">'
                      '<skipped type="pytest.skip" message="needs a tool"/></testcase>'
                      '<testcase classname="tools.test_a" name="test_y"><skipped type="pytest.xfail" message="known"/>'
                      '</testcase><testcase classname="tools.test_a" name="test_z"/></testsuite></testsuites>')
    assert ci_test.skipped_tests(report) == {'test_a.py::test_x': 'needs a tool'}


@pytest.mark.parametrize('body, name', [
    ("import pytest\ndef test_x():\n    pytest.skip('no tool')\n", 'test_x'),
    ("import pytest\n@pytest.mark.parametrize('n', ['a.b'])\ndef test_x(n):\n    pytest.skip('no tool')\n", 'test_x[a.b]'),
    ("import unittest\nclass Cases(unittest.TestCase):\n    def test_x(self):\n        self.skipTest('no tool')\n",
     'Cases::test_x'),
    ("import pytest\npytest.skip('no tool', allow_module_level=True)\n", None)])
def test_a_skipped_test_is_named_by_its_file(tmp_path, body, name):
    folder = tmp_path / 'tools'
    folder.mkdir()
    (folder / 'test_case.py').write_text(body)
    report = tmp_path / 'report.xml'
    subprocess.run([sys.executable, '-m', 'pytest', '--quiet', f'--rootdir={tmp_path}', f'--junitxml={report}',
                    'tools/test_case.py'], cwd=tmp_path, capture_output=True)
    (found, reason), = ci_test.skipped_tests(report).items()
    assert found == '::'.join(filter(None, ['test_case.py', name])) and 'no tool' in reason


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


def test_a_skip_for_want_of_apples_tools_says_so():
    """`unexpected_skips` knows such a skip only by its reason, and only a Linux run would show one that is not clear"""
    call = re.compile(r'skipif\(\s*not cc\.available\(apple=True\),\s*reason=(["\'])(.*?)\1\s*\)', re.S)
    reasons = [(path.name, found[2]) for path in sorted((ROOT / 'tools').glob('test_*.py'))
               for found in call.finditer(path.read_text())]
    assert len(reasons) > 3
    assert not [row for row in reasons if not ci_test.NEEDS_A_MAC.search(row[1])]
