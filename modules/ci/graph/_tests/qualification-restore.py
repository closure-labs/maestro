#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Only authenticated exact native bytes may restore a qualification store."""
from copy import deepcopy
import datetime as dt
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import threading
import unittest
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest.mock import Mock, patch


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), Path(__file__).parents[4] / ('modules/features/installer/_source' if name == 'qualification-restore' else 'modules/ci/security/_source') / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sys.path.insert(0, str(Path(__file__).parents[4] / 'modules/ci/authority/_source/distribution'))
restore = load('qualification-restore')
health = load('security-native-check')


class DistributionDependency(unittest.TestCase):
    def test_selector_is_separate_from_the_inventory_decision_core(self):
        source = Path(__file__).parents[4] / 'modules/ci/authority/_source'
        self.assertEqual(Path(restore.distribution_paths.__file__).resolve(),
                         (source / 'distribution/distribution_paths.py').resolve())
        self.assertFalse((source / 'decisions/distribution_paths.py').exists())


ROOT = '/nix/store/' + 'a' * 32 + '-fixture'
REVISION = 'b' * 40
NAR = 'sha256-' + 'A' * 43 + '='
roots = [{'storePath': ROOT, 'narHash': NAR}]


def reject(call, message=None):
    try:
        call()
    except ValueError as error:
        if message:
            assert message in str(error), str(error)
        return
    raise AssertionError('unsafe qualification restore accepted')


with tempfile.TemporaryDirectory() as temporary:
    directory = Path(temporary)
    sbom = {'properties': [{'name': 'maestro:inventoryRoots', 'value': json.dumps(roots)}]}
    path = directory / 'maestro-system.cdx.json'
    path.write_text(json.dumps(sbom))
    native = {'evidence': {'inventory': {'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}}}
    scans = {'profiles': {'maestro': native}, 'transport': {'authenticated': 'manifest'}}
    product = {'revision': REVISION, 'products': {'maestro': roots[0]}, 'roots': {'same': {**roots[0], 'profile': 'maestro'}}}
    events = []
    transfer = SimpleNamespace(restore=Mock(side_effect=lambda *args: events.append('import')), verify_roots=Mock())
    with patch.object(restore.common, 'scans', side_effect=lambda *args, **kwargs: (events.append(('authenticated-scan', kwargs)) or scans)), \
            patch.object(restore.common, 'product', side_effect=lambda *args: (events.append('authenticated-product') or product)):
        # Policy disabled is deliberate: candidate preparation must precede risk
        # acceptance. Publication uses another leaf with the human gate intact.
        result = restore.restore({'enabled': False}, directory, directory, {ROOT}, transfer, REVISION)
        assert result['status'] == 'restored-for-native-qualification'
        assert events == [('authenticated-scan', {'allow_expired': True}), 'authenticated-product', 'import']
        transfer.restore.assert_called_once_with(directory, scans['transport'], roots)
        transfer.restore.reset_mock()
        # Old seven-root products retain their original authenticated bytes for
        # historical audit. Import never upgrades them to installer coverage.
        historical = restore.restore({}, directory, directory, {ROOT, ROOT + '-installer'}, transfer,
                                     legacy_paths={ROOT})
        assert historical['coverage'] == 'historical-only'
        assert 'coverage' not in scans['profiles']['maestro']
        transfer.restore.reset_mock()
        reject(lambda: restore.restore({}, directory, directory, {ROOT + '-other'}, transfer), 'current evaluated')
        reject(lambda: restore.restore({}, directory, directory, {ROOT}, transfer, 'c' * 40), 'exact candidate')
        path.write_text(json.dumps({'properties': []}))
        reject(lambda: restore.restore({}, directory, directory, {ROOT}, transfer), 'authenticated native producer')
        transfer.restore.assert_not_called()
    with patch.object(restore.common, 'scans', side_effect=ValueError('bad attestation')):
        reject(lambda: restore.restore({}, directory, directory, {ROOT}, transfer), 'bad attestation')
        transfer.restore.assert_not_called()

now = dt.datetime.now(dt.timezone.utc)
context = {'schema': 1, 'tcpPorts': [], 'udpPorts': [], 'managementCIDRs': ['0.0.0.0/0'],
           'ssh': {}, 'execution': {'xoUser': 'xo', 'User': 'xo', 'Group': 'xo'},
           'capabilities': [], 'ambientCapabilities': [],
           'helpers': {'enableNFS': False, 'enableCIFS': False, 'enableVHD': False, 'fileRestore': False},
           'sudo': [], 'mountsDir': '/run/xo'}
native = {'status': 'complete', 'scannerHealth': 'healthy', 'observations': [], 'securityContext': context,
          'scannedAt': (now - dt.timedelta(minutes=1)).isoformat(),
          'database': {'valid': True, 'built': (now - dt.timedelta(hours=1)).isoformat()}}
assert health.check(native, {})['status'] == 'healthy-native-qualification'
stale = deepcopy(native)
stale['scannedAt'] = (now - dt.timedelta(days=2)).isoformat()
reject(lambda: health.check(stale, {}), 'Stale native qualification')
missing = deepcopy(native)
del missing['securityContext']
reject(lambda: health.check(missing, {}), 'runtime policy coverage')
print('Identity-only candidate restore, authentication order and fresh native health fixtures passed.')


class EvaluationBudget(unittest.TestCase):
    def test_cold_nix_evaluation_has_bounded_budget_not_generic_timeout(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / '.git').mkdir()
            calls = []
            primary = 'nixosConfigurations.maestro.config.system.build.toplevel'
            package = 'packages.x86_64-linux.fixture'
            helper = 'packages.x86_64-linux.helper'
            plan = [{'attribute': name} for name in (primary, package, helper)]
            def command(args, **kwargs):
                calls.append((args, kwargs))
                if args[0] == 'git':
                    return REVISION
                if args[-1].endswith('#packages.x86_64-linux'):
                    self.assertIn('x.fixture.outPath', args[-2])
                    self.assertIn('x.helper.outPath', args[-2])
                    return json.dumps({package: ROOT + '-fixture', helper: ROOT + '-helper'})
                if args[-1].endswith('#nixosConfigurations.maestro.config'):
                    self.assertEqual(args[-2].count('x.system.build.toplevel.outPath'), 1)
                    return json.dumps({primary: ROOT})
                self.assertTrue(args[-1].endswith('#lib.ciInstallerQualification.x86_64-linux'))
                return json.dumps({'roots': {'installer': ROOT + '-installer'}})
            with patch.dict(os.environ, {'GITHUB_ACTIONS': 'true', 'GITHUB_SHA': REVISION}), \
                    patch.object(restore.common, 'command', side_effect=command), \
                    patch.object(restore.common, 'load_json', return_value={'publish': {'targets': plan}}):
                current, historical = restore.expected_paths(root)
                self.assertEqual(historical, {ROOT, ROOT + '-fixture', ROOT + '-helper'})
                self.assertEqual(current, historical | {ROOT + '-installer'})
            self.assertEqual(calls[0][0], ['git', '-C', str(root), 'rev-parse', 'HEAD'])
            self.assertEqual(calls[0][1], {})
            self.assertEqual(len(calls), 4)
            for args, kwargs in calls[1:]:
                self.assertEqual(args[:2], ['nix', 'eval'])
                self.assertIn('--no-write-lock-file', args)
                self.assertEqual(kwargs, {'timeout': 900})
                self.assertIn('shallow=1&rev=' + REVISION, args[-1])

    def test_wrong_checkout_stops_before_evaluation(self):
        with tempfile.TemporaryDirectory() as temporary, \
                patch.dict(os.environ, {'GITHUB_ACTIONS': 'true', 'GITHUB_SHA': REVISION}), \
                patch.object(restore.common, 'command', return_value='c' * 40) as command:
            root = Path(temporary)
            (root / '.git').mkdir()
            with self.assertRaisesRegex(ValueError, 'checkout differs'):
                restore.expected_paths(root)
            command.assert_called_once_with(['git', '-C', str(root), 'rev-parse', 'HEAD'])

    def test_invalid_projection_fails_before_installation(self):
        key = restore.distribution_paths.PRIMARY
        for result in ({}, {key: ROOT, 'extra': ROOT}, {key: None}, {key: ROOT + '/extra'}):
            with self.subTest(result=result), self.assertRaisesRegex(ValueError, 'distribution outputs'):
                restore.distribution_paths.evaluate('path:/fixture', [], lambda args: json.dumps(result))

    def test_invalid_attributes_never_enter_nix_expression(self):
        for attr in ('unrecognized.root', 'packages.x86_64-linux.x; abort "bad"',
                     'packages.x86_64-linux.${abort "bad"}', 'nixosConfigurations.maestro.config.'):
            command = Mock()
            with self.subTest(attr=attr), self.assertRaisesRegex(ValueError, 'target attribute'):
                restore.distribution_paths.evaluate('path:/fixture', [{'attribute': attr}], command)
            command.assert_not_called()

    def test_evaluation_timeout_remains_fatal(self):
        with tempfile.TemporaryDirectory() as temporary, \
                patch.dict(os.environ, {'GITHUB_ACTIONS': 'false'}), \
                patch.object(restore.common, 'load_json', return_value={'publish': {'targets': []}}), \
                patch.object(restore.common, 'command', side_effect=subprocess.TimeoutExpired('nix eval', 900)):
            with self.assertRaises(subprocess.TimeoutExpired):
                restore.expected_paths(Path(temporary))


class CacheFirst(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        sbom = self.directory / 'maestro-system.cdx.json'
        sbom.write_text(json.dumps({'properties': [{'name': 'maestro:inventoryRoots', 'value': json.dumps(roots)}]}))
        self.scans = {'profiles': {'maestro': {'evidence': {'inventory': {
            'sha256': hashlib.sha256(sbom.read_bytes()).hexdigest()}}}}, 'transport': {'authenticated': 'manifest'}}
        self.product = {'revision': REVISION, 'products': {'maestro': roots[0]}}
        self.transfer = SimpleNamespace(restore=Mock(), verify_roots=Mock())
        self.fetch = Mock()
        self.substitute = Mock(return_value=True)
        self.patches = [patch.object(restore.common, 'scans', return_value=self.scans),
                        patch.object(restore.common, 'product', return_value=self.product)]
        for p in self.patches:
            p.start(); self.addCleanup(p.stop)

    def invoke(self):
        return restore.restore({}, self.directory, self.directory, {ROOT}, self.transfer,
                               REVISION, substitute=self.substitute, ensure_transport=self.fetch)

    def test_cache_hit_verifies_nars_and_avoids_bulk_transfer(self):
        self.assertEqual(self.invoke()['transportSource'], 'configured-substituters')
        self.transfer.verify_roots.assert_called_once_with(roots)
        self.transfer.restore.assert_not_called(); self.fetch.assert_not_called()

    def test_miss_fetches_and_restores_exactly_once(self):
        self.substitute.return_value = False
        self.assertEqual(self.invoke()['transportSource'], 'producer-artifact')
        self.fetch.assert_called_once_with(self.directory, self.scans)
        self.transfer.restore.assert_called_once_with(self.directory, self.scans['transport'], roots)

    def test_bad_nar_identity_is_failure_without_fallback(self):
        self.transfer.verify_roots.side_effect = ValueError('wrong NAR')
        with self.assertRaisesRegex(ValueError, 'wrong NAR'): self.invoke()
        self.fetch.assert_not_called(); self.transfer.restore.assert_not_called()

    def test_authentication_failure_never_queries_cache(self):
        with patch.object(restore.common, 'scans', side_effect=ValueError('bad signature')):
            with self.assertRaises(ValueError): self.invoke()
        self.substitute.assert_not_called(); self.fetch.assert_not_called()

    def test_changed_roots_reject_before_cache(self):
        self.product['products']['maestro'] = dict(roots[0], storePath=ROOT+'-other')
        with self.assertRaises(ValueError): self.invoke()
        self.substitute.assert_not_called(); self.fetch.assert_not_called()

    def test_substitution_cannot_grant_human_risk_acceptance(self):
        result = self.invoke()
        self.assertNotIn('authorization', result)
        self.assertNotIn('riskAcceptance', result)

    def test_lazy_transfer_rechecks_exact_producer_and_inventory(self):
        scans = dict(self.scans, revision=REVISION, producer=dict(runId=123, runAttempt=1, workflow='.github/workflows/ci.yml'))
        run = dict(id=123, run_attempt=1, head_sha=REVISION, path='.github/workflows/ci.yml')
        downloader = SimpleNamespace(trusted=Mock(return_value=True), api=Mock(side_effect=[run, {'total_count':0,'artifacts':[]}]), distribution_transport=Mock())
        restore.fetch_transport(self.directory, scans, downloader)
        downloader.distribution_transport.assert_called_once()
        for changed in (dict(run, run_attempt=2), dict(run, head_sha='f'*40), dict(run, path='.github/workflows/security.yml')):
            downloader.api.side_effect = [changed]; downloader.distribution_transport.reset_mock()
            with self.assertRaises(ValueError): restore.fetch_transport(self.directory, scans, downloader)
            downloader.distribution_transport.assert_not_called()
        downloader.api.side_effect = [run, {'total_count':1,'artifacts':[]}]
        with self.assertRaises(ValueError): restore.fetch_transport(self.directory, scans, downloader)

    def test_packaged_lazy_reader_works_without_source_tree_siblings(self):
        scans = dict(self.scans, revision=REVISION, producer=dict(runId=123, runAttempt=1, workflow='.github/workflows/ci.yml'))
        reader = self.directory/'reader.py'
        reader.write_text('from pathlib import Path\n'
            'def trusted(run):return True\n'
            'def api(endpoint):\n'
            ' if endpoint=="actions/runs/123":return '+repr(dict(id=123,run_attempt=1,head_sha=REVISION,path='.github/workflows/ci.yml'))+'\n'
            ' return {"total_count":0,"artifacts":[]}\n'
            'def distribution_transport(evidence,scans,run,inventory,*,qualification):\n'
            ' assert qualification is True\n'
            ' (evidence/"lazy-reader-called").write_text(str(run["id"]))\n')
        with patch.dict(os.environ,{'MAESTRO_DECISION_DOWNLOAD_SOURCE':str(reader)}), \
                patch.object(restore.common,'__file__',str(self.directory/'isolated-decisions/common.py')):
            restore.fetch_transport(self.directory,scans)
        self.assertEqual((self.directory/'lazy-reader-called').read_text(),'123')
        package = Path(__file__).parents[4]/'modules/features/installer/_lib/commands.nix'
        self.assertIn('MAESTRO_DECISION_DOWNLOAD_SOURCE=${../../../ci/authority/_source/decision-download.py}',package.read_text())


class ScanOverlap(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.output = Path(self.temp.name) / 'workflow'
        env = dict(GITHUB_ACTIONS='true', GITHUB_JOB='qualification', QUALIFICATION_CACHE_FIRST='true',
                   GITHUB_RUN_ID='1', GITHUB_RUN_ATTEMPT='2', GITHUB_SHA=REVISION,
                   GITHUB_REPOSITORY='closure-labs/maestro', GITHUB_ENV=str(self.output),
                   RUNNER_TEMP=self.temp.name, GH_TOKEN='fixture-only', GRYPE_DB_UPDATE_URL='invalid',
                   MAESTRO_GRYPE_PREFETCH='/fixture', GITHUB_OUTPUT='other-file')
        context = patch.dict(os.environ, env, clear=True)
        context.start()
        self.addCleanup(context.stop)
        self.hint = b'MAESTRO_GRYPE_HANDOFF=' + b'a' * 32 + b':' + b'b' * 64 + b'\n'

    def test_only_a_complete_parallel_update_forwards_one_hint(self):
        both = threading.Barrier(2, timeout=10)
        def run(args, *, env, cwd, **options):
            self.assertEqual(args, ['/fixture'])
            self.assertEqual(set(env), {'RUNNER_TEMP', 'GITHUB_ACTIONS', 'GITHUB_JOB', 'GITHUB_REPOSITORY',
                                        'GITHUB_RUN_ID', 'GITHUB_RUN_ATTEMPT', 'GITHUB_SHA', 'PATH',
                                        'HOME', 'GITHUB_ENV'})
            self.assertEqual(env['HOME'], cwd)
            self.assertNotEqual(env['GITHUB_ENV'], str(self.output))
            self.assertTrue(options['check'])
            Path(env['GITHUB_ENV']).write_bytes(self.hint)
            both.wait()
        with patch.object(restore.common.operations, 'run', side_effect=run):
            with restore.prepare_scan():
                both.wait()
                self.assertFalse(self.output.exists())
        self.assertEqual(self.output.read_bytes(), self.hint)

    def test_fallback_cannot_forward_partial_or_extra_settings(self):
        for result in (b'', self.hint[:-1], self.hint + b'OTHER=1\n', subprocess.TimeoutExpired('mock', 1)):
            def run(args, *, env, **options):
                if isinstance(result, Exception):
                    raise result
                Path(env['GITHUB_ENV']).write_bytes(result)
            with self.subTest(result=result), patch.object(restore.common.operations, 'run', side_effect=run):
                with restore.prepare_scan():
                    pass
                self.assertFalse(self.output.exists())

    def test_non_regular_receipt_cannot_forward_a_hint(self):
        target = Path(self.temp.name) / 'target'
        target.write_bytes(self.hint)
        for create in (os.mkfifo, lambda path: path.symlink_to(target), lambda path: os.link(target, path)):
            def run(args, *, env, **options):
                create(Path(env['GITHUB_ENV']))
            with self.subTest(create=create), patch.object(restore.common.operations, 'run', side_effect=run):
                with restore.prepare_scan():
                    pass
                self.assertFalse(self.output.exists())

    def test_failed_authority_cancels_prefetch_and_never_writes_hint(self):
        stopped = threading.Event()
        def wait_for_stop(*args):
            if restore.common.operations.CANCELLATION.get().wait(5):
                stopped.set()
            return self.hint
        with patch.object(restore, 'prefetch_database', side_effect=wait_for_stop):
            with self.assertRaisesRegex(ValueError, 'bad signature'), restore.prepare_scan():
                raise ValueError('bad signature')
        self.assertTrue(stopped.is_set())
        self.assertFalse(self.output.exists())

    def test_other_jobs_do_not_prefetch(self):
        with patch.dict(os.environ, {'GITHUB_JOB': 'other'}), patch.object(restore, 'prefetch_database') as run:
            with restore.prepare_scan():
                pass
            run.assert_not_called()


class NativeSubprocess(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name); self.log = self.root/'calls.jsonl'
        executable = self.root/'nix-store'
        executable.write_text('#!'+sys.executable+'\nimport json,os,sys,time\n'
            'with open(os.environ["CACHE_TEST_LOG"],"a") as f:f.write(json.dumps(sys.argv[1:])+"\\n")\n'
            'if "--dry-run" in sys.argv:print(os.environ.get("CACHE_TEST_PROBE",""),file=sys.stderr)\n'
            'if os.environ.get("CACHE_TEST_SLEEP"):time.sleep(60)\n'
            'sys.exit(int(os.environ.get("CACHE_TEST_EXIT","0")))\n')
        executable.chmod(0o700)
        self.environment = patch.dict(os.environ,dict(PATH=str(self.root)+os.pathsep+os.environ['PATH'],CACHE_TEST_LOG=str(self.log)))
        self.environment.start(); self.addCleanup(self.environment.stop)

    def test_real_contract_disables_all_builds_and_preserves_cache_trust(self):
        with patch.object(Path, 'exists', return_value=True): self.assertTrue(restore.cache_roots({ROOT}))
        calls = [json.loads(s) for s in self.log.read_text().splitlines()]
        self.assertEqual(len(calls),2); self.assertIn('--dry-run',calls[0]); self.assertNotIn('--dry-run',calls[1])
        for args in calls:
            self.assertEqual(args[-1],ROOT)
            for name,value in [('max-jobs','0'),('builders',''),('fallback','false'),('require-sigs','true')]:
                pos=args.index(name); self.assertEqual(args[pos-1],'--option'); self.assertEqual(args[pos+1],value)
            self.assertNotIn('substituters',args); self.assertNotIn('trusted-public-keys',args)

    def test_probe_failure_never_fetches(self):
        with patch.dict(os.environ,{'CACHE_TEST_EXIT':'1'}): self.assertFalse(restore.cache_roots({ROOT}))
        self.assertEqual(len(self.log.read_text().splitlines()),1)

    def test_successful_dry_run_with_unavailable_paths_does_not_fetch_partial_closure(self):
        other = '/nix/store/' + 'b'*32 + '-unavailable'
        report = f"these paths will be fetched:\n  {ROOT}\ndon't know how to build these paths:\n  {other}"
        with patch.dict(os.environ, {'CACHE_TEST_PROBE': report}):
            self.assertFalse(restore.cache_roots({ROOT,other}))
        calls = [json.loads(line) for line in self.log.read_text().splitlines()]
        self.assertEqual(len(calls),1)
        self.assertIn('--dry-run',calls[0])
        self.assertEqual(set(calls[0][-2:]),{ROOT,other})

    def test_real_subprocess_uses_only_packaged_flake_cache_extensions(self):
        cfg = self.root/'caches.json'
        cfg.write_text(json.dumps({'substituters':['https://fixture.invalid/cache'], 'keys':['fixture-1:key']}))
        with patch.dict(os.environ,{'MAESTRO_QUALIFICATION_CACHE_CONFIG':str(cfg)}), patch.object(Path,'exists',return_value=True):
            self.assertTrue(restore.cache_roots({ROOT}))
        for args in map(json.loads,self.log.read_text().splitlines()):
            self.assertEqual(args[args.index('extra-substituters')+1],'https://fixture.invalid/cache')
            self.assertEqual(args[args.index('extra-trusted-public-keys')+1],'fixture-1:key')
            self.assertNotIn('substituters',args); self.assertNotIn('trusted-public-keys',args)

    def test_bad_packaged_cache_configuration_fails_without_fallback(self):
        cfg = self.root/'caches.json'; cfg.write_text('{"substituters":["not a URL"],"keys":[]}')
        with patch.dict(os.environ,{'MAESTRO_QUALIFICATION_CACHE_CONFIG':str(cfg)}):
            with self.assertRaises(ValueError): restore.cache_roots({ROOT})
        self.assertFalse(self.log.exists())

    def test_real_timeout_cleanup_is_a_cache_miss(self):
        with patch.dict(os.environ,{'CACHE_TEST_SLEEP':'true'}), restore.common.operations.budget(0.2):
            self.assertFalse(restore.cache_roots({ROOT}))

    def test_derivations_and_non_store_arguments_never_execute(self):
        for value in (ROOT+'.drv','--option','/tmp/output'):
            with self.assertRaises(ValueError): restore.cache_roots({value})
        self.assertFalse(self.log.exists())


if __name__ == '__main__':
    unittest.main()
