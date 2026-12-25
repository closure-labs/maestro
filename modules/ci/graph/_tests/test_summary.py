#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
import datetime as dt
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('summary', Path(__file__).parents[1] / '_source/summary.py')
summary = importlib.util.module_from_spec(spec)
spec.loader.exec_module(summary)


class ObservedSummary(unittest.TestCase):
    def test_signing_timings_exclude_unknown_steps_and_payloads(self):
        start = '2026-12-24T22:37:14Z'
        finish = '2026-12-24T22:40:18Z'
        step = dict(name='Download inventory to sign', conclusion='success',
                    started_at=start, completed_at=finish, inputs='private')
        job = dict(name='Sign protected-main qualification', status='completed',
                   conclusion='success', started_at=start, completed_at=finish,
                   steps=[step, dict(step, name='unrelated')])
        row, = summary.summarize([{'jobs': [job]}], None)
        self.assertEqual(row['phases'], [dict(name=step['name'], conclusion='success', elapsedSeconds=184)])
        self.assertEqual(summary.phase_timings(dict(job, name='other')), [])

    def test_phase_durations_distinguish_skips_failures_and_zero_seconds(self):
        ts = '2026-12-24T22:37:14Z'
        step = dict(name='Download already-qualified media', started_at=ts,
                    completed_at=ts, conclusion='success')
        rows = summary.phase_timings(dict(name='Build, scan and boot appliance', steps=[
            step, dict(step, conclusion='skipped'), dict(step, conclusion=None),
            dict(step, completed_at=None), dict(step, started_at='bad'),
            dict(step, completed_at='2026-12-24T22:37:11Z'),
            dict(step, conclusion='failure', completed_at='2026-12-24T22:37:19Z')]))
        self.assertEqual([r['elapsedSeconds'] for r in rows], [0, None, None, None, None, None, 5])
        self.assertEqual(rows[-1]['conclusion'], 'failure')

    def test_native_activities_are_deduplicated_without_inventing_execution(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            drv, out = '/nix/store/' + 'a' * 32 + '-test.drv', '/nix/store/' + 'b' * 32 + '-test'
            for name, kind, path in [('build', 105, drv), ('substitute', 108, out), ('duplicate', 105, drv)]:
                data = root / (name + '.jsonl')
                data.write_text('@nix ' + json.dumps(dict(action='start', type=kind, fields=[path])) + '\n')
                data.with_name(data.name + '.result.json').write_text('{"exitCode":0}')
            value = summary.activities(root)
            self.assertEqual(value['buildDerivationsObserved'], [drv])
            self.assertEqual(value['substitutionPathsObserved'], [out])
            self.assertEqual(value['incompleteOrFailedTraceCount'], 0)
            (root / 'no-execution.jsonl').write_text('ordinary progress text\n')
            value = summary.activities(root)
            self.assertEqual(value['incompleteOrFailedTraceCount'], 1)
            self.assertEqual(value['buildDerivationsObserved'], [drv])

    def test_overlap_requires_distinct_jobs_and_exact_derivation_paths(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            shared, local, downloaded = ['/nix/store/' + c * 32 + '-qemu' for c in 'abc']
            shared += '.drv'
            local += '.drv'
            for job, paths in [('audit', [shared, local, local]), ('builds/qualification', [shared, downloaded])]:
                file = root / job / 'events.jsonl'
                file.parent.mkdir(parents=True)
                file.write_text(''.join('@nix ' + json.dumps(dict(action='start',
                    type=105 if p.endswith('.drv') else 108, fields=[p])) + '\n' for p in paths))
            native = summary.activities(root)
            self.assertEqual(native['auditAndQualificationBuilds'], [shared])
            target = dict(name='restore', phases=['publish'], derivation=shared, outputs={'out': downloaded})
            candidate = {'targets': {'one': target, 'two': dict(target, name='audit', phases=['validation'])}}
            self.assertEqual(summary.publish_activities(candidate, native), {
                'restore': dict(buildStarted=True, substitutionStarts=[downloaded])})
            target.update(derivation=shared + '.other', outputs={'out': downloaded + '-other'})
            self.assertEqual(summary.publish_activities(candidate, native), {
                'restore': dict(buildStarted=False, substitutionStarts=[])})

    def test_completed_and_running_timings_are_distinguished(self):
        page = {'jobs': [dict(name='Build appliance', status='completed', conclusion='success',
                             started_at='2026-10-26T00:00:00Z', completed_at='2026-10-26T00:00:10Z'),
                         dict(name='Required CI verdict', status='in_progress', conclusion=None,
                              started_at='2026-10-26T00:00:10Z', completed_at=None)]}
        rows = summary.summarize([page], dt.datetime(2026, 10, 26, 0, 0, 20, tzinfo=dt.timezone.utc))
        self.assertEqual([row['elapsedSeconds'] for row in rows], [10, 10])
        self.assertEqual([row['completed'] for row in rows], [True, False])


if __name__ == '__main__':
    unittest.main()
