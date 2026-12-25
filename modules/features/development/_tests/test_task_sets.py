#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the generated launcher against every actual CI task invocation."""
import json
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[4]
WORKFLOW = '.github/workflows/ci.yml'
PROJECT = 'closure-labs/maestro'
REF = 'refs/pull/17/merge'
HOSTED = dict(GITHUB_ACTIONS='true', GITHUB_REPOSITORY=PROJECT, GITHUB_EVENT_NAME='pull_request',
              GITHUB_REF=REF, GITHUB_WORKFLOW_REF=f'{PROJECT}/{WORKFLOW}@{REF}')


def launch(args, **environment):
    output = subprocess.check_output([launcher, *args], env=environment)
    return output.decode().split('\0')[:-1]


class TaskSets(unittest.TestCase):
    def test_all_workflow_tasks_keep_their_arguments_and_dependencies(self):
        jobs = json.loads(subprocess.check_output(['yq', '-o=json', '.jobs', ROOT / WORKFLOW]))
        self.assertEqual(set(sets['jobs']), set(jobs) - {'incoming_secret_scan', 'signing'})
        for job, definition in jobs.items():
            for step in definition.get('steps', []):
                if 'run' not in step:
                    continue
                with self.subTest(job=job, step=step['name']):
                    command = shlex.split(step['run'])
                    self.assertEqual(command[:5], ['nix', 'run', '--accept-flake-config', '.#devenv', '--'])
                    arguments = command[5:]
                    self.assertIn(arguments[-1], sets['jobs'].get(job, sets['full']))
                    expected = list(arguments)
                    if job in sets['jobs']:
                        expected[2:2] = ['--option', 'maestroTaskSet:string', job]
                    self.assertEqual(launch(arguments, **HOSTED, GITHUB_JOB=job), expected)
        for task in ('ci:repository-audit:flake', 'ci:repository-audit:format'):
            self.assertIn(task, sets['jobs']['audit'])

    def test_xo_prefetch_only_overlaps_appliance_and_never_selects_its_result(self):
        pin = json.loads((ROOT / '.tack/pins.lock.json').read_text())['xo-nixpkg']
        args = ['tasks', 'run', '--mode', 'single', '--option', 'packages:pkgs!', '', 'ci:build:appliance']
        expected = args[:2] + ['--option', 'maestroTaskSet:string', 'qualification'] + args[2:]
        with tempfile.TemporaryDirectory() as tmp:
            nix = Path(tmp) / 'nix'
            hosted = dict(HOSTED, GITHUB_JOB='qualification', HOME=tmp, MAESTRO_CI_NIX_BIN=str(nix),
                          GH_TOKEN='fixture', NIX_CONFIG='fixture')
            for delay, status in ((0, 0), (30, 17)):
                # The native stub waits on stdin while prefetch fails or stalls.
                nix.write_text(f'#!{sys.executable}\nimport json, os, sys, time\n'
                               'assert "GH_TOKEN" not in os.environ and "NIX_CONFIG" not in os.environ\n'
                               'print(json.dumps(sys.argv[1:]), flush=True)\n'
                               f'time.sleep({delay})\nsys.exit(1)\n')
                nix.chmod(0o700)
                with subprocess.Popen([launcher, *args], env=dict(hosted, TEST_TASK_STATUS='stdin'),
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as task:
                    self.assertIn(b'XO source prefetch started', task.stderr.readline())
                    self.assertEqual(json.loads(task.stderr.readline()), [
                        '--extra-experimental-features', 'nix-command', '--option', 'substituters', 'https://cache.nixos.org/',
                        '--option', 'netrc-file', '/dev/null', '--option', 'access-tokens', '',
                        'store', 'prefetch-file', '--unpack', '--name', 'source', '--expected-hash', pin['narHash'],
                        f"https://github.com/closure-labs/xo-nixpkg/archive/{pin['rev']}.tar.gz"])
                    out, _ = task.communicate(f'{status}\n'.encode(), timeout=4)
                    self.assertEqual(task.returncode, status)
                    self.assertEqual(out.decode().split('\0')[:-1], expected)
            for arguments, changes in ((args[:-1] + ['ci:build:installer'], {}), (args, dict(GITHUB_JOB='audit')),
                                       (args, dict(GITHUB_ACTIONS='false')), (args, dict(GITHUB_REPOSITORY='fork'))):
                result = subprocess.run([launcher, *arguments], env=dict(hosted, **changes), capture_output=True,
                                        check=True, timeout=4)
                self.assertNotIn(b'prefetch', result.stderr)

    def test_plan_uses_one_scope_for_all_ci_events(self):
        args = ['tasks', 'run', '--mode', 'single', '--option', 'packages:pkgs!', '', 'ci:graph:plan']
        for event, ref in (('pull_request', REF), ('merge_group', 'refs/heads/gh-readonly-queue/main/pr-17'),
                           ('push', 'refs/heads/main'), ('schedule', 'refs/heads/main'),
                           ('workflow_dispatch', 'refs/heads/main')):
            with self.subTest(event=event):
                env = dict(HOSTED, GITHUB_JOB='route', GITHUB_EVENT_NAME=event, GITHUB_REF=ref,
                           GITHUB_WORKFLOW_REF=f'{PROJECT}/{WORKFLOW}@{ref}')
                self.assertEqual(launch(args, **env), args[:2] + ['--option', 'maestroTaskSet:string', 'route'] + args[2:])

    def test_other_contexts_keep_the_complete_shell(self):
        hosted = dict(HOSTED, GITHUB_JOB='route')
        args = ['tasks', 'run', '--mode', 'single', '--option', 'packages:pkgs!', '', 'ci:route']
        for changes in (dict(GITHUB_JOB='signing'), dict(GITHUB_JOB='../unknown'),
                        dict(GITHUB_EVENT_NAME='workflow_run'), dict(GITHUB_ACTIONS='false'),
                        dict(GITHUB_REPOSITORY='another/maestro'), dict(GITHUB_REF='refs/heads/main'),
                        dict(GITHUB_WORKFLOW_REF=f'{PROJECT}/.github/workflows/release.yml@{REF}')):
            with self.subTest(changes=changes):
                self.assertEqual(launch(args, **dict(hosted, **changes)), args)
        self.assertEqual(launch(args), args)
        self.assertEqual(launch(['shell'], **hosted), ['shell'])
        self.assertEqual(launch(['tasks', 'list'], **hosted), ['tasks', 'list'])


if __name__ == '__main__':
    sets = json.loads(Path(sys.argv[1]).read_text())
    launcher = sys.argv[2]
    unittest.main(argv=sys.argv[:1])
