#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the generated launcher against every actual CI task invocation."""
import json
from pathlib import Path
import shlex
import subprocess
import sys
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
