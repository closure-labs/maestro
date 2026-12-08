# SPDX-License-Identifier: Apache-2.0
"""Verify the native publisher and its immutable upstream XO bindings."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[2] / '_source' / 'decisions'
sys.path.insert(0, str(SOURCE))

import xo_native_handoff as native
from security_decisions import canonical_hash

REPOSITORY = 'closure-labs/xo-nixpkg'
PUBLISH_WORKFLOW = '.github/workflows/publish.yml'
QUALIFY_WORKFLOW = '.github/workflows/qualification.yml'
POLICY_PATH = 'ci/publication-policy.json'
REQUEST_PATH = '.github/release-request.json'
PROFILES = ('xo-latest', 'xo-stable', 'xo-rolling', 'libvhdi')
MAIN = 'a' * 40
PUBLISHER = 'b' * 40
REVISION = 'c' * 40
JOURNAL = 'd' * 40
BLOB = 'e' * 40
PUBLICATION = {'runId': 47590658985, 'runAttempt': 1}
QUALIFICATION = {'runId': 47586267802, 'runAttempt': 1}
STORE = '/nix/store/' + '1' * 32 + '-xen-orchestra-ce-6.11.0'
NAR = 'sha256-AhGs78omRBzas7dpPRWnAVxMh0xKZ8BBBnD4Y7Ieu8Q='
REFERENCE = 'ghcr.io/closure-labs/xo-nixpkg-products@sha256:' + '2' * 64
PACKET_DIGEST = '3' * 64


class NativeHandoff(unittest.TestCase):
    def setUp(self):
        self.prefix = f'repos/{REPOSITORY}'
        self.publisher_route = f'{self.prefix}/actions/runs/{PUBLICATION["runId"]}/attempts/1'
        self.jobs_route = self.publisher_route + '/jobs?per_page=100'
        self.cfg = {
            'schema': 1, 'approvalMode': 'github-pr-v1', 'enabled': True,
            'repository': REPOSITORY, 'policyPath': POLICY_PATH,
            'environment': 'publication', 'profiles': list(PROFILES),
            'producerWorkflows': [QUALIFY_WORKFLOW], 'publisherWorkflow': PUBLISH_WORKFLOW,
            'maxEvidenceAgeHours': 48, 'maxDatabaseAgeHours': 48,
            'minimumQueueTimeoutMinutes': 300, 'releaseRequestPath': REQUEST_PATH, 'rulesetId': 21015412,
            'codeOwners': ['@closure-labs/maintainers', '@closure-labs/super-admins'],
            'repositorySecretPolicy': {'policyId': 'gitleaks-incoming-native-publication-v2',
                                       'policySha256': '4' * 64},
        }
        self.identity = {'storePath': STORE, 'narHash': NAR}
        self.product = {'schema': 1, 'repository': REPOSITORY, 'revision': REVISION,
                        'products': {name: dict(self.identity) for name in PROFILES},
                        'roots': {}, 'assets': {},
                        'repositorySecretPolicy': self.cfg['repositorySecretPolicy']}
        self.producer = {'repository': REPOSITORY, 'sourceRevision': REVISION, 'revision': REVISION,
                         'workflow': QUALIFY_WORKFLOW, **QUALIFICATION}
        now = datetime.now(timezone.utc)
        scanned = (now - timedelta(minutes=5)).isoformat()
        self.scans = {
            'schema': 1, 'repository': REPOSITORY, 'revision': REVISION,
            'repositorySecretPolicy': self.cfg['repositorySecretPolicy'],
            'scannedAt': scanned, 'expiresAt': (now + timedelta(hours=1)).isoformat(),
            'producer': self.producer, 'productProducer': self.producer,
            'profiles': {name: {'status': 'complete', 'scannerHealth': 'healthy',
                                'scannedAt': scanned, 'database': {'valid': True, 'built': scanned},
                                'subjects': [dict(self.identity)]} for name in PROFILES},
        }
        self.request = {
            'schema': 1, 'approvalMode': 'github-pr-v1', 'repository': REPOSITORY,
            'sourceRevision': REVISION, 'purpose': 'release', 'environment': 'publication',
            'qualificationRun': QUALIFICATION['runId'], 'qualificationAttempt': QUALIFICATION['runAttempt'],
            'policyHash': canonical_hash(self.cfg), 'productHash': canonical_hash(self.product),
            'scansHash': canonical_hash(self.scans), 'findingsHash': '5' * 64,
            'product': self.product, 'findingCounts': dict.fromkeys(PROFILES, 0), 'authorityClaim': False,
        }
        self.documents = {(POLICY_PATH, MAIN): deepcopy(self.cfg), (POLICY_PATH, PUBLISHER): self.cfg,
                          (REQUEST_PATH, PUBLISHER): self.request}
        self.api_calls = []
        self.published_run = self.run_fixture(PUBLICATION, PUBLISHER, PUBLISH_WORKFLOW)
        self.jobs = [{'id': index, 'name': name, 'head_sha': PUBLISHER,
                      'status': 'completed', 'conclusion': 'success'} for index, name in enumerate(
            ('Validate the native-reviewed product', 'Publish reviewed immutable product'), start=1)]
        self.comparisons = {}
        self.main = MAIN
        self.handoff_identity = {'reference': REFERENCE, 'sha256': PACKET_DIGEST, 'producer': self.producer}
        self.policy = {'schema': 1, 'mode': 'official', 'repository': REPOSITORY,
                       'revision': REVISION, 'channel': 'xo-latest', 'publication': PUBLICATION,
                       'packet': {'reference': REFERENCE, 'sha256': PACKET_DIGEST}, **self.identity}
        self.product_hash = self.request['productHash']
        self.branch = 'refs/heads/automation/publication-' + self.product_hash
        self.branch_route = f'{self.prefix}/git/ref/heads/automation/publication-{self.product_hash}'
        self.journal_entry = {'path': 'journal.json', 'type': 'blob', 'mode': '100644', 'sha': BLOB, 'size': 1}
        self.journal = {
            'schema': 2, 'productHash': self.product_hash,
            'steps': [
                {'name': 'cache', 'state': 'complete', 'identity': {'products': self.product['products'], 'roots': {}}},
                {'name': 'handoff', 'state': 'complete', 'identity': self.handoff_identity},
            ],
            'receipts': {
                'cache': self.receipt('cache', {STORE: NAR}, scanned),
                'handoff': self.receipt('handoff', self.handoff_identity, scanned),
            },
        }
        self.journal_reads = [JOURNAL, JOURNAL]

    def receipt(self, destination, expected, verified_at):
        return {'schema': 1, 'productHash': self.product_hash, 'destination': destination, 'status': 'verified',
                'expected': deepcopy(expected), 'observed': deepcopy(expected),
                'verifier': '7' * 64, 'verifiedAt': verified_at}

    @staticmethod
    def run_fixture(identity, revision, workflow):
        return {'id': identity['runId'], 'run_attempt': identity['runAttempt'], 'head_sha': revision,
                'status': 'completed', 'conclusion': 'success', 'path': workflow, 'head_branch': 'main',
                'event': 'push', 'repository': {'full_name': REPOSITORY},
                'head_repository': {'full_name': REPOSITORY}}

    def api(self, endpoint):
        self.api_calls.append(endpoint)
        if endpoint == self.publisher_route:
            return deepcopy(self.published_run)
        if endpoint == self.jobs_route:
            return {'total_count': len(self.jobs), 'jobs': deepcopy(self.jobs)}
        if endpoint == f'{self.prefix}/git/ref/heads/main':
            return {'ref': 'refs/heads/main', 'object': {'sha': self.main, 'type': 'commit'}}
        if endpoint.startswith(f'{self.prefix}/compare/'):
            base, head = endpoint.split('/')[-1].split('?')[0].split('...')
            self.assertIn((base, head), ((PUBLISHER, MAIN), (REVISION, MAIN), (REVISION, PUBLISHER)))
            return {'status': self.comparisons.get((base, head), 'ahead'), 'ahead_by': 1, 'behind_by': 0,
                    'base_commit': {'sha': base}, 'merge_base_commit': {'sha': base}}
        if endpoint == f'{self.prefix}/actions/runs/{QUALIFICATION["runId"]}/attempts/1':
            return self.run_fixture(QUALIFICATION, REVISION, QUALIFY_WORKFLOW)
        if endpoint == self.branch_route:
            return {'ref': self.branch, 'object': {'sha': self.journal_reads.pop(0), 'type': 'commit'}}
        if endpoint == f'{self.prefix}/git/trees/{JOURNAL}':
            return {'truncated': False, 'tree': [deepcopy(self.journal_entry)]}
        self.fail(f'Unexpected upstream API route {endpoint}')

    def document_at(self, api, repository, path, revision):
        self.assertEqual(repository, REPOSITORY)
        self.assertIn((path, revision), self.documents)
        return deepcopy(self.documents[path, revision])

    def published_request(self, publication=PUBLICATION):
        with patch.object(native, 'document_at', side_effect=self.document_at):
            return native.published_request(publication, self.api)

    def document_blob(self, api, repository, digest, size):
        self.assertEqual((repository, digest, size), (REPOSITORY, BLOB, 1))
        return deepcopy(self.journal)

    def verify(self, *, handoff_changes=None, release_tag=None):
        handoff = {'schema': 1, 'repository': REPOSITORY, 'revision': REVISION, 'channel': 'xo-latest',
                   'product': self.product, 'scans': self.scans, **(handoff_changes or {})}
        with tempfile.TemporaryDirectory() as path, patch.object(native, 'document_at', side_effect=self.document_at), \
                patch.object(native, 'document_blob', side_effect=self.document_blob), \
                patch.object(native.common, 'attest', return_value=[]) as attest:
            directory = Path(path)
            for filename, document in (('product.json', self.product), ('scans.json', self.scans),
                                       ('handoff-xo-latest.json', handoff)):
                (directory / filename).write_text(json.dumps(document), encoding='utf-8')
            return native.verify(directory, self.policy, self.api, release_tag=release_tag), attest.call_args_list

    def test_reads_immutable_request_from_the_successful_protected_publisher(self):
        request, policy, main = self.published_request()
        self.assertEqual(request, self.request)
        self.assertEqual(policy['repository'], REPOSITORY)
        self.assertEqual(policy['approvalMode'], self.cfg['approvalMode'])
        self.assertEqual(main, MAIN)
        self.assertIn(self.jobs_route, self.api_calls)

    def test_rejects_malformed_publisher_selectors_before_any_api_read(self):
        for bad in ({}, {'runId': 0, 'runAttempt': 1}, {'runId': '1', 'runAttempt': 1},
                    {'runId': 1, 'runAttempt': True}, {'runId': 1, 'runAttempt': -1},
                    {'runId': 1, 'runAttempt': 1, 'repo': 'other/xo'}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.published_request(bad)
        self.assertEqual(self.api_calls, [])

    def test_rejects_forked_or_mismatched_successful_run(self):
        for changes in ({'id': PUBLICATION['runId'] + 1}, {'run_attempt': 2},
                        {'head_repository': {'full_name': 'other/xo'}},
                        {'repository': {'full_name': 'other/xo'}}, {'head_branch': 'feature'},
                        {'event': 'pull_request'}, {'path': QUALIFY_WORKFLOW},
                        {'status': 'in_progress'}, {'conclusion': 'failure'}):
            with self.subTest(changes=changes), patch.dict(self.published_run, changes), self.assertRaises(ValueError):
                self.published_request()

    def test_requires_both_jobs_on_the_exact_publisher_revision(self):
        for changes in ({'conclusion': 'failure'}, {'status': 'in_progress'}, {'head_sha': REVISION},
                        {'name': self.jobs[0]['name']}):
            with self.subTest(changes=changes), patch.dict(self.jobs[1], changes), self.assertRaises(ValueError):
                self.published_request()

    def test_rejects_a_successful_publisher_outside_protected_main(self):
        self.comparisons[PUBLISHER, MAIN] = 'diverged'
        with self.assertRaises(ValueError):
            self.published_request()

    def test_requires_historical_and_current_native_admission_to_be_enabled(self):
        for revision in (MAIN, PUBLISHER):
            with self.subTest(revision=revision), patch.dict(self.documents[POLICY_PATH, revision], enabled=False), \
                    self.assertRaises(ValueError):
                self.published_request()

    def test_rejects_a_tampered_policy_or_product_even_when_the_publisher_is_green(self):
        for changes in ({'policyHash': '6' * 64}, {'productHash': '6' * 64},
                        {'sourceRevision': 'f' * 40}, {'approvalMode': 'legacy'},
                        {'environment': 'other'}, {'qualificationAttempt': False}):
            with self.subTest(changes=changes), patch.dict(self.request, changes), self.assertRaises(ValueError):
                self.published_request()
        with patch.dict(self.product['products']['xo-latest'], narHash='sha256-' + 'A' * 43 + '='), \
                self.assertRaises(ValueError):
            self.published_request()

    def test_verifies_all_three_attestations_and_exact_cache_and_handoff_receipts(self):
        result, attestations = self.verify()
        self.assertEqual(result['status'], 'verified')
        self.assertEqual(result['product'], self.identity)
        self.assertEqual([call.args[0].name for call in attestations],
                         ['scans.json', 'product.json', 'handoff-xo-latest.json'])
        self.assertTrue(all(call.args[2:] == (REVISION, QUALIFY_WORKFLOW) for call in attestations))
        self.assertEqual(self.api_calls.count(self.branch_route), 2)

    def test_new_project_intake_requires_exact_versioned_receipts(self):
        with self.assertRaisesRegex(ValueError, 'selected project tag'):
            self.verify(release_tag='v0.10.4')

        release = {'tag': 'v0.10.4', 'revision': REVISION}
        for name in ('project-tag', 'github-release'):
            self.journal['steps'].append({'name': name, 'state': 'complete', 'identity': release})
            self.journal['receipts'][name] = self.receipt(name, release, self.scans['scannedAt'])
        self.journal_reads = [JOURNAL, JOURNAL]
        with patch.dict(self.request, purpose='rolling'):
            result, _ = self.verify(release_tag='v0.10.4')
        self.assertEqual(result['product'], self.identity)

    def test_rejects_tampered_scan_even_with_matching_embedded_handoff(self):
        self.scans['unreviewed'] = True
        with self.assertRaisesRegex(ValueError, 'reviewed qualification'):
            self.verify()

    def test_rejects_expired_health_even_when_reviewed_bytes_match(self):
        now = datetime.now(timezone.utc)
        started = (now - timedelta(hours=2)).isoformat()
        self.scans.update(scannedAt=started, expiresAt=(now - timedelta(hours=1)).isoformat())
        for profile in self.scans['profiles'].values():
            profile['scannedAt'] = profile['database']['built'] = started
        self.request['scansHash'] = canonical_hash(self.scans)
        with self.assertRaisesRegex(ValueError, 'Expired or future native health'):
            self.verify()

    def test_rejects_different_handoff_channel_and_appliance_store_path(self):
        with self.assertRaisesRegex(ValueError, 'authenticated qualification documents'):
            self.verify(handoff_changes={'channel': 'xo-stable'})
        with patch.dict(self.policy, storePath=STORE + '-other'), \
                self.assertRaisesRegex(ValueError, 'independently resolved appliance output'):
            self.verify()

    def test_rejects_receipt_even_if_expected_and_observed_agree_on_the_wrong_packet(self):
        receipt = self.journal['receipts']['handoff']
        receipt['expected']['sha256'] = receipt['observed']['sha256'] = 'f' * 64
        with self.assertRaisesRegex(ValueError, 'receipt differs'):
            self.verify()

    def test_rejects_journal_branch_movement_during_verification(self):
        self.journal_reads[-1] = '0' * 40
        with self.assertRaisesRegex(ValueError, 'changed during verification'):
            self.verify()


if __name__ == '__main__':
    unittest.main()
