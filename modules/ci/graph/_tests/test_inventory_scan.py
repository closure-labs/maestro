#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Consolidated phases retain real evidence checks without intermediate NAR I/O."""
from contextlib import redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / '_source'))
import transfer

WORKFLOW = Path(os.environ.get('MAESTRO_CI_WORKFLOW', ROOT / '.github/workflows/ci.yml'))
CACHE_SOURCE = Path(os.environ.get('MAESTRO_DISTRIBUTION_CACHE_SOURCE', ROOT / 'modules/ci/graph/_source/distribution-cache.py'))
CORE = Path(os.environ.get('MAESTRO_DECISION_CORE', ROOT / 'modules/ci/authority/_source/decisions'))
MEASUREMENT = Path(os.environ.get('MAESTRO_TEST_MEASUREMENT_SOURCE', ROOT / 'modules/ci/checks/_source/measure-phase.sh'))
SCANNER = Path(os.environ.get('MAESTRO_TEST_SCANNER_SOURCE', ROOT / 'modules/ci/security/_source/security-scan.sh'))
PRODUCER = dict(GITHUB_REPOSITORY='closure-labs/maestro', GITHUB_SHA='a' * 40,
                GITHUB_RUN_ID='7', GITHUB_RUN_ATTEMPT='2')
STORE = '/nix/store/' + 'a' * 32 + '-fixture'
NAR = 'sha256-' + 'A' * 43 + '='


class LocalInventory(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.bin = self.root / 'bin'; self.bin.mkdir()
        self.evidence = self.root / 'evidence'; self.evidence.mkdir()
        for name in transfer.EVIDENCE_FILES:
            (self.evidence / name).write_text('original native evidence: ' + name)
        self.target = {'attribute': 'packages.x86_64-linux.fixture', 'derivation': 'fixture.drv', 'outputs': {'out': STORE}}
        self.graph = {'transport': {'inventory': [self.target]}}
        (self.root / 'graph.json').write_text(json.dumps(self.graph))
        (self.root / 'plan.json').write_text(json.dumps({'candidateRevision': PRODUCER['GITHUB_SHA'],
            'candidateGraphSha256': transfer.digest(self.graph)}))
        self.records = self.root / 'records.json'; self.records.write_text(json.dumps({STORE: {'narHash': NAR}}))
        self.calls = self.root / 'calls.jsonl'
        fake = self.bin / 'nix'
        fake.write_text('#!' + sys.executable + '\n' + '''
import json, os, sys
assert sys.argv[1:3] == ['path-info', '--json'], 'Unexpected build/export/restore command'
with open(os.environ['FIXTURE_NIX_CALLS'], 'a') as out: out.write(json.dumps(sys.argv[1:]) + '\\n')
print(open(os.environ['FIXTURE_NIX_RECORDS']).read())
''')
        fake.chmod(0o700)
        self.env = dict(PRODUCER, PATH=str(self.bin) + os.pathsep + os.environ['PATH'],
            SECURITY_INVENTORY=str(self.evidence), MAESTRO_DISTRIBUTION_CACHE_SOURCE=str(CACHE_SOURCE),
            MAESTRO_DECISION_CORE=str(CORE), FIXTURE_NIX_RECORDS=str(self.records), FIXTURE_NIX_CALLS=str(self.calls),
            GRAPH_PLAN_SHA256=hashlib.sha256((self.root / 'plan.json').read_bytes()).hexdigest())
        self.directory = self.root / 'inventory-binding'

    def invoke(self, action, phase='inventory', **changes):
        args = ['transfer.py', action, phase, str(self.directory), '--graph', str(self.root / 'graph.json'),
                '--plan', str(self.root / 'plan.json')]
        previous = Path.cwd()
        try:
            os.chdir(self.root)
            with patch.dict(os.environ, dict(self.env, **changes)), patch.object(sys, 'argv', args), redirect_stdout(io.StringIO()):
                transfer.main()
        finally:
            os.chdir(previous)

    def bind(self):
        self.invoke('bind')
        self.env['TRANSFER_MANIFEST_SHA256'] = transfer.file_digest(self.directory / 'manifest.json')
        return json.loads((self.directory / 'manifest.json').read_text())

    def test_real_metadata_binding_and_verification_issue_no_copy_or_build(self):
        manifest = self.bind()
        self.assertIsNone(manifest['transport'])
        self.assertEqual(manifest['producer'], PRODUCER)
        self.assertEqual(manifest['roots'], [{'storePath': STORE, 'narHash': NAR}])
        self.assertEqual(manifest['targets'], [self.target])
        self.assertEqual(set(manifest['evidenceFiles']), set(transfer.EVIDENCE_FILES))
        self.invoke('verify')
        self.assertEqual(len(list(self.directory.iterdir())), 1)
        calls = [json.loads(x) for x in self.calls.read_text().splitlines()]
        self.assertEqual(len(calls), 3)
        self.assertTrue(all(x == ['path-info', '--json', STORE] for x in calls))
        with self.assertRaisesRegex(ValueError, 'cannot restore'):
            self.invoke('restore')

    def test_downloaded_chunks_are_released_only_after_root_verification(self):
        incoming = self.root / 'appliance-transfer'; incoming.mkdir()
        chunk = incoming / 'distribution-cache.tar.part-000'; chunk.write_bytes(b'imported fixture')
        index = incoming / 'manifest.json'; index.write_text('retained index')
        retained = self.root / 'security-report'; retained.mkdir()
        final = retained / chunk.name; final.write_bytes(b'final retained fixture')
        self.records.write_text('{}')
        with self.assertRaises(ValueError): self.invoke('bind')
        self.assertTrue(chunk.exists())
        self.records.write_text(json.dumps({STORE: {'narHash': NAR}}))
        self.bind()
        self.assertFalse(chunk.exists())
        self.assertTrue(index.exists())
        self.assertTrue(final.exists())

    def test_staging_symlinks_cannot_delete_outside_chunks(self):
        outside = self.root / 'outside'; outside.mkdir()
        chunk = outside / 'distribution-cache.tar.part-000'; chunk.write_bytes(b'leave intact')
        (self.root / 'appliance-transfer').symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'Unsafe imported transport directory'): self.invoke('bind')
        self.assertTrue(chunk.exists())

    def test_each_native_document_swap_is_rejected(self):
        self.bind()
        for name in transfer.EVIDENCE_FILES:
            path = self.evidence / name; original = path.read_bytes(); path.write_bytes(b'forged')
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'corrupt bound metadata'):
                self.invoke('verify')
            path.write_bytes(original)

    def test_manifest_attempt_graph_digest_and_nar_substitution_fail(self):
        self.bind()
        for change in ({'GITHUB_RUN_ATTEMPT': '3'}, {'TRANSFER_MANIFEST_SHA256': 'b' * 64},
                       {'GRAPH_PLAN_SHA256': 'b' * 64}):
            with self.subTest(change=change), self.assertRaises(ValueError): self.invoke('verify', **change)
        for bad in ({}, {STORE: {'narHash': 'sha256-' + 'B' * 43 + '='}},
                    {STORE: {'narHash': NAR}, STORE + '-extra': {'narHash': NAR}}):
            self.records.write_text(json.dumps(bad))
            with self.subTest(records=bad), self.assertRaises(ValueError): self.invoke('verify')

    def test_appliance_and_installer_bind_local_roots_and_reject_changed_metadata(self):
        for phase in ('appliance', 'installer'):
            with self.subTest(phase=phase):
                graph = {'transport': {phase: [self.target]}}
                (self.root / 'graph.json').write_text(json.dumps(graph))
                (self.root / 'plan.json').write_text(json.dumps({'candidateRevision': PRODUCER['GITHUB_SHA'],
                    'candidateGraphSha256': transfer.digest(graph)}))
                self.env['GRAPH_PLAN_SHA256'] = transfer.file_digest(self.root / 'plan.json')
                self.directory.mkdir(exist_ok=True)
                for name in transfer.INDEX_FILES[phase]:
                    (self.directory / name).write_text('realized output metadata')
                self.invoke('bind', phase)
                self.env['TRANSFER_MANIFEST_SHA256'] = transfer.file_digest(self.directory / 'manifest.json')
                self.invoke('verify', phase)
                with self.assertRaisesRegex(ValueError, 'cannot restore'):
                    self.invoke('restore', phase)
                index = self.directory / transfer.INDEX_FILES[phase][0]
                index.write_text('substituted metadata')
                with self.assertRaisesRegex(ValueError, 'corrupt bound metadata'):
                    self.invoke('verify', phase)
                for change in ({'GITHUB_RUN_ATTEMPT': '3'}, {'TRANSFER_MANIFEST_SHA256': 'b'*64}):
                    with self.assertRaises(ValueError):
                        self.invoke('verify', phase, **change)



class Assembly(unittest.TestCase):
    def test_assembly_reuses_only_the_exact_existing_installer_link(self):
        source = Path(os.environ.get('MAESTRO_ASSEMBLY_SOURCE', ROOT / 'modules/ci/inventory/_source/assets.sh'))
        for existing in ('absent', 'matching', 'conflicting', 'directory'):
            with self.subTest(existing=existing), tempfile.TemporaryDirectory() as directory:
                root = Path(directory); bin = root / 'bin'; bin.mkdir()
                iso = root / 'planned-iso'; iso.mkdir()
                destination = root / 'result-installer'
                if existing == 'matching': destination.symlink_to(iso, target_is_directory=True)
                if existing == 'conflicting': destination.symlink_to(root / 'other-iso', target_is_directory=True)
                if existing == 'directory': destination.mkdir()
                for phase, targets in (
                    ('appliance', [{'attribute': 'packages.x86_64-linux.' + name,
                                    'outputs': {'out': str(root / name)}}
                                   for name in ('sbomnix', 'xen-orchestra-ce', 'xen-orchestra-supply-protector')]),
                    ('installer', [{'attribute': 'packages.x86_64-linux.installer-iso', 'outputs': {'out': str(iso)}}])):
                    target = root / (phase + '-transfer'); target.mkdir()
                    (target / 'manifest.json').write_text(json.dumps({'targets': targets}))
                supply = root / 'xen-orchestra-supply-protector'
                supply.mkdir()
                for document in ('assertion.json', 'xen-orchestra.spdx.json', 'xen-orchestra.cdx.json'):
                    (supply / document).write_text('{}')
                (supply / 'SHA256SUMS').write_text(transfer.file_digest(supply / 'assertion.json') + '  assertion.json\n')
                for name, body in {
                    'git': 'printf "%s\\n" "$GITHUB_SHA"',
                    'nix': 'case "$1" in eval) printf "%s\\n" "$MAESTRO_SYSTEM_ROOT/xen-orchestra-ce";; path-info) :;; *) exit 99;; esac',
                    'maestro-ci-verify-state': 'touch "$MAESTRO_SYSTEM_ROOT/reached-inventory"; exit 73',
                }.items():
                    path = bin / name; path.write_text('#!' + shutil.which('bash') + '\n' + body + '\n'); path.chmod(0o700)
                env = dict(os.environ, MAESTRO_SYSTEM_ROOT=str(root), RUNNER_TEMP=str(root / 'tmp'),
                           PATH=str(bin) + os.pathsep + os.environ['PATH'], GITHUB_SHA='a'*40,
                           MAESTRO_SPDX_SCHEMA='unused', QUALIFICATION_MODE='qualify-media-reuse-evidence',
                           APPLIANCE_MANIFEST_SHA256=transfer.file_digest(root / 'appliance-transfer/manifest.json'),
                           INSTALLER_MANIFEST_SHA256=transfer.file_digest(root / 'installer-transfer/manifest.json'),
                           EXPECTED_EVIDENCE_INPUT='b'*64, EXPECTED_EVIDENCE_RUN_ID='7')
                result = subprocess.run(['bash', str(source)], env=env, capture_output=True, text=True, timeout=10)
                accepted = existing in ('absent', 'matching')
                self.assertEqual((root / 'reached-inventory').exists(), accepted, result.stderr)
                if accepted:
                    self.assertEqual(result.returncode, 73, result.stderr)
                    self.assertEqual(destination.readlink(), iso)
                else:
                    self.assertNotEqual(result.returncode, 0)
                self.assertEqual(list(iso.iterdir()), [])  # no accidental write through the output link
                diagnostics = root / 'tmp' / 'maestro-qualification-diagnostics'
                self.assertFalse((diagnostics / 'generation.jsonl').exists())
                if existing == 'matching':
                    self.check_fresh_generation(root, source, env, diagnostics)
                    (supply / 'assertion.json').write_text('corrupt')
                    (root / 'reached-inventory').unlink()
                    for mode in ('qualify-media', 'qualify-media-reuse-evidence'):
                        rejected = subprocess.run(['bash', str(source)], env=dict(env, QUALIFICATION_MODE=mode),
                                                  capture_output=True, text=True, timeout=10)
                        self.assertNotEqual(rejected.returncode, 0)
                        self.assertIn('assertion.json: FAILED', rejected.stdout)
                        self.assertFalse((root / 'reached-inventory').exists())
                    (supply / 'assertion.json').write_text('{}')
                    self.check_refresh_generation(root, source, env)

    def check_refresh_generation(self, root, source, env):
        # Each worker waits for the other to start. Sequential execution
        # cannot satisfy this handshake, even on a very fast runner.
        destination = root / 'result-installer'
        destination.unlink()
        media = root / 'reused-media'
        iso = media / 'result-installer/iso/maestro-installer.iso'
        iso.parent.mkdir(parents=True)
        iso.write_bytes(b'qualified ISO')
        state = media / 'maestro-qualification-state.json'
        for path, body in {
            root / 'bin/maestro-ci-verify-inventory': '''
[[ $1 == reused-media && $2 == "$GITHUB_SHA" && $GH_TOKEN == fixture ]]
touch verify-start
for i in {1..200}; do [[ -f generation-start ]] && break; sleep 0.01; done
[[ -f generation-start ]]
[[ ! -e result-installer ]]
if [[ $CASE == changed ]]; then echo ' ' >> reused-media/maestro-qualification-state.json; fi
touch verify-done
if [[ $CASE == rejected ]]; then exit 74; fi
''',
            root / 'sbomnix/bin/sbomnix': '''
[[ ! -v GH_TOKEN && ! -v GITHUB_TOKEN && $PWD != "$MAESTRO_SYSTEM_ROOT" ]]
touch "$MAESTRO_SYSTEM_ROOT/generation-start"
for i in {1..200}; do [[ -f $MAESTRO_SYSTEM_ROOT/verify-start ]] && break; sleep 0.01; done
[[ -f $MAESTRO_SYSTEM_ROOT/verify-start ]]
[[ ! -e $MAESTRO_SYSTEM_ROOT/result-installer ]]
if [[ $CASE == failed ]]; then exit 71; fi
touch sbom.spdx.json sbom.cdx.json
''',
        }.items():
            path.write_text('#!' + shutil.which('bash') + '\nset -eu\n' + body)
            path.chmod(0o700)
        for case, status in (('rejected', 74), ('failed', 71), ('changed', 1), ('wrong-input', 1), ('valid', 72)):
            with self.subTest(refresh=case):
                for file in ('verify-start', 'generation-start', 'verify-done', 'maestro-system.spdx.json'):
                    (root / file).unlink(missing_ok=True)
                state.write_text(json.dumps(dict(artifact_source_commit=env['GITHUB_SHA'], media_input='d'*64)))
                context = dict(env, QUALIFICATION_MODE='refresh-evidence', CASE=case, GITHUB_EVENT_NAME='pull_request',
                               EXPECTED_MEDIA_INPUT=('e' if case == 'wrong-input' else 'd')*64,
                               GH_TOKEN='fixture', GITHUB_TOKEN='fixture')
                result = subprocess.run(['bash', str(source)], env=context, capture_output=True, text=True, timeout=10)
                # 72 is the downstream enrichment sentinel in check_fresh_generation.
                self.assertEqual(result.returncode, status, result.stderr)
                self.assertTrue((root / 'verify-done').exists())
                self.assertEqual((root / 'maestro-system.spdx.json').exists(), case == 'valid')
                self.assertEqual(destination.exists(), case == 'valid')
                if case == 'valid':
                    self.assertTrue((destination / 'iso/maestro-installer.iso').samefile(iso))
                    self.assertIn('verification wait after sbomnix', result.stderr)
                self.assertNotIn('fixture', result.stderr)

    def check_fresh_generation(self, root, source, env, diagnostics):
        tool = root / 'sbomnix/bin/sbomnix'
        tool.parent.mkdir(parents=True)
        for path, body in {
            tool: 'touch sbom.spdx.json sbom.cdx.json; exit "$SBOM_EXIT"',
            root / 'bin/maestro-ci-security-inventory': 'exit 72',
        }.items():
            path.write_text('#!' + shutil.which('bash') + '\n' + body + '\n')
            path.chmod(0o700)
        for status in (71, 0):
            with self.subTest(sbomnix=status):
                context = dict(env, SBOM_EXIT=str(status), QUALIFICATION_MODE='qualify-media',
                               GITHUB_EVENT_NAME='workflow_dispatch', GITHUB_REF='refs/heads/main')
                result = subprocess.run(['bash', str(source)], env=context, capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, status or 72, result.stderr)
                self.assertFalse((diagnostics / 'nix-client.json').exists())
        rows = [json.loads(line) for line in (diagnostics / 'generation.jsonl').read_text().splitlines()]
        self.assertEqual([(row['phase'], row['exitCode']) for row in rows],
                         [('sbomnix', 71), ('sbomnix', 0), ('enrichment', 72)])
        for row in rows:
            self.assertGreaterEqual(row['elapsedMilliseconds'], 0)
            self.assertEqual(set(row), {'phase', 'elapsedMilliseconds', 'exitCode'})


class ConsolidatedWorkflow(unittest.TestCase):
    def test_repository_only_verdict_downloads_the_same_run_graph_before_enforcement(self):
        steps = json.loads(subprocess.check_output(['yq', '-o=json', '.jobs.verdict.steps', str(WORKFLOW)], text=True))
        checkout = next(step for step in steps if step['name'] == 'Checkout')
        download = next(step for step in steps if step.get('id') == 'repository_only_graph')
        verdict = next(step for step in steps if step['name'] == 'Enforce the conditional CI graph')
        self.assertLess(steps.index(download), steps.index(verdict))
        self.assertEqual(download['with'], {'name': 'maestro-ci-graph', 'path': 'ci-graph'})
        for expression in (download['if'], checkout['with']['fetch-depth']):
            self.assertIn('pull_request', expression)
            self.assertIn('merge_group', expression)
            self.assertIn(".qualification.mode == 'skip'", expression)
        self.assertIn("&& '0' || '1'", checkout['with']['fetch-depth'])
        self.assertEqual(verdict['env']['CI_GRAPH_PLAN_SHA256'], '${{ needs.route.outputs.graph_sha256 }}')
        self.assertEqual(verdict['env']['CI_PLAN'], '${{ needs.route.outputs.plan }}')

    def test_one_inventory_scan_and_final_export_with_real_scan_outcome(self):
        jobs = json.loads(subprocess.check_output(['yq', '-o=json', '.jobs', str(WORKFLOW)], text=True))
        self.assertNotIn('scan', jobs)
        job = jobs['qualification']; steps = job['steps']
        commands = [x['run'].split()[-1] for x in steps if 'run' in x]
        for task in ('ci:inventory:assets', 'ci:inventory:bind', 'ci:inventory:verify', 'ci:security:scan', 'ci:decision:candidate'):
            self.assertEqual(commands.count(task), 1)
        self.assertLess(commands.index('ci:inventory:assets'), commands.index('ci:inventory:bind'))
        self.assertLess(commands.index('ci:inventory:verify'), commands.index('ci:security:scan'))
        self.assertLess(commands.index('ci:security:scan'), commands.index('ci:decision:candidate'))
        self.assertNotIn('maestro-inventory-transfer', WORKFLOW.read_text())
        self.assertEqual(job['permissions'], {'actions': 'read', 'attestations': 'read', 'contents': 'read'})
        scan = next(s for s in steps if s.get('id') == 'native_scan')
        self.assertNotIn('if', scan)
        self.assertNotIn('continue-on-error', scan)
        self.assertTrue(all(not s.get('continue-on-error', False) for s in steps))
        self.assertEqual(job['outputs']['scan_result'], '${{ steps.native_scan.conclusion }}')
        for name in ('security', 'signing', 'verdict'):
            self.assertNotIn('scan', jobs[name]['needs'])
        for name in ('security', 'signing'):
            self.assertIn("needs.security.result == 'success'" if name == 'signing' else "needs.qualification.outputs.scan_result == 'success'", jobs[name]['if'])
        for name in ('security','verdict'):
            self.assertIn('audit',jobs[name]['needs'])
            self.assertNotIn('comparison',jobs[name]['needs'])
        binding=next(s for s in jobs['security']['steps'] if s.get('id')=='bound_result')
        self.assertEqual(binding['env']['AUDIT_REFERENCE_SHA256'],'${{ needs.audit.outputs.reference_sha256 }}')
        self.assertNotIn('COMPARISON_RESULT',binding['env'])
        diagnostic = next(s for s in steps if s.get('with', {}).get('name') == 'maestro-qualification-diagnostics')
        self.assertEqual(diagnostic['if'], 'always()')
        self.assertGreater(steps.index(diagnostic), steps.index(scan))

    def test_scanner_still_requires_independently_fresh_database_and_health(self):
        source = SCANNER.read_text()
        for setting in ('GRYPE_DB_AUTO_UPDATE=true', 'GRYPE_DB_REQUIRE_UPDATE_CHECK=true',
                        'GRYPE_DB_VALIDATE_AGE=true', 'GRYPE_DB_MAX_ALLOWED_BUILT_AGE=48h'):
            self.assertIn(setting, source)
        self.assertIn('GRYPE_DB_CACHE_DIR="$work/grype-db"', source)
        self.assertIn('scanner-check.cdx.json', source)
        self.assertIn('cargo-audit audit --file', source)

    def test_real_resource_prefix_records_failure_without_turning_it_into_success(self):
        self.resource_failure('exit 17', 17)

    def test_signal_termination_is_not_recorded_as_success_by_gnu_time(self):
        self.resource_failure('kill -KILL $$', 137)

    def resource_failure(self, command, expected):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); script = root / 'phase.sh'
            # GNU time re-executes this file; the Nix sandbox has no /usr/bin/env.
            bash = shutil.which('bash')
            self.assertIsNotNone(bash)
            script.write_text('#!' + bash + '\nset -euo pipefail\n' + MEASUREMENT.read_text() + '\n' + command + '\n')
            script.chmod(0o700)
            env = dict(os.environ, RUNNER_TEMP=directory, MAESTRO_CI_TIME=shutil.which('time'),
                       MAESTRO_CI_MEASURE_PHASE='scan')
            env.pop('MAESTRO_CI_MEASURED', None)
            result = subprocess.run([bash, str(script)], env=env, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, expected, result.stderr)
            report = root / 'maestro-qualification-diagnostics'
            value = json.loads((report / 'scan.resources.json').read_text())
            self.assertEqual(value['exitCode'], expected)
            self.assertGreater(value['maxChildRssKiB'], 0)
            self.assertTrue((report / 'scan.disk-before.txt').is_file())
            self.assertTrue((report / 'scan.disk-after.txt').is_file())


if __name__ == '__main__':
    unittest.main()
