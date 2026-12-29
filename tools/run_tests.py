#!/usr/bin/env python3
"""Runs every test in the given test files, for a Python that has no pytest.

The Mac test programs (tools/ios_test.py, tools/macos_test.py) run on Macs where only the system Python is there.
They used to run a test file as a script, and each file listed its own tests at the end, so a test added later was
left out until somebody noticed. This runs what pytest would collect from the file: each `test_*` function, and each
`unittest.TestCase`. The one fixture it knows is `tmp_path`; it refuses a test that asks for anything else, or that has
a pytest mark, so such a file has to run under pytest.

A skipped test is a failure here. The caller chose the file because this machine can run it.
"""
import argparse
import importlib
import inspect
import pathlib
import sys
import tempfile
import traceback
import unittest

FIXTURES = ('tmp_path',)


def skip_exceptions():
    """What a test raises to skip itself: unittest's exception, and pytest's when pytest is there."""
    try:
        import pytest
    except ImportError:
        return (unittest.SkipTest,)
    return (unittest.SkipTest, pytest.skip.Exception)


def problems(name, function):
    """Why this runner cannot run a test function as pytest would."""
    unknown = [parameter for parameter in inspect.signature(function).parameters if parameter not in FIXTURES]
    if unknown:
        yield f'{name} asks for {", ".join(unknown)}; only {", ".join(FIXTURES)} is supplied here'
    if getattr(function, 'pytestmark', None):
        yield f'{name} has a pytest mark'


def call(function):
    with tempfile.TemporaryDirectory() as folder:
        supplied = {'tmp_path': pathlib.Path(folder).resolve()}
        function(**{name: supplied[name] for name in inspect.signature(function).parameters})


def tests_in(module):
    """The tests of one module, in the order they are written: (name, callable), a class giving one for each method."""
    for name, value in list(vars(module).items()):
        if name.startswith('test') and inspect.isfunction(value):
            yield name, value
        elif isinstance(value, type) and issubclass(value, unittest.TestCase) and value.__module__ == module.__name__:
            yield name, value


def run_file(path):
    """Runs one file's tests and returns (how many passed, what failed)."""
    sys.path.insert(0, str(path.parent))
    module = importlib.import_module(path.stem)
    passed, failed = 0, []
    for name, test in tests_in(module):
        if isinstance(test, type):
            suite = unittest.defaultTestLoader.loadTestsFromTestCase(test)
            result = unittest.TextTestRunner(stream=sys.stderr).run(suite)
            bad = [f'{case.id()}: failed' for case, _ in result.failures + result.errors]
            bad += [f'{case.id()}: skipped ({reason})' for case, reason in result.skipped]
            bad += [f'{case.id()}: passed though it is marked as an expected failure'
                    for case in result.unexpectedSuccesses]
            failed += bad
            passed += result.testsRun - len(bad)
            continue
        refused = list(problems(name, test))
        if refused:
            failed += refused
            continue
        try:
            call(test)
        except skip_exceptions() as reason:
            failed.append(f'{name}: skipped ({reason})')
        except (Exception, SystemExit):
            traceback.print_exc()
            failed.append(f'{name}: failed')
        else:
            passed += 1
    if not passed and not failed:
        failed.append('there is no test in this file')
    return passed, failed


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.partition('\n')[0])
    parser.add_argument('files', nargs='+', type=pathlib.Path, metavar='FILE')
    failures = 0
    for path in parser.parse_args(argv).files:
        passed, failed = run_file(path.resolve())
        print(f'{path}: {passed} passed' + (f', {len(failed)} not' if failed else ''), flush=True)
        for line in failed:
            print(f'  {line}', file=sys.stderr, flush=True)
        failures += len(failed)
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
