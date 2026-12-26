#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run discovered graph fixtures within the derivation's core budget."""
from concurrent.futures import ProcessPoolExecutor, as_completed
import io
import os
import sys
import time
import unittest


def cases(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from cases(test)
        else:
            yield test


def run_group(tests):
    log = io.StringIO()
    start = time.monotonic()
    result = unittest.TextTestRunner(stream=log).run(unittest.TestSuite(tests))
    output = log.getvalue() if result.skipped or not result.wasSuccessful() else ''
    return result.testsRun, result.wasSuccessful(), time.monotonic() - start, output


def main(directory):
    start = time.monotonic()
    loader = unittest.TestLoader()
    suite = loader.discover(directory, pattern='test_*.py')
    expected = suite.countTestCases()
    if loader.errors or not expected:
        sys.exit('\n'.join(loader.errors) or 'No graph fixtures discovered')
    groups = {}
    for test in cases(suite):
        # Each NativePlan case owns a disposable Git repository. Keep all other
        # modules together, including their module and class setup/teardown.
        module = type(test).__module__
        key = test.id() if module == 'test_plan' and type(test).__name__ == 'NativePlan' else module
        groups.setdefault(key, []).append(test)
    cores = int(os.environ.get('NIX_BUILD_CORES', '1'))
    workers = min(max(1, cores), 3)
    count, passed = 0, True
    with ProcessPoolExecutor(max_workers=workers) as pool:
        jobs = {pool.submit(run_group, group): key for key, group in groups.items()}
        for job in as_completed(jobs):
            number, ok, elapsed, output = job.result()
            count += number
            passed &= ok
            print(f'{jobs[job]} ran {number} tests in {elapsed:.3f}s', flush=True)
            if output:
                print(output, file=sys.stderr)
    print(f'Discovered {expected} graph tests, workers={workers}')
    print(f'Ran {count} tests in {time.monotonic() - start:.3f}s')
    return 0 if passed and count == expected else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1]))
