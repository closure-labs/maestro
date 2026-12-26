# SPDX-License-Identifier: Apache-2.0
"""Observe Linux process exit after the direct supervisor has been reaped."""
from pathlib import Path
import time


def assert_stopped(identities, deadline):
    # A descendant may close its pipes before its final state is visible.
    # Share one observation window across all children and keep the caller's
    # outer timeout. A new process using an old PID is not a surviving child.
    pending = dict(identities)
    if not pending or any(pid <= 0 for pid in pending):
        raise AssertionError('missing or invalid child PID')
    until = min(deadline, time.monotonic() + .5)
    while pending:
        for pid, identity in list(pending.items()):
            try:
                fields = Path(f'/proc/{pid}/stat').read_text().rpartition(')')[2].split()
            except (FileNotFoundError, ProcessLookupError):
                del pending[pid]
                continue
            if fields[0] == 'Z' or (identity is not None and fields[19] != identity[1]):
                del pending[pid]
        if pending:
            if time.monotonic() >= until:
                raise AssertionError(f'descendants survived timeout: {sorted(pending)}')
            time.sleep(.01)
    if time.monotonic() >= deadline:
        raise AssertionError('descendant cleanup exceeded deadline')
