#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Reject missing, interrupted or unjustifiably skipped consolidated-job obligations."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

VERDICT = Path(os.environ.get('MAESTRO_VERDICT_SOURCE', Path(__file__).parents[4] / 'modules/ci/checks/_source/verdict.sh'))


def route(mode):
    required = mode != 'skip'
    return dict(schema_version=4, retained_evidence=None, publish_required=False, qualification=dict(
        required=required, mode=mode, artifact_run_id=1 if required else None,
        media_run_id=1 if required else None, evidence_run_id=1 if required else None,
        media_input='a' * 64 if required else None, evidence_input='b' * 64 if required else None))


class VerdictTests(unittest.TestCase):
    def execute(self, mode='qualify-media', *, graph=None, **changes):
        env = dict(os.environ, INCOMING_SECRET_RESULT='success', PREFLIGHT_RESULT='success',
                   ROUTE_RESULT='success', AUDIT_RESULT='success',
                   CI_PLAN=json.dumps(route(mode)),
                   GITHUB_EVENT_NAME='pull_request', GITHUB_REF='refs/pull/1/merge', GITHUB_SHA='c' * 40,
                   GITHUB_REPOSITORY='closure-labs/maestro', GITHUB_RUN_ID='1', GITHUB_RUN_ATTEMPT='1',
                   QUALIFICATION_RESULT='success', SCAN_RESULT='success', SECURITY_RESULT='success', SIGNING_RESULT='skipped',
                   GRAPH_RESULT_REQUIRED='false')
        if mode == 'skip':
            env.update(QUALIFICATION_RESULT='skipped', SCAN_RESULT='skipped', SECURITY_RESULT='skipped',
                       GITHUB_EVENT_NAME='workflow_dispatch', VALIDATE_ONLY='true')
        env.update(changes)
        with tempfile.TemporaryDirectory() as work:
            if graph is not None:
                graph_dir = Path(work) / 'ci-graph'
                graph_dir.mkdir()
                manifest = b'{"schemaVersion":1}\n'
                (graph_dir / 'plan.json').write_bytes(manifest)
                (graph_dir / 'route.json').write_text(json.dumps(graph.get('route', route('skip'))))
                if 'CI_GRAPH_PLAN_SHA256' not in changes:
                    env['CI_GRAPH_PLAN_SHA256'] = hashlib.sha256(manifest).hexdigest()
                verifier = Path(work) / 'maestro-ci-graph'
                verifier.write_text(f'#!{shutil.which("bash")}\nset -e\n'
                                    '[[ "$#" -eq 2 && "$1" == --verify-repository-only && "$2" == ci-graph ]]\n'
                                    f'exit {graph.get("status", 0)}\n')
                verifier.chmod(0o700)
                env['PATH'] = work + os.pathsep + env['PATH']
            if 'CI_RESULT_SHA256' in changes and changes['CI_RESULT_SHA256'] != 'missing':
                result = dict(schemaVersion=int(changes.get('RESULT_SCHEMA','2')),validationMode=changes.get('RESULT_VALIDATION_MODE','complete-audit'),
                    auditReferenceSha256=changes.get('RESULT_AUDIT_REFERENCE','e'*64),completeAuditSha256='f'*64,
                    jobs={k:'success' for k in ('AUDIT_RESULT','SCAN_RESULT','QUALIFICATION_RESULT')},planSha256='d' * 64, producer={
                    'GITHUB_REPOSITORY': env['GITHUB_REPOSITORY'], 'GITHUB_SHA': env['GITHUB_SHA'], 'GITHUB_RUN_ID': '1', 'GITHUB_RUN_ATTEMPT': '1'},
                    completeValidationRequired=True, schedulingMode=changes.get('RESULT_SCHEDULING_MODE', 'shadow'))
                data = json.dumps(result).encode()
                (Path(work) / 'ci-result.json').write_bytes(data)
                if changes['CI_RESULT_SHA256'] == 'valid':
                    env['CI_RESULT_SHA256'] = hashlib.sha256(data).hexdigest()
            return subprocess.run(['bash', str(VERDICT)], cwd=work, env=env, capture_output=True).returncode

    def test_retired_comparison_cannot_replace_the_required_complete_audit(self):
        self.assertEqual(self.execute(COMPARISON_RESULT='skipped'),0)
        self.assertNotEqual(self.execute(AUDIT_RESULT='skipped',COMPARISON_RESULT='success'),0)
        for change in (dict(RESULT_SCHEMA='1'),dict(RESULT_VALIDATION_MODE='comparison'),dict(RESULT_AUDIT_REFERENCE='')):
            with self.subTest(change=change):
                self.assertNotEqual(self.execute(CI_RESULT_SHA256='valid',CI_GRAPH_PLAN_SHA256='d'*64,**change),0)

    def test_each_route_requires_all_applicable_results(self):
        for mode in ('qualify-media', 'qualify-media-reuse-evidence', 'refresh-evidence', 'reuse', 'skip'):
            with self.subTest(mode=mode):
                self.assertEqual(self.execute(mode), 0)

    def test_missing_interrupted_or_unjustified_skips_rejected(self):
        for key in ('INCOMING_SECRET_RESULT', 'PREFLIGHT_RESULT', 'ROUTE_RESULT', 'AUDIT_RESULT',
                    'QUALIFICATION_RESULT', 'SCAN_RESULT', 'SECURITY_RESULT'):
            for status in ('', 'failure', 'cancelled', 'skipped'):
                with self.subTest(key=key, status=status):
                    self.assertNotEqual(self.execute(**{key: status}), 0)

    def test_incoming_secrets_required_for_every_incoming_event_and_route(self):
        for event in ('pull_request', 'merge_group'):
            for mode in ('qualify-media', 'reuse', 'refresh-evidence'):
                for status in ('', 'failure', 'cancelled', 'skipped'):
                    with self.subTest(event=event, mode=mode, status=status):
                        self.assertNotEqual(self.execute(mode, GITHUB_EVENT_NAME=event, INCOMING_SECRET_RESULT=status), 0)

    def test_paths_and_force_controls_cannot_justify_skipped_qualification(self):
        self.assertNotEqual(self.execute('skip', GITHUB_EVENT_NAME='pull_request'), 0)
        self.assertNotEqual(self.execute('skip', GITHUB_EVENT_NAME='merge_group'), 0)
        self.assertNotEqual(self.execute('skip', VALIDATE_ONLY='false'), 0)
        self.assertNotEqual(self.execute('skip', FORCE_BUILD='true'), 0)
        self.assertNotEqual(self.execute('skip', FORCE_ARTIFACT='true'), 0)

    def test_incoming_repository_only_skip_requires_bound_graph_proof_and_all_audit_jobs(self):
        for event in ('pull_request', 'merge_group'):
            env = dict(GITHUB_EVENT_NAME=event, VALIDATE_ONLY='false')
            with self.subTest(event=event):
                self.assertEqual(self.execute('skip', graph={}, **env), 0)
                self.assertNotEqual(self.execute('skip', **env), 0)
                self.assertNotEqual(self.execute('skip', graph={'status': 1}, **env), 0)
                self.assertNotEqual(self.execute('skip', graph={'route': route('reuse')}, **env), 0)
                self.assertNotEqual(self.execute('skip', graph={}, CI_GRAPH_PLAN_SHA256='f' * 64, **env), 0)
                for job in ('INCOMING_SECRET_RESULT', 'PREFLIGHT_RESULT', 'ROUTE_RESULT', 'AUDIT_RESULT'):
                    self.assertNotEqual(self.execute('skip', graph={}, **{job: 'skipped'}, **env), 0)
                for job in ('QUALIFICATION_RESULT', 'SCAN_RESULT', 'SECURITY_RESULT', 'SIGNING_RESULT'):
                    self.assertNotEqual(self.execute('skip', graph={}, **{job: 'success'}, **env), 0)

    def test_repository_only_graph_cannot_skip_forbidden_events_or_force_requests(self):
        for overrides in ({'GITHUB_EVENT_NAME': 'push', 'GITHUB_REF': 'refs/heads/main'},
                          {'GITHUB_EVENT_NAME': 'schedule'}, {'GITHUB_EVENT_NAME': 'workflow_dispatch'},
                          {'FORCE_BUILD': 'true'}, {'FORCE_ARTIFACT': 'true'}):
            env = dict(GITHUB_EVENT_NAME='pull_request', VALIDATE_ONLY='false')
            env.update(overrides)
            with self.subTest(overrides=overrides):
                self.assertNotEqual(self.execute('skip', graph={}, **env), 0)
        self.assertNotEqual(self.execute('skip', graph={}, GITHUB_EVENT_NAME='pull_request'), 0)

    def test_merge_queue_never_signs_and_main_requires_signing(self):
        self.assertEqual(self.execute(GITHUB_EVENT_NAME='merge_group', GITHUB_REF='refs/heads/gh-readonly-queue/main/pr-1'), 0)
        self.assertNotEqual(self.execute(GITHUB_EVENT_NAME='merge_group', SIGNING_RESULT='success'), 0)
        self.assertNotEqual(self.execute(GITHUB_EVENT_NAME='push', GITHUB_REF='refs/heads/main'), 0)
        self.assertEqual(self.execute(GITHUB_EVENT_NAME='push', GITHUB_REF='refs/heads/main', SIGNING_RESULT='success'), 0)

    def test_bound_result_missing_or_corrupt_cannot_satisfy_gate(self):
        self.assertEqual(self.execute(GRAPH_RESULT_REQUIRED='true', CI_RESULT_SHA256='valid', CI_GRAPH_PLAN_SHA256='d' * 64), 0)
        for digest in ('missing', 'f' * 64):
            self.assertNotEqual(self.execute(GRAPH_RESULT_REQUIRED='true', CI_RESULT_SHA256=digest, CI_GRAPH_PLAN_SHA256='d' * 64), 0)
        self.assertNotEqual(self.execute(GRAPH_RESULT_REQUIRED='true', CI_RESULT_SHA256='valid', CI_GRAPH_PLAN_SHA256='f' * 64), 0)

    def test_scheduling_mode_must_match_planned_protected_result(self):
        bound = dict(GRAPH_RESULT_REQUIRED='true', CI_RESULT_SHA256='valid', CI_GRAPH_PLAN_SHA256='d' * 64)
        self.assertNotEqual(self.execute(**bound, RESULT_SCHEDULING_MODE='active'), 0)
        self.assertNotEqual(self.execute(**bound, GRAPH_SCHEDULING_MODE='active'), 0)
        self.assertEqual(self.execute(**bound, GRAPH_SCHEDULING_MODE='active', RESULT_SCHEDULING_MODE='active'), 0)
        self.assertNotEqual(self.execute(**bound, GRAPH_SCHEDULING_MODE='unknown'), 0)

    def test_legacy_plan_still_requires_full_audit(self):
        value = route('qualify-media')
        value.pop('retained_evidence')
        value['schema_version'] = 3
        self.assertEqual(self.execute(CI_PLAN=json.dumps(value)), 0)
        self.assertNotEqual(self.execute(CI_PLAN=json.dumps(value), AUDIT_RESULT='skipped'), 0)


if __name__ == '__main__':
    unittest.main()
