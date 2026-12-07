#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""The required context cannot consume stale or unreviewed same-SHA evidence."""
import copy
import json
import os
import unittest
from unittest import mock

from test_codeql_findings import API, REPO, HEAD
import codeql_findings as findings
import codeql_verdict as mod


class VerdictAPI(API):
    def __init__(self):
        super().__init__()
        self.runs[0].update(status='in_progress', conclusion=None)
        self.pull = {'state': 'open', 'head': {'sha': HEAD},
                     'base': {'ref': 'main', 'repo': {'full_name': REPO}}}
        self.reviews = [{'id': 7, 'user': {'id': 10, 'login': 'maintainer', 'type': 'User'},
                         'state': 'APPROVED', 'commit_id': HEAD, 'body': 'approved'}]
        self.record = dict(schema=1, repository=REPO, target=HEAD, head=HEAD, pullRequest=7,
                           run=42, attempt=1, digest='f' * 64,
                           artifacts=[[a['id'], a['digest']] for a in self.artifacts],
                           reviewsSha256=findings.review_snapshot(self, REPO, 7))
        self.checks = []
        self.publish()
        self.mutate = lambda endpoint: None

    def publish(self):
        self.checks = [dict(id=100, app={'id': mod.APP_ID}, name=mod.CHECK,
                            head_sha=HEAD, status='completed', conclusion='success',
                            external_id=f'codeql-v1:{self.record["run"]}:{self.record["attempt"]}:{self.record["digest"]}',
                            output={'summary': 'Eligible human decision verified.\n<!-- maestro-codeql-receipt '
                                               + json.dumps(self.record, sort_keys=True, separators=(',', ':')) + ' -->'})]

    def __call__(self, endpoint):
        if hasattr(self, 'mutate'):
            self.mutate(endpoint)
        if '/check-runs?' in endpoint:
            return copy.deepcopy({'total_count': len(self.checks), 'check_runs': self.checks})
        if endpoint == f'repos/{REPO}/actions/runs/42':
            return copy.deepcopy(self.runs[0])
        if endpoint == f'repos/{REPO}/pulls/7':
            return copy.deepcopy(self.pull)
        if '/reviews?' in endpoint:
            return copy.deepcopy(self.reviews)
        return copy.deepcopy(super().__call__(endpoint))

    def verify(self, attempt=1):
        return mod.verify(self, REPO, HEAD, 42, attempt, 'pull_request')


class OrdinaryVerdictAPI(VerdictAPI):
    def __init__(self):
        super().__init__()
        self.original = copy.deepcopy(self.artifacts)
        for artifact in self.original:
            artifact['id'] += 100
            artifact['workflow_run']['id'] = 41
        original = dict(schema=1, repository=REPO, pullRequest=7, head=HEAD,
                        run=41, attempt=1, digest=self.record['digest'],
                        artifacts=[[a['id'], a['digest']] for a in self.original])
        self.ready = [dict(id=90, app={'id': findings.READY_APP_ID}, name=findings.READY_CHECK,
            head_sha=HEAD, status='completed', conclusion='neutral', completed_at='2026-11-09T06:02:00Z',
            external_id='codeql-ready-v1:41:1:' + self.record['digest'],
            output={'summary':'Ready\n<!-- maestro-codeql-report-ready ' + json.dumps(original) + ' -->'})]
        self.reviews[0].update(body='', submitted_at='2026-11-09T06:03:00Z')
        self.record.update(schema=2, acceptance=dict(readyCheckId=90,
            readyCompletedAt='2026-11-09T06:02:00Z', originalRecord=original, reviewId=7),
            reviewsSha256=findings.review_snapshot(self, REPO, 7))
        self.publish()

    def __call__(self, endpoint):
        if hasattr(self, 'mutate'):
            self.mutate(endpoint)
        if 'check_name=CodeQL%20findings%20ready' in endpoint:
            return copy.deepcopy({'total_count':len(self.ready), 'check_runs':self.ready})
        if '/actions/runs/41/artifacts?' in endpoint:
            return copy.deepcopy({'total_count':len(self.original), 'artifacts':self.original})
        return super().__call__(endpoint)


class StartupVerdictAPI(VerdictAPI):
    JOBS = f'repos/{REPO}/actions/runs/42/attempts/1/jobs?per_page=100'

    def __init__(self, *, event='pull_request', direct='queued', listed='queued'):
        super().__init__()
        self.runs[0].update(event=event, status=listed, conclusion=None)
        self.detail = dict(self.runs[0], status=direct)
        self.checks = []
        for job in self.jobs:
            job.update(status='queued', conclusion=None)
        self.verdict_job = dict(id=101, name='Analyze (actions)', run_id=42, run_attempt=1,
                                head_sha=HEAD, status='in_progress', conclusion=None)
        self.jobs.append(self.verdict_job)
        self.job_response = lambda: {'total_count': len(self.jobs), 'jobs': self.jobs}

    def __call__(self, endpoint):
        if endpoint == f'repos/{REPO}/actions/runs/42':
            self.mutate(endpoint)
            return copy.deepcopy(self.detail)
        if endpoint == self.JOBS:
            self.mutate(endpoint)
            self.calls.append(endpoint)
            return copy.deepcopy(self.job_response())
        return super().__call__(endpoint)

    def check_attempt(self):
        return mod.check_attempt(self, REPO, HEAD, 42, 1, self.detail['event'])


class Verdict(unittest.TestCase):
    def test_normal_approval_preserves_original_binding_across_equivalent_rerun(self):
        self.assertTrue(OrdinaryVerdictAPI().verify())

    def test_original_reports_or_ready_receipt_changed_after_app_success_block(self):
        for mutate in (lambda a:a.original[0].update(expired=True),
                       lambda a:a.original[0].update(digest='sha256:'+'0'*64),
                       lambda a:a.original.pop(),
                       lambda a:a.ready.clear(),
                       lambda a:a.ready[0].update(completed_at='2026-11-09T06:04:00Z'),
                       lambda a:a.ready[0].update(app={'id':15368}),
                       lambda a:a.ready[0].update(conclusion='success'),
                       lambda a:a.record['acceptance'].update(reviewId=True)):
            api=OrdinaryVerdictAPI();mutate(api);api.publish()
            with self.subTest(mutate=mutate),self.assertRaises(findings.authority.AuthorityError):
                api.verify()

    def test_original_artifact_race_after_current_snapshot_blocks(self):
        api=OrdinaryVerdictAPI()
        def mutate(endpoint):
            if '/actions/runs/42/artifacts?' in endpoint:
                api.original[0]['expired']=True
        api.mutate=mutate
        with self.assertRaises(findings.authority.AuthorityError):api.verify()

    def test_schema_two_cannot_omit_or_loosen_acceptance_shape(self):
        for change in ({'schema':2}, {'schema':1,'acceptance':{}}, {'schema':2,'acceptance':None}):
            api=VerdictAPI();api.record.update(change);api.publish()
            with self.subTest(change=change),self.assertRaises(findings.authority.AuthorityError):api.verify()

    def test_current_receipt_unblocks_before_whole_workflow_completion(self):
        api = VerdictAPI()
        self.assertEqual(api.runs[0]['status'], 'in_progress')
        self.assertTrue(api.verify())
        self.assertEqual(findings.latest_run(api, REPO, HEAD, 'pull_request')['id'], 42)

    def test_prior_same_sha_run_or_attempt_never_unblocks(self):
        for change in ({'run': 41}, {'attempt': 2}):
            api = VerdictAPI(); api.record.update(change); api.publish()
            self.assertFalse(api.verify())

    def test_failed_job_only_rerun_cannot_reuse_previous_scanners(self):
        api = VerdictAPI()
        api.runs[0]['run_attempt'] = 2
        api.record['attempt'] = 2; api.publish()
        with self.assertRaises(findings.authority.AuthorityError):
            api.verify(attempt=2)

    def test_foreign_app_or_name_and_unbound_green_check_are_not_authority(self):
        for mutate in (lambda a: a.checks[0].update(app={'id': 15368}),
                       lambda a: a.checks[0].update(name='Other check'),
                       lambda a: a.checks[0]['output'].update(summary='success'),
                       lambda a: a.checks[0].update(status='in_progress'),
                       lambda a: a.checks[0].update(conclusion='failure')):
            api = VerdictAPI(); mutate(api)
            with self.subTest(mutate=mutate):
                self.assertFalse(api.verify())

    def test_failed_cancelled_skipped_scanner_blocks(self):
        for conclusion in ('failure', 'cancelled', 'skipped', 'timed_out'):
            api = VerdictAPI(); api.jobs[2]['conclusion'] = conclusion
            with self.subTest(conclusion=conclusion), self.assertRaises(findings.authority.AuthorityError):
                api.verify()

    def test_reports_changed_or_expired_after_app_receipt_block(self):
        for mutate in (lambda a: a.artifacts[0].update(id=99),
                       lambda a: a.artifacts[0].update(digest='sha256:' + 'e' * 64),
                       lambda a: a.artifacts[0].update(expired=True),
                       lambda a: a.artifacts.pop()):
            api = VerdictAPI(); mutate(api)
            with self.subTest(mutate=mutate), self.assertRaises(findings.authority.AuthorityError):
                api.verify()

    def test_dismissal_edit_or_new_review_waits_for_fresh_app_decision(self):
        for mutate in (lambda a: a.reviews[0].update(state='DISMISSED'),
                       lambda a: a.reviews[0].update(body='withdrawn'),
                       lambda a: a.reviews.append(dict(a.reviews[0], id=8, state='CHANGES_REQUESTED'))):
            api = VerdictAPI(); mutate(api)
            with self.subTest(mutate=mutate):
                self.assertFalse(api.verify())

    def test_dismissal_during_artifact_verification_does_not_release_verdict(self):
        api = VerdictAPI()
        def mutate(endpoint):
            if '/artifacts?' in endpoint:
                api.reviews[0]['state'] = 'DISMISSED'
        api.mutate = mutate
        self.assertFalse(api.verify())

    def test_head_change_or_closed_pr_blocks(self):
        for mutate in (lambda a: a.pull['head'].update(sha='b' * 40),
                       lambda a: a.pull.update(state='closed')):
            api = VerdictAPI(); mutate(api)
            with self.subTest(mutate=mutate), self.assertRaises(findings.authority.AuthorityError):
                api.verify()

    def test_newer_scan_and_attempt_race_block(self):
        api = VerdictAPI(); api.runs.append(dict(api.runs[0], id=43))
        with self.assertRaises(findings.authority.AuthorityError):
            api.verify()
        api = VerdictAPI()
        def mutate(endpoint):
            if '/artifacts?' in endpoint:
                api.runs[0]['run_attempt'] = 2
        api.mutate = mutate
        with self.assertRaises(findings.authority.AuthorityError):
            api.verify()

    def test_superseding_authority_failure_during_verification_blocks(self):
        api = VerdictAPI()
        def mutate(endpoint):
            if '/artifacts?' in endpoint:
                api.checks.append(dict(api.checks[0], id=101, conclusion='failure'))
        api.mutate = mutate
        self.assertFalse(api.verify())

    def test_malformed_receipt_or_wrong_binding_blocks(self):
        for change in ({'target': 'b' * 40}, {'repository': 'other/repo'}, {'schema': True},
                       {'pullRequest': True}, {'head': 'invalid'}, {'digest': 'bad'}, {'extra': True}):
            api = VerdictAPI(); api.record.update(change); api.publish()
            with self.subTest(change=change), self.assertRaises(findings.authority.AuthorityError):
                api.verify()

    def test_incomplete_scans_release_the_runner_without_granting_app_authority(self):
        api = VerdictAPI(); api.checks = []
        for job in api.jobs:
            job.update(status='in_progress', conclusion=None)
        with mock.patch.object(findings, 'evidence', side_effect=AssertionError('reports belong to the App')):
            result = mod.check_attempt(api, REPO, HEAD, 42, 1, 'pull_request')
        self.assertEqual(result, {'run': 42, 'attempt': 1, 'authority': 'required'})
        self.assertEqual(api.checks, [])

    def test_queued_workflow_can_acknowledge_the_exact_started_verdict_job(self):
        for event, direct, listed in (
            ('merge_group', 'queued', 'queued'),
            ('pull_request', 'queued', 'in_progress'),
            ('pull_request', 'in_progress', 'queued'),
        ):
            api = StartupVerdictAPI(event=event, direct=direct, listed=listed)
            with self.subTest(event=event, direct=direct, listed=listed), mock.patch.object(
                findings, 'evidence', side_effect=AssertionError('reports belong to the App')
            ):
                self.assertEqual(api.check_attempt(), {'run': 42, 'attempt': 1, 'authority': 'required'})
                self.assertEqual(api.calls.count(api.JOBS), 2)
                self.assertEqual(api.checks, [])
                self.assertFalse(any('/artifacts?' in endpoint for endpoint in api.calls))
                if listed == 'queued':
                    with self.assertRaises(findings.AnalysisPending):
                        findings.latest_attempt(api, REPO, HEAD, event)

    def test_queued_workflow_rejects_missing_duplicate_and_malformed_job_inventory(self):
        for change in ('wrong-job', 'duplicate', 'missing', 'truncated', 'boolean-count'):
            api = StartupVerdictAPI()
            if change == 'wrong-job':
                api.verdict_job['name'] = 'Analyze (python)'
            elif change == 'duplicate':
                api.jobs.append(dict(api.verdict_job, id=102))
            elif change == 'missing':
                api.job_response = lambda: None
            elif change == 'truncated':
                api.job_response = lambda: {'total_count': len(api.jobs) + 1, 'jobs': api.jobs}
            else:
                api.job_response = lambda: {'total_count': True, 'jobs': [api.verdict_job]}
            with self.subTest(change=change), self.assertRaises(findings.authority.AuthorityError):
                api.check_attempt()

    def test_queued_workflow_requires_an_explicit_null_conclusion(self):
        api = StartupVerdictAPI(); del api.detail['conclusion']
        with self.assertRaisesRegex(findings.authority.AuthorityError, 'lifecycle rejected: status=queued'):
            api.check_attempt()

    def test_queued_workflow_rejects_unstarted_or_wrong_identity_verdict_jobs(self):
        for change in (
            {'id': True}, {'id': '101'}, {'id': 0}, {'run_id': 43}, {'run_attempt': 2},
            {'run_attempt': True}, {'head_sha': 'b' * 40}, {'status': 'queued'},
            {'status': 'completed', 'conclusion': 'success'}, {'conclusion': 'cancelled'},
        ):
            api = StartupVerdictAPI(); api.verdict_job.update(change)
            with self.subTest(change=change), self.assertRaises(findings.authority.AuthorityError):
                api.check_attempt()
        for field in ('id', 'conclusion'):
            api = StartupVerdictAPI(); del api.verdict_job[field]
            with self.subTest(missing=field), self.assertRaises(findings.authority.AuthorityError):
                api.check_attempt()

    def test_queued_workflow_rechecks_exact_attempt_and_live_job_after_authority_read(self):
        for change in ('new-run', 'new-attempt', 'direct-attempt', 'cancelled-job'):
            api = StartupVerdictAPI()
            def mutate(endpoint):
                if '/check-runs?' not in endpoint:
                    return
                if change == 'new-run':
                    api.runs.append(dict(api.runs[0], id=43, status='queued'))
                elif change == 'new-attempt':
                    api.runs[0]['run_attempt'] = 2
                elif change == 'direct-attempt':
                    api.detail['run_attempt'] = 2
                else:
                    api.verdict_job.update(status='completed', conclusion='cancelled')
            api.mutate = mutate
            with self.subTest(change=change), self.assertRaises(findings.authority.AuthorityError):
                api.check_attempt()

    def test_started_verdict_job_does_not_release_stale_green_authority(self):
        api = StartupVerdictAPI(); api.record['attempt'] = 2; api.publish()
        with self.assertRaisesRegex(findings.authority.AuthorityError, 'stale authority success'):
            api.check_attempt()

    def test_stale_green_cannot_release_the_required_actions_check(self):
        api = VerdictAPI(); api.record['run'] = 41; api.publish()
        with self.assertRaisesRegex(findings.authority.AuthorityError, 'stale authority success'):
            mod.check_attempt(api, REPO, HEAD, 42, 1, 'pull_request')

    def test_passing_app_conclusions_without_current_authority_are_rejected(self):
        for conclusion in ('success', 'neutral', 'skipped'):
            api = VerdictAPI(); api.record['run'] = 41; api.publish()
            api.checks[0]['conclusion'] = conclusion
            with self.subTest(conclusion=conclusion), self.assertRaises(findings.authority.AuthorityError):
                mod.check_attempt(api, REPO, HEAD, 42, 1, 'pull_request')

    def test_blocking_app_check_finishes_without_waiting_for_review(self):
        for status, conclusion in [('in_progress', None), ('completed', 'failure')]:
            api = VerdictAPI(); api.checks[0].update(status=status, conclusion=conclusion)
            self.assertEqual(mod.check_attempt(api, REPO, HEAD, 42, 1, 'pull_request')['run'], 42)

    def test_newer_attempt_cannot_be_acknowledged_by_an_old_required_context(self):
        api = VerdictAPI(); api.checks = []
        api.runs.append(dict(api.runs[0], id=43))
        with self.assertRaisesRegex(findings.authority.AuthorityError, 'scan identity changed'):
            mod.check_attempt(api, REPO, HEAD, 42, 1, 'pull_request')

    def test_cancelled_source_does_not_wait_for_human_timeout(self):
        api = VerdictAPI(); api.runs[0].update(status='completed', conclusion='cancelled')
        with self.assertRaisesRegex(findings.authority.AuthorityError, 'cancelled'):
            mod.check_attempt(api, REPO, HEAD, 42, 1, 'pull_request')

    def test_current_run_identity_reports_only_mismatched_fields(self):
        for field, value, label in (('id', 99, 'id'), ('run_attempt', 2, 'attempt'),
                                    ('head_sha', 'b' * 40, 'head'), ('event', 'push', 'event'),
                                    ('path', '.github/workflows/ci.yml', 'workflow'),
                                    ('repository', {'full_name': 'other/repo'}, 'repository')):
            with self.subTest(field=field):
                api = VerdictAPI(); api.runs[0][field] = value
                with self.assertRaisesRegex(findings.authority.AuthorityError,
                                            'identity mismatch: ' + label + '$'):
                    mod.check_attempt(api, REPO, HEAD, 42, 1, 'pull_request')

    def test_lifecycle_diagnostics_preserve_rejected_states(self):
        for status, conclusion in [('queued', 'failure'), ('in_progress', 'cancelled'),
                                   ('waiting', None), ('pending', None),
                                   ('requested', None), ('completed', 'failure'),
                                   ('completed', 'timed_out'), ('completed', 'cancelled'),
                                   ('completed', 'neutral'), ('completed', 'skipped'),
                                   ('completed', 'action_required'), ('completed', None)]:
            with self.subTest(status=status, conclusion=conclusion):
                api = VerdictAPI(); api.runs[0].update(status=status, conclusion=conclusion)
                with self.assertRaisesRegex(findings.authority.AuthorityError,
                                            'lifecycle rejected: status=' + status):
                    mod.check_attempt(api, REPO, HEAD, 42, 1, 'pull_request')

    def test_run_response_diagnostics_are_bounded_and_do_not_echo_data(self):
        api = VerdictAPI()
        for response in (None, [], 'secret', dict(api.runs[0], repository=None)):
            with self.subTest(response=response), self.assertRaises(findings.authority.AuthorityError):
                mod.require_current_run(response, REPO, HEAD, 42, 1, 'pull_request')
        api.runs[0].update(status='secret' * 10000, conclusion='secret' * 10000)
        with self.assertRaisesRegex(findings.authority.AuthorityError,
                                    'status=unknown; conclusion=none-or-unknown$'):
            mod.require_current_run(api.runs[0], REPO, HEAD, 42, 1, 'pull_request')

    def test_exact_queue_identity_and_replacement(self):
        api = VerdictAPI(); queue = 'b' * 40
        api.runs[0].update(head_sha=queue, event='merge_group', head_branch='gh-readonly-queue/main/pr-7-abcdef0')
        for job in api.jobs:
            job['head_sha'] = queue
        for artifact in api.artifacts:
            artifact['workflow_run']['head_sha'] = queue
        api.record['target'] = queue; api.publish(); api.checks[0]['head_sha'] = queue
        def reader(endpoint):
            if '/git/ref/heads/' in endpoint:
                return {'object': {'sha': queue}}
            return api(endpoint)
        self.assertTrue(mod.verify(reader, REPO, queue, 42, 1, 'merge_group'))
        api.runs[0]['head_branch'] = 'gh-readonly-queue/main/pr-8-abcdef0'
        with self.assertRaises(findings.authority.AuthorityError):
            mod.verify(reader, REPO, queue, 42, 1, 'merge_group')

    def test_main_only_scans_do_not_invent_pr_authority(self):
        api = VerdictAPI(); api.runs[0]['event'] = 'push'
        with mock.patch.dict(os.environ, {'GITHUB_REF': 'refs/heads/main'}):
            mod.check_attempt(api, REPO, HEAD, 42, 1, 'push')
        with mock.patch.dict(os.environ, {'GITHUB_REF': 'refs/heads/untrusted'}):
            with self.assertRaises(findings.authority.AuthorityError):
                mod.check_attempt(api, REPO, HEAD, 42, 1, 'push')


if __name__ == '__main__':
    unittest.main()
