# SPDX-License-Identifier: Apache-2.0
"""Keep one existing required CodeQL context pending until this attempt is authorized."""
import json
import os
import re

import decision_authority as authority
import codeql_findings as findings

APP_ID = 5384448
CHECK = 'Maintainer decision authority'
MARKER = re.compile(r'\n<!-- maestro-codeql-receipt (\{[^\n]+\}) -->$')


def latest_check(api, repository, sha, app_id=APP_ID):
    value = api(f'repos/{repository}/commits/{sha}/check-runs?check_name=Maintainer%20decision%20authority&filter=all&per_page=100')
    runs = value.get('check_runs') if isinstance(value, dict) else None
    findings.require(isinstance(runs, list) and type(value.get('total_count')) is int
                     and len(runs) == value['total_count'] and len(runs) <= 100,
                     'incomplete authority check inventory')
    matches = [check for check in runs if isinstance(check, dict)
               and check.get('name') == CHECK and check.get('app', {}).get('id') == app_id]
    for check in matches:
        findings.require(type(check.get('id')) is int and check['id'] > 0 and check.get('head_sha') == sha,
                         'invalid App check identity')
    return max(matches, key=lambda check: check['id']) if matches else None


def receipt(check, repository, sha, run_id, attempt):
    if not check or check.get('status') != 'completed' or check.get('conclusion') != 'success':
        return None
    summary = check.get('output', {}).get('summary')
    if not isinstance(summary, str) or len(summary) > 65536:
        return None
    match = MARKER.search(summary)
    if not match:
        return None
    value = json.loads(match[1], object_pairs_hook=findings.unique_object)
    fields = {'schema', 'repository', 'target', 'head', 'pullRequest', 'run', 'attempt',
              'digest', 'artifacts', 'reviewsSha256'}
    findings.require(isinstance(value, dict) and type(value.get('schema')) is int
                     and ((value['schema'] == 1 and set(value) == fields)
                          or (value['schema'] == 2 and set(value) == fields | {'acceptance'})),
                     'invalid authority receipt shape')
    if value.get('run') != run_id or value.get('attempt') != attempt:
        return None  # A same-SHA earlier run/attempt never releases this verdict.
    findings.require(type(value['schema']) is int and value['schema'] in (1, 2)
                     and value['repository'] == repository and value['target'] == sha
                     and type(value['run']) is int and type(value['attempt']) is int
                     and type(value['pullRequest']) is int and value['pullRequest'] > 0
                     and isinstance(value['head'], str) and authority.SHA.fullmatch(value['head'])
                     and all(isinstance(value[k], str) and re.fullmatch(r'[0-9a-f]{64}', value[k])
                             for k in ('digest', 'reviewsSha256'))
                     and check.get('external_id') == f'codeql-v1:{run_id}:{attempt}:{value["digest"]}',
                     'authority receipt identity mismatch')
    return value


def verify_acceptance(api, repository, record):
    if record['schema'] == 2:
        findings.verify_acceptance(api, repository, record['pullRequest'], record['head'],
                                   record['digest'], record['acceptance'])


def verify(api, repository, sha, run_id, attempt, event):
    check = latest_check(api, repository, sha)
    record = receipt(check, repository, sha, run_id, attempt)
    if record is None:
        return False
    run = findings.latest_run(api, repository, sha, event)
    findings.require((run['id'], run['run_attempt']) == (run_id, attempt), 'a newer scan superseded this verdict')
    pull = api(f'repos/{repository}/pulls/{record["pullRequest"]}')
    findings.require(pull.get('state') == 'open' and pull.get('base', {}).get('ref') == 'main'
                     and pull.get('base', {}).get('repo', {}).get('full_name') == repository
                     and pull.get('head', {}).get('sha') == record['head'], 'PR changed since authority decision')
    if event == 'pull_request':
        findings.require(record['head'] == sha, 'PR scan head mismatch')
    else:
        branch_name = run.get('head_branch')
        findings.require(isinstance(branch_name, str) and
                         re.fullmatch(r'gh-readonly-queue/main/pr-' + str(record['pullRequest']) + r'-[0-9a-f]{7,40}', branch_name),
                         'invalid live queue receipt identity')
        branch = api(f'repos/{repository}/git/ref/heads/{branch_name}')
        findings.require(branch.get('object', {}).get('sha') == sha, 'queue ref changed since authority decision')
    if findings.review_snapshot(api, repository, record['pullRequest']) != record['reviewsSha256']:
        return False  # Wait for fresh App evaluation of dismissal/edits/new reviews.
    verify_acceptance(api, repository, record)
    findings.require(findings.artifact_snapshot(api, repository, run_id, attempt, sha) == record['artifacts'],
                     'analysis reports changed since authority decision')
    newest = latest_check(api, repository, sha)
    if not newest or newest.get('id') != check['id'] or newest.get('conclusion') != 'success':
        return False
    # Recheck the run after all dependent API reads; failed/cancelled scans or
    # rerun-attempt races can never reuse this proof.
    final = findings.latest_run(api, repository, sha, event)
    findings.require((final['id'], final['run_attempt']) == (run_id, attempt), 'analysis changed before verdict')
    verify_acceptance(api, repository, record)
    return findings.review_snapshot(api, repository, record['pullRequest']) == record['reviewsSha256']


def require_current_run(current, repository, sha, run_id, attempt, event, *, allow_queued=False):
    """Keep identity and lifecycle failures distinguishable without logging API bodies."""
    findings.require(isinstance(current, dict), 'invalid verdict run response')
    source = current.get('repository')
    identities = {
        'id': type(current.get('id')) is int and current['id'] == run_id,
        'attempt': type(current.get('run_attempt')) is int and current['run_attempt'] == attempt,
        'head': current.get('head_sha') == sha,
        'event': current.get('event') == event,
        'workflow': current.get('path') == findings.WORKFLOW,
        'repository': isinstance(source, dict) and source.get('full_name') == repository,
    }
    mismatches = ','.join(name for name, matches in identities.items() if not matches)
    findings.require(not mismatches, 'verdict run identity mismatch: ' + mismatches)
    status, conclusion = current.get('status'), current.get('conclusion')
    # Report only fixed vocabulary, never arbitrary response text or credentials.
    safe_status = status if status in ('queued', 'requested', 'waiting', 'pending',
                                      'in_progress', 'completed') else 'unknown'
    safe_conclusion = conclusion if conclusion in ('success', 'failure', 'cancelled',
                                                  'timed_out', 'neutral', 'skipped',
                                                  'action_required', 'stale', 'startup_failure') else 'none-or-unknown'
    findings.require((status == 'in_progress' and conclusion is None)
                     or (status == 'completed' and conclusion == 'success')
                     or (allow_queued and status == 'queued' and 'conclusion' in current and conclusion is None),
                     f'verdict run lifecycle rejected: status={safe_status}; conclusion={safe_conclusion}')


def check_attempt_state(api, repository, sha, run_id, attempt, event):
    current = api(f'repos/{repository}/actions/runs/{run_id}')
    require_current_run(current, repository, sha, run_id, attempt, event, allow_queued=True)
    latest = findings.latest_attempt_metadata(api, repository, sha, event)
    findings.require((latest['id'], latest['run_attempt']) == (run_id, attempt), 'scan identity changed')
    require_current_run(latest, repository, sha, run_id, attempt, event, allow_queued=True)
    if any(run['status'] == 'queued' for run in (current, latest)):
        # Under runner backlog GitHub can start the verdict while the workflow
        # record still says queued. Only this read-only checkpoint uses job state.
        matches = [job for job in findings.attempt_jobs(api, repository, latest)
                   if isinstance(job, dict) and job.get('name') == 'Analyze (actions)']
        findings.require(len(matches) == 1, 'expected one current-attempt verdict job')
        job = matches[0]
        findings.require(type(job.get('id')) is int and job['id'] > 0
                         and type(job.get('run_id')) is int and job['run_id'] == run_id
                         and type(job.get('run_attempt')) is int and job['run_attempt'] == attempt
                         and job.get('head_sha') == sha, 'verdict job identity mismatch')
        findings.require(job.get('status') == 'in_progress' and 'conclusion' in job and job['conclusion'] is None,
                         'queued workflow has no running current-attempt verdict job')


def check_attempt(api, repository, sha, run_id, attempt, event):
    """Retire stale green authority once, leaving report/review work to events."""
    findings.require(repository == 'closure-labs/maestro' and authority.SHA.fullmatch(sha)
                     and type(run_id) is int and run_id > 0 and type(attempt) is int and attempt > 0,
                     'invalid in-run verdict context')
    findings.require(event in ('pull_request', 'merge_group', 'push', 'schedule', 'workflow_dispatch'),
                     'unsupported verdict event')
    check_attempt_state(api, repository, sha, run_id, attempt, event)
    status = 'not-applicable'
    if event in ('pull_request', 'merge_group'):
        # This required Actions job starts before scanner jobs can finish. It
        # cannot release an earlier same-SHA green App receipt. A missing or
        # blocking App check remains a required gate; this job never grants it.
        check = latest_check(api, repository, sha)
        passing = check and check.get('status') == 'completed' and check.get('conclusion') in ('success', 'neutral', 'skipped')
        if passing:
            findings.require(verify(api, repository, sha, run_id, attempt, event),
                             'stale authority success has not been invalidated for this scan attempt')
        status = 'current' if passing else 'required'
    else:
        findings.require(os.environ.get('GITHUB_REF') == 'refs/heads/main', 'protected main required')
    check_attempt_state(api, repository, sha, run_id, attempt, event)
    return {'run': run_id, 'attempt': attempt, 'authority': status}


def main():
    result = check_attempt(authority.github_api, os.environ['GITHUB_REPOSITORY'], os.environ['CODEQL_TARGET_SHA'],
                           int(os.environ['GITHUB_RUN_ID']), int(os.environ['GITHUB_RUN_ATTEMPT']), os.environ['GITHUB_EVENT_NAME'])
    print(json.dumps(result))
    print('Attempt checked once. Native reports and live findings acceptance remain enforced by Maintainer decision authority.')


if __name__ == '__main__':
    main()
