"""Run the tests in parallel groups, each with its own temporary Postgres."""
import subprocess
import sys
import unittest

GROUPS = 4


def names(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from names(item)
        else:
            yield item.id()


if __name__ == '__main__':
    if len(sys.argv) > 1:
        unittest.main(module=None, argv=['run_tests.py', *sys.argv[1:]])
    import os
    os.environ.pop('TEST_DATABASE_URL', None)  # groups must not share a database
    tests = sorted(names(unittest.defaultTestLoader.loadTestsFromName('test_app')))
    running = [subprocess.Popen([sys.executable, '-m', 'unittest', *tests[i::GROUPS]], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) for i in range(GROUPS)]
    for process in running:
        print(process.communicate()[0])
    print(f'{len(tests)} tests in {GROUPS} groups:', 'FAILED' if any(p.returncode for p in running) else 'all passed')
    sys.exit(any(p.returncode for p in running))
