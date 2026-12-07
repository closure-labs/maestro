#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Real ZIP subprocess boundaries and exact artifact selection, with no credentials."""
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch
import warnings
import zipfile

ROOT=Path(__file__).resolve().parents[4]
spec=importlib.util.spec_from_file_location('stage',ROOT/'modules/ci/security/_source/native-stage.py')
stage=importlib.util.module_from_spec(spec);spec.loader.exec_module(stage)


WINDOW = (stage.timestamp('2026-12-07T07:00:13Z'), stage.timestamp('2026-12-07T07:02:36Z'))


def artifact(artifact_id, created_at=None, **changes):
    return dict(id=artifact_id, name='report', expired=False, expires_at='2099-01-01T00:00:00Z',
                digest='sha256:' + 'a'*64, created_at=created_at,
                workflow_run=dict(id=7, head_sha='b'*40, head_branch='main')) | changes


def producer(**changes):
    return dict(id=7, run_attempt=2, head_sha='b'*40, head_branch='main',
                repository={'full_name':stage.REPO}, head_repository={'full_name':stage.REPO},
                path='.github/workflows/ci.yml', event='push', status='completed', conclusion='success',
                run_started_at='2026-12-07T07:00:13Z', updated_at='2026-12-07T07:02:36Z') | changes


class ArtifactStage(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.bin=self.root/'bin';self.bin.mkdir();fake=self.bin/'gh'
        fake.write_text('#!'+sys.executable+'\nimport os,sys\nfrom pathlib import Path\nassert sys.argv[1:4]==["api","--method","GET"]\nassert sys.argv[4]=="https://api.github.com/repos/closure-labs/maestro/actions/artifacts/1/zip"\nsys.stdout.buffer.write(Path(os.environ["FIXTURE_ARCHIVE"]).read_bytes())\n')
        fake.chmod(0o700);self.target=self.root/'selected';self.target.mkdir();self.archive=self.root/'fixture.zip'

    def make(self,entries):
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            with zipfile.ZipFile(self.archive,'w',zipfile.ZIP_DEFLATED) as z:
                for name,value in entries:z.writestr(name,value)
        return dict(id=1,size_in_bytes=self.archive.stat().st_size,
            archive_download_url='https://api.github.com/repos/closure-labs/maestro/actions/artifacts/1/zip',
            digest='sha256:'+hashlib.sha256(self.archive.read_bytes()).hexdigest())

    def download(self,row,names=None,limit=65536):
        with patch.dict(os.environ,PATH=str(self.bin)+os.pathsep+os.environ['PATH'],FIXTURE_ARCHIVE=str(self.archive)):
            stage.download(row,self.target,names if names is not None else {'item.json':'item.json'},[0],limit)

    def test_real_download_validates_zip_hash_and_extracts_only_selected_files(self):
        row=self.make([('item.json','{}'),('unused.json','not an input')]);self.download(row)
        self.assertEqual([p.name for p in self.target.iterdir()],['item.json'])

    def test_hash_endpoint_and_expansion_limits_fail_closed(self):
        row=self.make([('item.json','x'*10000)])
        for bad in (dict(row,digest='sha256:'+'0'*64),dict(row,archive_download_url='https://example.test/leak')):
            with self.subTest(row=bad),self.assertRaises(ValueError):self.download(bad)
        with self.assertRaises(ValueError):self.download(row,limit=1000)
        self.assertEqual(list(self.target.iterdir()),[])

    def test_missing_duplicate_traversal_and_special_members_reject(self):
        symlink=zipfile.ZipInfo('unselected');symlink.create_system=3;symlink.external_attr=(stat.S_IFLNK|0o777)<<16
        fifo=zipfile.ZipInfo('unselected');fifo.create_system=3;fifo.external_attr=(stat.S_IFIFO|0o600)<<16
        cases=[[('missing.json','{}')],[('../escape','x'),('item.json','{}')],
            [('item.json','{}'),('item.json','{}')],[(symlink,'outside'),('item.json','{}')],[(fifo,''),('item.json','{}')]]
        for entries in cases:
            for p in self.target.iterdir():p.unlink()
            with self.subTest(entries=str(entries)),self.assertRaises((ValueError,FileExistsError)):
                self.download(self.make(entries))
        self.assertFalse((self.root/'escape').exists())

    def test_exact_selection_rejects_missing_ambiguous_expired_and_wrong_source(self):
        row=dict(id=1,name='report',expired=False,expires_at='2099-01-01T00:00:00Z',digest='sha256:'+'a'*64,
            workflow_run=dict(id=7,head_sha='b'*40,head_branch='main'))
        for rows in ([],[row,row],[dict(row,expired=True)],
                     [dict(row,expires_at='2000-01-01T00:00:00Z')],
                     [dict(row,workflow_run=dict(row['workflow_run'],head_sha='c'*40))]):
            with self.subTest(rows=rows),patch.object(stage,'api',return_value={'artifacts':rows}),self.assertRaises(ValueError):
                stage.select(7,'b'*40,'report')
        with patch.object(stage,'api',return_value={'artifacts':[row]}):self.assertEqual(stage.select(7,'b'*40,'report')['id'],1)

    def test_select_filters_other_attempts_before_requiring_a_unique_artifact(self):
        rows = [
            artifact(3, '2026-12-07T07:03:12Z'),
            artifact(2, '2026-12-07T07:02:30Z'),
            artifact(1, '2026-12-07T02:41:03Z'),
        ]
        with patch.object(stage, 'api', side_effect=[producer(), {'artifacts': rows}]) as api:
            window = stage.attempt_window(7, 2, 'b'*40)
            self.assertEqual(stage.select(7, 'b'*40, 'report', window=window)['id'], 2)
        self.assertEqual(api.call_args_list[0].args, ('actions/runs/7/attempts/2',))

    def test_selected_attempt_duplicate_or_bad_timestamps_and_expiry_fail_closed(self):
        prior = artifact(1, '2026-12-07T02:41:03Z')
        current = artifact(2, '2026-12-07T07:02:30Z')
        for rows in ([prior], [prior, current, artifact(3, '2026-12-07T07:01:00Z')],
                     [prior, dict(current, expired=True)], [prior, dict(current, expires_at=None)],
                     [prior, dict(current, expires_at='2020-01-01T00:00:00Z')],
                     [current, artifact(3)], [current, artifact(3, '2026-12-07 07:00:13')]):
            with self.subTest(rows=rows), patch.object(stage, 'api', return_value={'artifacts': rows}):
                with self.assertRaises(ValueError):
                    stage.select(7, 'b'*40, 'report', window=WINDOW)

    def test_attempt_window_requires_exact_successful_protected_source_and_valid_times(self):
        for changes in (dict(id=True), dict(run_attempt=1), dict(head_sha='c'*40),
                        dict(head_branch='other'), dict(repository=None), dict(head_repository={}),
                        dict(path=None), dict(event='merge_group'), dict(status='in_progress'),
                        dict(conclusion='failure'), dict(run_started_at=None), dict(updated_at='invalid'),
                        dict(updated_at='2026-12-07T06:59:59Z')):
            with self.subTest(changes=changes), patch.object(stage, 'api', return_value=producer(**changes)):
                with self.assertRaises(ValueError):
                    stage.attempt_window(7, 2, 'b'*40)


class DiscoveredBoot(unittest.TestCase):
    def test_original_attempt_is_bound_to_immutable_proof_not_assumed_latest(self):
        result=dict(producer=dict(GITHUB_RUN_ATTEMPT='1'),boot=dict(disposition='verified-retained',origin=dict(runId=8,revision='b'*40)))
        proof=dict(producer=dict(GITHUB_REPOSITORY=stage.REPO,GITHUB_RUN_ID='8',GITHUB_RUN_ATTEMPT='2',GITHUB_SHA='b'*40))
        self.exercise(result,proof,(8,2,'b'*40))
        for changed in (dict(proof['producer'],GITHUB_RUN_ID='9'),dict(proof['producer'],GITHUB_RUN_ATTEMPT='0'),
                        dict(proof['producer'],GITHUB_SHA='c'*40)):
            with self.subTest(producer=changed),self.assertRaises(ValueError):self.exercise(result,dict(producer=changed),None)
        self.exercise(dict(result,boot=dict(result['boot'],origin=dict(runId=8,revision='b'*40,runAttempt=2))),
                      proof,(8,2,'b'*40))
        with self.assertRaises(ValueError):self.exercise(dict(result,boot=dict(result['boot'],origin=dict(runId=8,revision='b'*40,runAttempt=1))),proof,None)
    def test_executed_boot_needs_no_original_proof_and_bad_hint_rejects(self):
        result=dict(producer=dict(GITHUB_RUN_ATTEMPT='1'),boot=dict(disposition='executed'))
        self.exercise(result,{},None)
        for hint in (None,{},dict(runId=True,revision='b'*40),dict(runId=8,revision='b'*40,runAttempt=True)):
            with self.subTest(hint=hint),self.assertRaises(ValueError):
                self.exercise(dict(result,boot=dict(disposition='verified-retained',origin=hint)),{},None)
    def test_discovered_boot_metadata_is_bounded_before_parsing(self):
        result=dict(producer=dict(GITHUB_RUN_ATTEMPT='1'),boot=dict(disposition='verified-retained',origin=dict(runId=8,revision='b'*40)))
        proof=dict(producer=dict(GITHUB_REPOSITORY=stage.REPO,GITHUB_RUN_ID='8',GITHUB_RUN_ATTEMPT='2',GITHUB_SHA='b'*40))
        for current,original in ((dict(result,padding='x'*(4*1024**2)),proof),(result,dict(proof,padding='x'*(4*1024**2)))):
            with self.assertRaises(ValueError):self.exercise(current,original,None)
    def exercise(self,result,proof,expected):
        with tempfile.TemporaryDirectory() as temp:
            directory=Path(temp)/'stage';selected=[]
            def select(run,revision,name,*,window=None):
                hint = result['boot'].get('origin') or {}
                self.assertEqual(window, WINDOW if run == 7 or 'runAttempt' in hint else None)
                selected.append(name)
                return run,name
            def download(row,target,names,budget,limit):
                for source,destination in names.items():
                    value=result if row==(7,'maestro-ci-result') else proof if row==(8,'maestro-ci-result') else dict(evidenceFiles={}) if row[1]=='maestro-inventory-binding' else dict(source_commit='a'*40,evidence_run_id=7) if row[1]=='maestro-qualification-state' else {}
                    (target/destination).write_text(json.dumps(value))
            with patch.object(stage,'select',side_effect=select),patch.object(stage,'download',side_effect=download), \
                    patch.object(stage,'attempt_window',return_value=WINDOW) as window:
                actual=stage.stage_refresh(directory,7,1,'a'*40,None,discover_origin=True)
                self.assertEqual(actual,expected)
                self.assertEqual(selected.count('maestro-ci-result'),2 if result['boot']['disposition']=='verified-retained' else 1)
                self.assertNotIn('maestro-distribution-transport',selected)
                self.assertEqual(window.call_args_list[0].args,(7,1,'a'*40))
                if 'runAttempt' in (result['boot'].get('origin') or {}):
                    self.assertEqual(window.call_args_list[1].args,expected)


class StagePurpose(unittest.TestCase):
    def test_health_stages_one_exact_small_artifact_without_original_inventory_or_transport(self):
        with tempfile.TemporaryDirectory() as temporary:
            destination=Path(temporary)/'health'
            with patch.object(stage,'select',return_value={'id':20}) as select,patch.object(stage,'download') as download:
                stage.stage_health(destination,20,'b'*40)
            select.assert_called_once_with(20,'b'*40,'maestro-native-health')
            self.assertEqual(set(download.call_args.args[2]),{'native-health.json','security-result.json','inputs.sha256',
                'findings.json','source-policy.json','effective-policy.json','critical-applicability.json'})
            self.assertEqual(download.call_count,1)
            self.assertEqual(download.call_args.args[4],stage.CAP)

    def test_refresh_fetches_only_original_inputs_and_never_a_transport(self):
        for refresh in (False,True):
            with tempfile.TemporaryDirectory() as temporary:
                destination=Path(temporary)/'data';seen=[]
                def select(run,revision,name,*,window=None):
                    self.assertNotIn('transport',name)
                    self.assertEqual(window, WINDOW)
                    return {'name':name}
                def download(row,directory,names,budget,limit):
                    seen.append((row['name'],set(names)))
                    for source,target in names.items():
                        value={}
                        if row['name']=='maestro-ci-result':value={'producer':{'GITHUB_RUN_ATTEMPT':'1'},'boot':{'disposition':'executed'}}
                        if row['name']=='maestro-inventory-binding':value={'evidenceFiles':{'document.json':'a'*64}}
                        if row['name']=='maestro-qualification-state':value={'source_commit':'b'*40,'evidence_run_id':7}
                        (directory/target).write_text(json.dumps(value))
                with patch.object(stage,'select',side_effect=select),patch.object(stage,'download',side_effect=download), \
                        patch.object(stage,'attempt_window',return_value=WINDOW) as window:
                    (stage.stage_refresh if refresh else stage.stage)(destination,7,1,'b'*40,None)
                window.assert_called_once_with(7,1,'b'*40)
                report=next(names for name,names in seen if name=='maestro-security-report')
                self.assertEqual(report,{'product.json','scans.json','security-result.json'}|(
                    {'inputs.sha256','inventory/Cargo.lock'} if refresh else
                    {'findings.json','source-policy.json','effective-policy.json','critical-applicability.json'}))
                self.assertEqual(sum(name=='maestro-security-report' for name,_ in seen),1)


class ProtectionPlan(unittest.TestCase):
    def test_only_approved_review_changes_then_one_app_check_removal(self):
        p=json.loads((ROOT/'docs/native-cutover/ruleset-20919039-plan.json').read_text())
        before=p['baseline'];a=p['phase_a'];b=p['phase_b']
        clone=json.loads(json.dumps(before))
        review=next(r for r in clone['rules'] if r['type']=='pull_request')['parameters']
        review.update(required_approving_review_count=1,dismiss_stale_reviews_on_push=True,
            require_code_owner_review=True,require_last_push_approval=True)
        self.assertEqual(clone,a)
        checks=next(r for r in clone['rules'] if r['type']=='required_status_checks')['parameters']
        checks['required_status_checks']=[v for v in checks['required_status_checks']
            if v!={'context':'Maintainer decision authority','integration_id':5384448}]
        self.assertEqual(clone,b)
        self.assertTrue(review['require_extra_approval_for_unattributed_changes'])
        self.assertEqual(a['bypass_actors'],[]);self.assertEqual(b['bypass_actors'],[])
        self.assertEqual(sum(v['integration_id']==15368 for v in checks['required_status_checks']),5)


if __name__=='__main__':unittest.main()
