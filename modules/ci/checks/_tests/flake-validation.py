#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the real validation shell with a fake Nix; no evaluation or builds."""
import ast
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[4]
SOURCE = ROOT / 'modules/ci/checks/_source/flake-validation.sh'
WORKFLOW = ROOT / '.github/workflows/flake-checks.yml'
PRODUCTS = ['.#nixosConfigurations.maestro.config.system.build.toplevel', '.#installer-iso',
            '.#xen-orchestra-ce', '.#maestro-menu', '.#maestroctl', '.#deploy-template']
CACHE_SOURCE = (ROOT / 'modules/flake/caches.nix').read_text()


def cache_values(field):
    body = re.search(re.escape(field) + r' = \[([^\]]+)\]', CACHE_SOURCE, re.S).group(1)
    return re.findall(r'"([^"]+)"', body)


CACHE_URLS = cache_values('extra-substituters')
CACHE_KEYS = cache_values('extra-trusted-public-keys')
BASE_CONFIG = 'substituters = https://cache.nixos.org/\nmax-jobs = 1'
EXPECTED_CONFIG = (BASE_CONFIG + '\nextra-substituters = ' + ' '.join(CACHE_URLS)
                   + '\nextra-trusted-public-keys = ' + ' '.join(CACHE_KEYS))


class FlakeValidation(unittest.TestCase):
    def run_shell(self, fail_at=0, missing_cache=False):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            calls = directory / 'calls.jsonl'
            fake = directory / 'nix'
            fake.write_text('#!' + sys.executable + '\n' + '''
import json, os, sys
from pathlib import Path
p = Path(os.environ['FAKE_NIX_CALLS'])
count = len(p.read_text().splitlines()) if p.exists() else 0
with p.open('a') as stream:
    stream.write(json.dumps({'argv': sys.argv[1:], 'cwd': os.getcwd(), 'nixConfig': os.environ['NIX_CONFIG']}) + '\\n')
if count + 1 == int(os.environ['FAKE_NIX_FAIL_AT']):
    sys.exit(17)
''')
            fake.chmod(0o700)
            env = dict(os.environ, PATH=str(directory) + os.pathsep + os.environ['PATH'],
                       FAKE_NIX_CALLS=str(calls), FAKE_NIX_FAIL_AT=str(fail_at), MAESTRO_SYSTEM_ROOT=str(ROOT),
                       NIX_CONFIG=BASE_CONFIG, MAESTRO_FLAKE_CACHE_URLS=' '.join(CACHE_URLS),
                       MAESTRO_FLAKE_CACHE_KEYS=' '.join(CACHE_KEYS))
            if missing_cache:
                del env['MAESTRO_FLAKE_CACHE_KEYS']
            result = subprocess.run([shutil.which('bash'), str(SOURCE)], cwd=directory, env=env,
                                    capture_output=True, text=True, timeout=10)
            rows = [json.loads(line) for line in calls.read_text().splitlines()] if calls.exists() else []
            self.assertTrue(all(row['nixConfig'] == EXPECTED_CONFIG for row in rows))
            self.assertTrue(all(row['cwd'] == str(ROOT) for row in rows))
            return result, [row['argv'] for row in rows]

    def test_real_shell_realizes_all_checks_and_essential_products_once(self):
        result, calls = self.run_shell()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, [['flake', 'check', '--no-write-lock-file', '--print-build-logs'],
                                ['build', '--no-write-lock-file', '--no-link', '--print-build-logs', *PRODUCTS]])
        self.assertEqual(result.stdout, '')
        self.assertIn('Realize all ordinary flake checks', result.stderr)
        self.assertIn('Build the appliance', result.stderr)
        self.assertIn('Ordinary flake validation completed', result.stderr)
        plan = json.loads((ROOT / 'modules/ci/graph/_lib/plans.json').read_text())
        targets = plan['validation']['targets']
        self.assertEqual(len(targets), 20)
        self.assertTrue(all(t['attribute'].startswith('checks.x86_64-linux.') for t in targets))

    def test_each_failure_stops_without_fallback_or_further_builds(self):
        for phase in (1, 2):
            with self.subTest(phase=phase):
                result, calls = self.run_shell(phase)
                self.assertEqual(result.returncode, 17)
                self.assertEqual(len(calls), phase)

    def test_missing_cache_configuration_fails_before_any_nix_command(self):
        result, calls = self.run_shell(missing_cache=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(calls, [])

    def test_cache_lists_are_inherited_from_existing_declarations_without_expansion(self):
        generated = (ROOT / 'flake.nix').read_text()
        for field, expected in (('extra-substituters', CACHE_URLS), ('extra-trusted-public-keys', CACHE_KEYS)):
            body = re.search(re.escape(field) + r' = \[([^\]]+)\]', generated, re.S).group(1)
            self.assertEqual(re.findall(r'"([^"]+)"', body), expected)
        owner = (ROOT / 'modules/ci/checks/commands.nix').read_text()
        self.assertIn('cacheConfig = config.flake-file.nixConfig;', owner)
        packaged = (ROOT / 'modules/ci/checks/_lib/commands.nix').read_text()
        self.assertIn('pkgs.lib.escapeShellArg (pkgs.lib.concatStringsSep " " cacheConfig.extra-substituters)', packaged)
        self.assertIn('pkgs.lib.escapeShellArg (pkgs.lib.concatStringsSep " " cacheConfig.extra-trusted-public-keys)', packaged)
        self.assertNotIn('--accept-flake-config', SOURCE.read_text())
        self.assertNotIn('TOKEN', SOURCE.read_text())

    def test_trial_is_retired_and_required_ci_keeps_one_complete_audit(self):
        self.assertFalse(WORKFLOW.exists())
        value=json.loads(subprocess.check_output(['yq','-o=json','.',str(ROOT/'.github/workflows/ci.yml')],text=True))
        jobs=value['jobs'];self.assertNotIn('comparison',jobs)
        for name,job in jobs.items():
            needs=job.get('needs',[])
            self.assertTrue(set([needs] if isinstance(needs,str) else needs)<=set(jobs),name)
        self.assertNotIn('needs.comparison', (ROOT/'.github/workflows/ci.yml').read_text())
        self.assertIn('audit',jobs['verdict']['needs'])
        audit=next(s for s in jobs['audit']['steps'] if s['name']=='Validate repository')
        self.assertIn('ci:repository-audit',audit['run'])
        self.assertEqual(set(jobs['audit']['needs']), {'route', 'preflight'})
        self.assertNotIn('audit_checks', jobs)
        self.assertNotIn('if', jobs['audit'])  # success of both producers is mandatory
        self.assertEqual(jobs['audit']['permissions'], {'contents': 'read', 'actions': 'read'})
        self.assertEqual(audit['env']['GH_TOKEN'], '${{ github.token }}')
        audit_runs = [step for job in jobs.values() for step in job.get('steps', [])
                      if 'ci:repository-audit' in step.get('run', '')]
        self.assertEqual(len(audit_runs), 1)
        self.assertFalse(any(step.get('with', {}).get('name', '').startswith('maestro-audit-raw')
                             for job in jobs.values() for step in job.get('steps', [])))
        self.assertLess(jobs['audit']['steps'].index(audit),
                        next(i for i, step in enumerate(jobs['audit']['steps']) if step.get('id') == 'reference'))
        binding = next(step for step in jobs['audit']['steps'] if step.get('id') == 'reference')
        self.assertIn('ci:graph:reference', binding['run'])
        enforce=next(s for s in jobs['verdict']['steps'] if s['name']=='Enforce the conditional CI graph')
        self.assertEqual(enforce['env']['AUDIT_RESULT'], '${{ needs.audit.result }}')
        self.assertNotIn('COMPARISON_RESULT',enforce['env'])
        policy=json.loads((ROOT/'modules/ci/authority/_source/github/main-ruleset.json').read_text())
        required=[c['context'] for r in policy['rules'] if r['type']=='required_status_checks' for c in r['parameters']['required_status_checks']]
        self.assertIn('Required CI verdict',required)
        self.assertNotIn('Ordinary flake validation (non-required)',required)

    def test_preflight_runs_alongside_planning_and_gates_expensive_work(self):
        value = json.loads(subprocess.check_output(
            ['yq', '-o=json', '.', str(ROOT / '.github/workflows/ci.yml')], text=True))
        jobs = value['jobs']
        preflight = jobs['preflight']
        self.assertNotIn('needs', preflight)
        self.assertNotIn('if', preflight)
        self.assertNotIn('needs', jobs['route'])
        self.assertEqual(preflight['permissions'], {'contents': 'read'})
        self.assertNotIn('secrets.', json.dumps(preflight))
        self.assertTrue(any(step.get('run', '').endswith(' ci:preflight') for step in preflight['steps']))
        self.assertEqual(set(jobs['qualification']['needs']), {'route', 'preflight'})
        self.assertIn('preflight', jobs['verdict']['needs'])
        enforce = next(step for step in jobs['verdict']['steps'] if step['name'] == 'Enforce the conditional CI graph')
        self.assertEqual(enforce['env']['PREFLIGHT_RESULT'], '${{ needs.preflight.result }}')

    def test_task_is_native_and_trial_has_an_explicit_end(self):
        tasks = (ROOT / 'modules/ci/checks/_lib/tasks.nix').read_text()
        self.assertIn('"ci:flake:validate".exec = runFlakePackage "maestro-ci-flake-validation" "";', tasks)
        commands = (ROOT / 'modules/ci/checks/_lib/commands.nix').read_text()
        self.assertIn('runtimeInputs = [ciNix];', commands)
        note = (ROOT / 'docs/flake-validation-migration.md').read_text()
        self.assertIn('trial is retired', note)
        self.assertIn('twenty obligations remain mandatory', note)

    def test_preflight_checks_the_installed_determinate_patch_against_the_same_pin(self):
        checks = ROOT / 'modules/ci/checks'
        platform = ROOT / 'modules/features/platform'
        self.assertIn('.#checks.x86_64-linux.workflow-policy', (checks / '_lib/commands.nix').read_text())
        contract = (checks / 'contracts.nix').read_text()
        self.assertIn('test -e ${determinatePatch}', contract)
        self.assertIn('patch --batch --forward --fuzz=0 -p1', contract)
        for directory, text in ((checks, contract), (platform, (platform / 'nix.nix').read_text())):
            self.assertIn('inputs.determinate.inputs.nix', text)
            patch = re.search(r'\$\{([^}]+/determinate-cxa-throw\.patch)\}', text)
            self.assertIsNotNone(patch)
            self.assertEqual((directory / patch[1]).resolve(), platform / '_source/determinate-cxa-throw.patch')

    def test_health_classes_are_all_selected_once_across_both_fixture_derivations(self):
        # Explicit unittest selectors must never silently drop a new test class.
        security = ROOT / 'modules/ci/security'
        tree = ast.parse((security / '_tests/native-health.py').read_text())
        suites = [node.name for node in tree.body if isinstance(node, ast.ClassDef)
                  and any(isinstance(case, ast.FunctionDef) and case.name.startswith('test_')
                          for case in node.body)]
        shared = (security / '_lib/release-health-fixtures.nix').read_text()
        audit = (security / 'checks.nix').read_text()
        preflight = (ROOT / 'modules/ci/checks/contracts.nix').read_text()
        for command in (preflight, audit):
            self.assertIn('test -e ${releaseHealthFixtures}', command)
        self.assertIn('/_tests/native-release-stage.py', shared)
        self.assertNotIn('/_tests/native-release-stage.py', audit)
        selector = r'/native-health\.py (\w+)\s*$'
        early = re.findall(selector, shared, re.MULTILINE)
        later = re.findall(selector, audit, re.MULTILINE)
        self.assertIn('NativeHealth', early)
        self.assertIn('LargeReports', later)
        self.assertCountEqual(early + later, suites)


if __name__ == '__main__':
    unittest.main()
