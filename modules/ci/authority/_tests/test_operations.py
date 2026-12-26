# SPDX-License-Identifier: Apache-2.0
"""Real monotonic deadlines clean up descendants; imported verification is required."""
import importlib.util
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[4]
CORE = ROOT / 'ci/decisions' if (ROOT / 'ci').is_dir() else ROOT / 'modules/ci/authority/_source/decisions'
sys.path.insert(0, str(CORE))
import operations


class Budgets(unittest.TestCase):
    def assert_stopped(self, pidfile, started):
        # The supervisor waits for the direct child. A descendant can close
        # its pipes before the kernel exposes its final state in /proc.
        pid = int(pidfile.read_text())
        status = Path(f'/proc/{pid}/stat')
        deadline = min(started + 2, time.monotonic() + .5)
        while True:
            try:
                state = status.read_text().rpartition(')')[2].split()[0]
            except (FileNotFoundError, ProcessLookupError):
                break
            if state == 'Z':
                break
            if time.monotonic() >= deadline:
                self.fail(f'descendant {pid} survived timeout in state {state}')
            time.sleep(.01)
        self.assertLess(time.monotonic() - started, 2)

    def test_nested_deadlines_propagate_remaining_time(self):
        with operations.budget(.4):
            first = operations.remaining(30)
            time.sleep(.03)
            with operations.budget(90):
                self.assertLess(operations.remaining(180), first - .01)
                result = operations.run([sys.executable, '-c',
                    'import os,time; print(float(os.environ["CI_OPERATION_DEADLINE"])-time.monotonic())'],
                    capture_output=True, text=True, timeout=30)
                self.assertLess(float(result.stdout), first)
        self.assertEqual(operations.remaining(30), 30)

    def test_timeout_kills_term_ignoring_descendant_and_removes_transport(self):
        with tempfile.TemporaryDirectory() as temporary:
            pidfile = Path(temporary) / 'descendant'
            script = '''import os,signal,subprocess,sys,time
child=subprocess.Popen([sys.executable,'-c','import signal,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); time.sleep(30)'])
open(sys.argv[1],'w').write(str(child.pid))
signal.signal(signal.SIGTERM,signal.SIG_IGN)
time.sleep(30)
'''
            started = time.monotonic()
            with patch.object(operations, 'KILL_GRACE', .05):
                with self.assertRaises(subprocess.TimeoutExpired):
                    operations.run([sys.executable, '-c', script, str(pidfile)], timeout=.2,
                                   capture_output=True)
            self.assert_stopped(pidfile, started)

    def test_nested_supervisor_cleans_detached_term_ignoring_transport(self):
        with tempfile.TemporaryDirectory() as temporary:
            pidfile = Path(temporary) / 'nested'
            transport = ('import os,signal,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); '
                         + 'open(' + repr(str(pidfile)) + ',"w").write(str(os.getpid())); time.sleep(30)')
            helper = ('import sys; sys.path.insert(0,' + repr(str(CORE)) + '); import operations; '
                      + 'operations.run([sys.executable,"-c",' + repr(transport)
                      + '],timeout=30,capture_output=True)')
            started = time.monotonic()
            with patch.object(operations, 'KILL_GRACE', .05):
                with self.assertRaises(subprocess.TimeoutExpired):
                    operations.run([sys.executable, '-c', helper], timeout=.2, capture_output=True)
            self.assert_stopped(pidfile, started)

    def test_required_import_budget_does_not_inherit_exhausted_optional_time(self):
        with operations.budget(.001):
            time.sleep(.005)
            with self.assertRaises(subprocess.TimeoutExpired):
                operations.remaining(180)
            with operations.budget(600, inherit=False):
                self.assertGreater(operations.remaining(600), 599)


if __name__ == '__main__':
    unittest.main()
