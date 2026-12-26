#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise native graph fallback with real immutable Git archives and fake Nix."""
import copy
import json
import os
from pathlib import Path
import shlex
import subprocess
import shutil
import sys
import tempfile
import unittest

from test_graph import fixture, graph
from test_verdict import route

SOURCE = Path(__file__).parents[1] / '_source'


class NativePlan(unittest.TestCase):
    def execute(self, *, active=True, unknown_base=False, legacy=False, unmapped=False,
                force=False, fork=False, validate_only=False, retained=False, bad_native=False, interrupted=False,
                bad_candidate='', bad_base=False, concurrent=False, event_name='workflow_dispatch', changed_paths=None, product_change=None,
                event_change=None, verify_tampering=False, probe=None):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            env = dict(os.environ, GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='/dev/null',
                       PYTHONDONTWRITEBYTECODE='1')
            def git(*args):
                return subprocess.check_output(['git', *args], cwd=root, env=env, text=True).strip()
            git('init', '-q')
            git('symbolic-ref', 'HEAD', 'refs/heads/main')
            git('config', 'user.name', 'Fixture')
            git('config', 'user.email', 'fixture@example.invalid')
            candidate = fixture()
            if active:
                candidate.update(mode='active', gatingEnabled=True)
            base = fixture()
            if unknown_base:
                base['schemaVersion'] = 99
            if event_name in ('pull_request', 'merge_group'):
                target = dict(id='media', name='installer', owner='features/installer',
                              attribute='packages.x86_64-linux.installer-iso',
                              derivation='/nix/store/'+'e'*32+'-installer.drv',
                              outputs={'out': '/nix/store/'+'e'*32+'-installer'},
                              dependencies=[], phases=['media', 'evidence', 'publish'],
                              requirements=['deterministic', 'verified-boot'])
                for model in (base, candidate):
                    model.update(mode='active', gatingEnabled=True, aspectIncludes={'maestro': ['platform']},
                                 policy={key: 'a'*64 for key in graph.PRODUCT_POLICIES},
                                 transport={role: [{'attribute': target['attribute'],
                                                    'derivation': target['derivation'], 'outputs': target['outputs']}]
                                            for role in ('appliance', 'installer', 'inventory')})
                    model['targets']['media'] = copy.deepcopy(target)
                candidate['targets']['0']['derivation'] = '/nix/store/'+'a'*32+'-changed-validation.drv'
                if product_change == 'target':
                    candidate['targets']['media']['derivation'] = '/nix/store/'+'a'*32+'-different-installer.drv'
                elif product_change == 'policy':
                    candidate['policy']['boot'] = 'b'*64
                elif product_change == 'transport':
                    candidate['transport']['installer'][0]['outputs'] = {'out': '/nix/store/'+'b'*32+'-other'}
                elif product_change == 'aspect':
                    candidate['aspectIncludes']['maestro'].append('xo')
            (root / 'docs').mkdir()
            (root / 'docs/feature-outputs.md').write_text(graph.ownership(candidate))
            (root / 'README.md').write_text('fixture\n')
            for path in graph.PIN_ONLY_WORKFLOWS.intersection(changed_paths or ()):
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                (root / path).write_text('        uses: actions/checkout@'+'a'*40+' # v1.0.0\n')
            git('add', '.')
            git('-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null', 'commit', '-qm', 'base')
            base_revision = git('rev-parse', 'HEAD')
            if event_name == 'pull_request':
                git('checkout', '-qb', 'fixture-branch')
            for path in changed_paths or ('future/unknown.nix' if unmapped else 'docs/change.md',):
                changed = root / path
                changed.parent.mkdir(parents=True, exist_ok=True)
                if path in graph.PIN_ONLY_WORKFLOWS:
                    changed.write_text('        uses: actions/checkout@'+'b'*40+' # v1.1.0\n'
                                       + ('        run: fixture\n' if event_change == 'workflow' else ''))
                else:
                    changed.write_text('fixture change\n')
            git('add', '.')
            git('-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null', 'commit', '-qm', 'candidate')
            if event_name == 'pull_request':
                head = git('rev-parse', 'HEAD')
                git('checkout', '-q', 'main')
                git('-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                    'merge', '--no-ff', '-qm', 'PR merge', 'fixture-branch')
            revision = git('rev-parse', 'HEAD')
            repository = 'closure-labs/maestro'
            event = {'repository': {'full_name': repository}}
            if event_name == 'pull_request':
                event['pull_request'] = {'base': {'ref': 'main', 'sha': base_revision, 'repo': event['repository']},
                                         'head': {'sha': head, 'repo': {'full_name': 'fork/repo' if fork else repository}}}
                if event_change == 'head':
                    event['pull_request']['head']['sha'] = base_revision
            if event_name == 'merge_group':
                event['merge_group'] = {'base_ref': 'refs/heads/main', 'base_sha': base_revision, 'head_sha': revision,
                                        'head_ref': 'refs/heads/gh-readonly-queue/main/pr-1'}
                if event_change == 'base':
                    event['merge_group']['base_sha'] = revision
            (root / 'event.json').write_text(json.dumps(event))
            (root / 'candidate-graph.json').write_text(json.dumps(None if bad_candidate == 'malformed' else candidate))
            (root / 'base-graph.json').write_text(json.dumps(base))
            initial = route('skip' if validate_only else
                            'qualify-media' if event_name in ('pull_request', 'merge_group') else 'reuse')
            if retained:
                initial['retained_evidence'] = {'schema': 1}
            if legacy:
                initial.pop('retained_evidence')
                initial['schema_version'] = 3
            (root / 'maestro-qualification-state.json').write_text(json.dumps(
                {'source_commit': 'a' * 40, 'artifact_run_id': 1}))
            binary = root / 'bin'
            binary.mkdir()
            def executable(name, content):
                p = binary / name
                p.write_text(content)
                p.chmod(0o755)
            executable('nix', '#!' + sys.executable + '\n' + '''
import os,sys
from pathlib import Path
if sys.argv[1] == 'eval':
    kind = 'base' if '/base#' in sys.argv[-1] else 'candidate'
    if os.environ['FIXTURE_CONCURRENT'] == 'true':
        # A bounded barrier checks actual overlap without timing the runner.
        import time
        root = Path(os.environ['FIXTURE_ROOT'])
        (root / (kind + '.ready')).touch()
        deadline = time.monotonic() + 10
        while not all((root / (name + '.ready')).exists() for name in ('base', 'candidate')):
            if time.monotonic() > deadline:
                raise SystemExit('Graph evaluations did not overlap')
            time.sleep(0.01)
    if kind == 'base' and os.environ['FIXTURE_BAD_BASE'] == 'true':
        print(Path(os.environ['FIXTURE_ROOT'], 'base-graph.json').read_text())
        raise SystemExit('Ignore even valid base bytes after a failed evaluation')
    if kind == 'candidate' and os.environ['FIXTURE_BAD_CANDIDATE'] == 'evaluation':
        raise SystemExit('Candidate evaluation failed')
    print(Path(os.environ['FIXTURE_ROOT'],kind+'-graph.json').read_text())
elif sys.argv[1:3] == ['derivation','show']:
    print('{}')
else:
    raise RuntimeError('Unexpected Nix work: '+repr(sys.argv))
''')
            executable('maestro-ci-graph', '#!' + shutil.which('bash') + '\nexec ' + shlex.quote(sys.executable)
                       + ' ' + shlex.quote(str((SOURCE / 'graph.py').resolve())) + ' "$@"\n')
            executable('maestro-ci-route', '#!' + sys.executable + '\n' + '''
import json,os
from pathlib import Path
if os.environ.get('FIXTURE_DISCOVER') == 'true':
    assert os.environ['FORCE_BUILD'] == 'false' and os.environ.get('ALLOW_REUSE', 'true') == 'true'
    if os.environ['GITHUB_EVENT_NAME'] == 'pull_request':
        assert os.environ['PR_HEAD_REPOSITORY'] == os.environ['GITHUB_REPOSITORY']
        assert os.environ['PR_HEAD_SHA'] == json.loads(Path('event.json').read_text())['pull_request']['head']['sha']
    value=json.loads(os.environ['FIXTURE_FULL_PLAN'])
    value['qualification'].update(mode='reuse')
    Path(os.environ['MAESTRO_CI_ROUTE_OUTPUT']).write_text(json.dumps(value))
    raise SystemExit(0)
assert os.environ['FORCE_BUILD'] == 'true'
assert os.environ['FORCE_ARTIFACT'] == 'true'
assert os.environ['ALLOW_REUSE'] == 'false'
if os.environ['FIXTURE_INTERRUPT'] == 'true':
    raise SystemExit(1)
value=json.loads(os.environ['FIXTURE_FULL_PLAN'])
value.update(schema_version=4, retained_evidence=None)
value['qualification'].update(required=True,mode='qualify-media',artifact_run_id=99,
    media_run_id=99,evidence_run_id=99,media_input='a'*64,evidence_input='b'*64)
if os.environ['FIXTURE_BAD_NATIVE'] == 'true':
    value['qualification']['mode']='reuse'
Path(os.environ['MAESTRO_CI_ROUTE_OUTPUT']).write_text(json.dumps(value))
Path('maestro-qualification-state.json').write_text(json.dumps(
    {'source_commit':os.environ['GITHUB_SHA'],'artifact_run_id':99}))
''')
            output = root / 'outputs.txt'
            output.touch()
            env.update(PATH=str(binary) + os.pathsep + os.environ['PATH'], FIXTURE_ROOT=str(root),
                       FIXTURE_BAD_NATIVE=str(bad_native).lower(), FIXTURE_INTERRUPT=str(interrupted).lower(),
                       RUNNER_ENVIRONMENT='github-hosted', DEVENV_CORES='3' if concurrent else '1',
                       FIXTURE_CONCURRENT=str(concurrent).lower(), FIXTURE_BAD_BASE=str(bad_base).lower(),
                       FIXTURE_BAD_CANDIDATE=bad_candidate,
                       GITHUB_SHA=revision, GITHUB_RUN_ID='99', GITHUB_EVENT_NAME=event_name,
                       GITHUB_REPOSITORY=repository, GITHUB_EVENT_PATH=str(root / 'event.json'),
                       GITHUB_OUTPUT=str(output), GITHUB_STEP_SUMMARY='', RUNNER_TEMP=str(root),
                       MAESTRO_SYSTEM_ROOT=str(root), MAESTRO_GRAPH_OUTPUT='ci-graph',
                       MERGE_BASE_SHA=base_revision if event_name == 'merge_group' else '',
                       PR_BASE_SHA=base_revision if event_name == 'pull_request' else '',
                       PUSH_BASE_SHA=base_revision if event_name == 'push' else '',
                       FORCE_BUILD=str(force).lower(), FORCE_ARTIFACT=str(force).lower(),
                       GRAPH_FORK=str(fork).lower(), VALIDATE_ONLY=str(validate_only).lower(),
                       CI_PLAN=json.dumps(initial), FIXTURE_FULL_PLAN=json.dumps(initial))
            if probe == 'reject':
                rejected = subprocess.run(['maestro-ci-graph', '--probe-repository-only', '--revision', revision,
                                           '--base-revision', base_revision], cwd=root, env=env,
                                          capture_output=True, text=True)
                self.assertEqual(rejected.returncode, 1, rejected.stderr)
                self.assertFalse(rejected.stdout)
            elif probe:
                if probe.startswith('graph-'):
                    env.update(GITHUB_ACTIONS='true', PR_HEAD_REPOSITORY=repository,
                               FIXTURE_DISCOVER=str(probe == 'graph-discover').lower())
                pending = root / 'route-output'
                routed = subprocess.run(['bash', str((SOURCE / 'route-plan.sh').resolve())], cwd=root,
                                        env=dict(env, GITHUB_OUTPUT=str(pending), MAESTRO_CI_ROUTE_OUTPUT=''),
                                        capture_output=True, text=True)
                self.assertEqual(routed.returncode, 0, routed.stderr)
                key, marker = pending.read_text().strip().split('=', 1)
                self.assertEqual(key, 'plan')
                if probe.startswith('graph-'):
                    self.assertEqual(json.loads(marker), dict(resolveAfterGraph=True, revision=revision,
                                                              baseRevision=base_revision))
                    env.pop('PR_HEAD_REPOSITORY')
                else:
                    self.assertEqual(json.loads(marker), graph.deferred_route(revision, base_revision))
                if probe in ('tamper', 'graph-tamper'):
                    marker = json.dumps(dict(json.loads(marker), baseRevision=revision))
                env['CI_PLAN'] = marker
            result = subprocess.run(['bash', str((SOURCE / 'plan.sh').resolve())], cwd=root, env=env,
                                    capture_output=True, text=True)
            plan_file, route_file = root / 'ci-graph/plan.json', root / 'ci-graph/route.json'
            plan = json.loads(plan_file.read_text()) if plan_file.exists() else None
            final = json.loads(route_file.read_text()) if route_file.exists() else None
            state_file = root / 'maestro-qualification-state.json'
            state = json.loads(state_file.read_text()) if state_file.exists() else None
            if result.returncode == 0:
                timing = json.loads((root / 'ci-graph/timings.json').read_text())
                self.assertEqual(timing['concurrentEvaluations'], concurrent)
                self.assertLessEqual(timing['graphReadySeconds'], timing['elapsedSeconds'])
            if plan and plan.get('repositoryOnly'):
                def verify():
                    return subprocess.run(['maestro-ci-graph', '--verify-repository-only', 'ci-graph'],
                                          cwd=root, env=env, capture_output=True, text=True)
                verified = verify()
                self.assertEqual(verified.returncode, 0, verified.stderr)
                if verify_tampering:
                    for name, changed_bytes in (
                        ('plan.json', json.dumps(dict(plan, evidenceReuseAuthorized=True)).encode()),
                        ('route.json', json.dumps(dict(final, publish_required=True)).encode()),
                        ('changed-inputs.txt', b'AGENTS.md\n'),
                        ('candidate.json', json.dumps(base).encode()),
                        ('base.json', json.dumps(candidate).encode()),
                        ('derivations.json', b'{"different": {}}'),
                    ):
                        with self.subTest(tampered=name):
                            file = root / 'ci-graph' / name
                            original = file.read_bytes()
                            file.write_bytes(changed_bytes)
                            self.assertNotEqual(verify().returncode, 0)
                            file.write_bytes(original)
                    env['GITHUB_EVENT_NAME'] = 'push'
                    self.assertNotEqual(verify().returncode, 0)
            outputs = dict(line.split('=', 1) for line in output.read_text().splitlines())
            return result, plan, final, state, outputs, revision, base_revision

    def test_graph_first_avoids_only_impossible_lookups(self):
        for event in ('push', 'pull_request', 'merge_group'):
            for fresh in (False, True):
                with self.subTest(event=event, fresh=fresh):
                    mode = 'fresh' if fresh else 'discover'
                    result, plan, final, state, outputs, revision, _ = self.execute(
                        event_name=event, changed_paths=['modules/change.nix'], unknown_base=fresh,
                        probe='graph-' + mode, concurrent=event != 'push')
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn('Graph-first qualification: ' + mode, result.stderr)
                    self.assertEqual(plan['completeQualificationRequired'], fresh)
                    self.assertFalse(plan['routeRegenerated'])
                    self.assertTrue(plan['completeValidationRequired'])
                    self.assertFalse(plan['evidenceReuseAuthorized'])
                    self.assertEqual(final['qualification']['mode'], 'qualify-media' if fresh else 'reuse')
                    self.assertEqual(state['source_commit'], revision if fresh else 'a' * 40)
                    self.assertEqual(json.loads(outputs['route_plan']), final)
                    self.assertEqual(plan['decisions']['routePlanSha256'], graph.digest(final))

    def test_graph_first_rechecks_marker_and_event_before_discovery(self):
        for case in (dict(probe='graph-tamper'), dict(probe='graph-discover', fork=True),
                     dict(probe='graph-fresh', unknown_base=True, interrupted=True)):
            with self.subTest(case=case):
                result, _, _, _, outputs, *_ = self.execute(
                    event_name='pull_request', changed_paths=['modules/change.nix'], **case)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(outputs)

    def test_exact_native_reuse_never_claims_its_authority_from_derivation_equality(self):
        result, plan, final, state, outputs, revision, base = self.execute()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(plan['candidateRevision'], revision)
        self.assertEqual(plan['baseRevision'], base)
        self.assertFalse(plan['evidenceReuseAuthorized'])
        self.assertFalse(plan['routeRegenerated'])
        self.assertEqual(state['artifact_run_id'], 1)
        self.assertFalse(plan['decisions']['jobs']['appliance']['required'])
        self.assertTrue(plan['decisions']['jobs']['scan']['required'])
        self.assertEqual(json.loads(outputs['route_plan']), final)
        self.assertEqual(json.loads(outputs['job_plan']), plan['decisions']['jobs'])
        self.assertEqual(plan['decisions']['routePlanSha256'], graph.digest(final))

    def test_fallback_regenerates_both_plan_and_current_producer_state(self):
        for case in ({'unknown_base': True}, {'bad_base': True, 'concurrent': True},
                     {'legacy': True}, {'unmapped': True},
                     {'force': True}, {'fork': True}, {'retained': True}):
            with self.subTest(case=case):
                result, plan, final, state, outputs, revision, _ = self.execute(**case)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(plan['completeQualificationRequired'])
                self.assertTrue(plan['routeRegenerated'])
                self.assertTrue(plan['fallbackReasons'])
                self.assertEqual(final['qualification']['mode'], 'qualify-media')
                self.assertEqual(final['qualification']['artifact_run_id'], 99)
                self.assertEqual(state, {'source_commit': revision, 'artifact_run_id': 99})
                self.assertTrue(plan['decisions']['jobs']['installer']['required'])
                self.assertEqual(json.loads(outputs['route_plan']), final)
                self.assertEqual(plan['decisions']['routePlanSha256'], graph.digest(final))

    def test_explicit_validation_only_is_preserved_but_force_overrides_it(self):
        result, plan, final, _, _, _, _ = self.execute(validate_only=True, unknown_base=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(plan['completeQualificationRequired'])
        self.assertEqual(final['qualification']['mode'], 'skip')
        result, plan, final, _, _, _, _ = self.execute(validate_only=True, force=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(plan['routeRegenerated'])
        self.assertEqual(final['qualification']['mode'], 'qualify-media')

    def test_shadow_retains_legacy_native_routing(self):
        result, plan, final, state, _, _, _ = self.execute(active=False, legacy=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(plan['gatingEnabled'])
        self.assertFalse(plan['routeRegenerated'])
        self.assertEqual(final['schema_version'], 3)
        self.assertEqual(state['artifact_run_id'], 1)

    def test_invalid_candidate_stops_before_routes_or_product_gate_outputs(self):
        for kind in ('evaluation', 'malformed'):
            with self.subTest(kind=kind):
                result, plan, final, state, outputs, _, _ = self.execute(bad_candidate=kind, concurrent=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIsNone(plan)
                self.assertIsNone(final)
                self.assertEqual(state['artifact_run_id'], 1)
                self.assertNotIn('route_plan', outputs)
                self.assertNotIn('manifest_sha256', outputs)

    def test_bad_or_interrupted_native_fallback_cannot_emit_gate_outputs(self):
        for case in ({'bad_native': True}, {'interrupted': True}):
            with self.subTest(case=case):
                result, _, _, _, outputs, _, _ = self.execute(unknown_base=True, **case)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn('manifest_sha256', outputs)
                self.assertNotIn('route_plan', outputs)

    def test_deferred_route_still_requires_full_graph_proof(self):
        for event in ('pull_request', 'merge_group'):
            with self.subTest(event=event):
                result, plan, final, state, outputs, _, _ = self.execute(
                    event_name=event, probe='defer', interrupted=True, verify_tampering=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(final, graph.REPOSITORY_ONLY_ROUTE)
                self.assertEqual(json.loads(outputs['route_plan']), final)
                self.assertIsNone(state)
                self.assertTrue(plan['completeValidationRequired'])
                self.assertFalse(plan['evidenceReuseAuthorized'])
                self.assertEqual(plan['repositoryOnly']['event'], event)

    def test_rejected_probe_leaves_regular_routing_in_place(self):
        for case in ({'force': True}, {'fork': True}, {'event_change': 'head'},
                     {'changed_paths': ['.github/workflows/ci.yml']},
                     {'changed_paths': ['.github/workflows/codeql.yml'], 'event_change': 'workflow'},
                     {'changed_paths': ['docs/change.md', 'flake.lock']}):
            with self.subTest(case=case):
                result, _, final, _, _, _, _ = self.execute(event_name='pull_request', probe='reject', **case)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(final['qualification']['mode'], 'qualify-media')

    def test_unproven_deferred_route_requires_new_native_producer(self):
        for case in ({'unknown_base': True}, {'product_change': 'target'}, {'product_change': 'policy'},
                     {'product_change': 'transport'}, {'product_change': 'aspect'}):
            with self.subTest(case=case):
                result, plan, final, state, outputs, revision, _ = self.execute(
                    event_name='merge_group', probe='defer', **case)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(plan['routeRegenerated'])
                self.assertIsNone(plan['repositoryOnly'])
                self.assertEqual(state, {'source_commit': revision, 'artifact_run_id': 99})
                self.assertEqual(final['qualification']['mode'], 'qualify-media')
                self.assertEqual(json.loads(outputs['route_plan']), final)
        for case in ({'unknown_base': True, 'interrupted': True}, {'bad_candidate': 'evaluation'},
                     {'product_change': 'target', 'bad_native': True}, {'probe': 'tamper'}):
            with self.subTest(case=case):
                result, _, _, _, outputs, _, _ = self.execute(
                    event_name='pull_request', **dict({'probe': 'defer'}, **case))
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn('route_plan', outputs)
                self.assertNotIn('manifest_sha256', outputs)

    def test_repository_only_changes_skip_without_retained_evidence(self):
        for event, paths in (
            ('merge_group', ['.github/workflows/codeql.yml', '.github/workflows/update-flake-lock.yml',
                             '.github/workflows/update-xo-input.yml']),
            ('pull_request', ['.github/workflows/open-staged-pr.yml', 'AGENTS.md', 'docs/ci-security.md',
                              'modules/ci/checks/contracts.nix', 'modules/features/development/_lib/commands.nix',
                              'modules/features/development/_lib/tasks.nix',
                              'modules/features/development/_source/open-staged-pr.py',
                              'modules/features/development/_source/open-staged-pr.sh',
                              'modules/features/development/_tests/test_open_staged_pr.py']),
        ):
            with self.subTest(event=event):
                result, plan, final, state, outputs, revision, base = self.execute(
                    event_name=event, changed_paths=paths, verify_tampering=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(final, graph.REPOSITORY_ONLY_ROUTE)
                self.assertIsNone(state)
                self.assertEqual(plan['repositoryOnly']['candidateRevision'], revision)
                self.assertEqual(plan['repositoryOnly']['baseRevision'], base)
                self.assertEqual(plan['repositoryOnly']['event'], event)
                self.assertTrue(plan['completeValidationRequired'])
                self.assertFalse(plan['evidenceReuseAuthorized'])
                self.assertFalse(plan['decisions']['jobs']['installer']['required'])
                self.assertEqual(json.loads(outputs['route_plan']), final)

    def test_repository_only_rejects_product_changes_and_control_paths(self):
        for case in ({'product_change': 'target'}, {'product_change': 'policy'}, {'product_change': 'transport'},
                     {'product_change': 'aspect'}, {'unknown_base': True}, {'force': True}, {'fork': True},
                     {'event_change': 'head'}, {'changed_paths': ['.github/workflows/ci.yml']},
                     {'changed_paths': ['.github/workflows/codeql.yml'], 'event_change': 'workflow'},
                     {'changed_paths': ['.github/actions/setup-nix/action.yml']},
                     {'changed_paths': ['modules/ci/graph/_source/graph.py']},
                     {'changed_paths': ['docs/change.md', 'modules/features/operator/menu/_source/frontend/Cargo.lock']}):
            with self.subTest(case=case):
                result, plan, final, state, _, _, _ = self.execute(event_name='pull_request', **case)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIsNone(plan['repositoryOnly'])
                self.assertEqual(final['qualification']['mode'], 'qualify-media')
                self.assertIsNotNone(state)
        result, plan, final, _, _, _, _ = self.execute(event_name='merge_group', event_change='base')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsNone(plan['repositoryOnly'])
        self.assertEqual(final['qualification']['mode'], 'qualify-media')


if __name__ == '__main__':
    unittest.main()
