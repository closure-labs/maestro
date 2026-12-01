#!/usr/bin/env python3
"""Publish App-origin human authority checks using only trusted main code and GitHub metadata."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from security_decisions import canonical_hash, load_json

import decision_authority as authority
import review_routing
import recovery_context
import codeql_findings
import codeql_verdict
from common import config, parser, emit, run, main_revision
CHECK_NAME = 'Maintainer decision authority'
COLLECTOR = '.github/workflows/decision-events.yml'
QUEUE = re.compile(r'gh-readonly-queue/main/pr-([1-9][0-9]*)-[0-9a-f]{7,40}')
PROPOSAL = re.compile(r'automation/decisions/(security|releases)/([0-9a-f]{64})\.json')
GOVERNED_PREFIXES = ('nix/', 'ci/', 'lib/', 'pkgs/', 'npins/', 'scripts/', 'sources/', '.github/', 'automation/',
                     'modules/ci/authority/_tests/decisions/', 'modules/', 'host/', 'modules/features/installer/_source/', 'modules/features/xcp-ng/template/_source/')
GOVERNED_FILES = {'default.nix', 'flake.nix', 'flake.lock', 'devenv.nix', 'devenv.yaml', 'devenv.lock', 'secretspec.toml',
                  'cosign.pub', 'zizmor.yml', '.zizmor.yml', '.gitleaks.toml', 'gitleaks.toml', '.gitleaksignore'}


def governed(path):
    return path in GOVERNED_FILES or path.startswith(GOVERNED_PREFIXES)


def post_check(repository, sha, conclusion, summary, app_id, api_post=None, *, receipt=None,
               details_url=None, github=None):
    if not authority.SHA.fullmatch(sha):
        raise authority.AuthorityError('Check target must be an immutable SHA')
    body = {'name': CHECK_NAME, 'head_sha': sha, 'status': 'completed' if conclusion else 'in_progress',
            'output': {'title': CHECK_NAME, 'summary': summary[:60000]}}
    if conclusion is not None:
        body['conclusion'] = conclusion
    if details_url:
        body['details_url'] = details_url
    if receipt is not None:
        body['external_id'] = f'codeql-v1:{receipt["run"]}:{receipt["attempt"]}:{receipt["digest"]}'
        body['output']['summary'] += '\n<!-- maestro-codeql-receipt ' + json.dumps(receipt, sort_keys=True, separators=(',', ':')) + ' -->'
    # Preserve append-only transitions. A new check ID lets the read-only
    # verdict detect an intervening change to the decision while verifying it.
    try:
        existing = codeql_verdict.latest_check(github or authority.github_api, repository, sha, app_id)
    except authority.AuthorityError:
        # An unavailable history must never suppress a fresh blocking result.
        existing = None
    if (existing and (existing.get('details_url') == details_url
            or (existing.get('details_url') or '').startswith(f'https://github.com/{repository}/actions/runs/'))
            and all(existing.get(key) == body.get(key) for key in ('status', 'conclusion', 'external_id'))
            and all(existing.get('output', {}).get(key) == value for key, value in body['output'].items())):
        return existing
    if api_post is None:
        result = subprocess.run(['gh', 'api', '--method', 'POST', f'repos/{repository}/check-runs', '--input', '-'],
                                input=json.dumps(body), text=True, capture_output=True, timeout=60)
        if result.returncode:
            raise authority.AuthorityError('Could not publish App-origin maintainer authority check')
        response = json.loads(result.stdout)
    else:
        response = api_post(f'repos/{repository}/check-runs', body)
    if not isinstance(response, dict) or response.get('app', {}).get('id') != app_id:
        raise authority.AuthorityError('Authority check was not posted by the configured review App')
    return response


def announce_report(repository, number, head, report, app_id, api, api_post=None):
    if not report['count'] and not report['workflowChanged']:
        return
    if app_id != codeql_findings.READY_APP_ID:
        raise authority.AuthorityError('Unexpected findings-ready App identity')
    record = codeql_findings.ready_record(repository, number, head, report)
    existing = codeql_findings.ready_checks(api, repository, number, head)
    if any(row[2] == record for row in existing):
        return
    if codeql_findings.artifact_snapshot(api, repository, report['run'], report['attempt'], head) != record['artifacts']:
        raise authority.AuthorityError('Reports changed before findings-ready publication')
    current = codeql_findings.latest_run(api, repository, head, 'pull_request')
    if (current['id'], current['run_attempt']) != (report['run'], report['attempt']):
        raise authority.AuthorityError('Analysis changed before findings-ready publication')
    pull = api(f'repos/{repository}/pulls/{number}')
    if pull.get('state') != 'open' or pull.get('head', {}).get('sha') != head:
        raise authority.AuthorityError('PR changed before findings-ready publication')
    body = {'name': codeql_findings.READY_CHECK, 'head_sha': head, 'status': 'completed', 'conclusion': 'neutral',
            'details_url': f'https://github.com/{repository}/actions/runs/{report["run"]}',
            'external_id': f'codeql-ready-v1:{report["run"]}:{report["attempt"]}:{report["digest"]}',
            'output': {'title': 'Authenticated findings ready for human review; no acceptance granted',
                       'summary': codeql_findings.review_hint(repository, head, report) +
                       '\n<!-- maestro-codeql-report-ready ' + codeql_findings.canonical(record).decode() + ' -->'}}
    if api_post is None:
        response = subprocess.run(['gh', 'api', '--method', 'POST', f'repos/{repository}/check-runs', '--input', '-'],
                                  input=json.dumps(body), text=True, capture_output=True, timeout=60)
        if response.returncode:
            raise authority.AuthorityError('Could not publish findings-ready check')
        response = json.loads(response.stdout)
    else:
        response = api_post(f'repos/{repository}/check-runs', body)
    if (not isinstance(response, dict) or response.get('app', {}).get('id') != app_id
            or type(response.get('id')) is not int or response['id'] <= 0
            or any(response.get(key) != body[key] for key in ('name', 'head_sha', 'status', 'conclusion', 'external_id'))):
        raise authority.AuthorityError('Findings-ready check was not posted by configured App')


def tree(api, repository, sha):
    value = api(f'repos/{repository}/git/trees/{sha}?recursive=1')
    if not isinstance(value, dict) or value.get('truncated') is not False or not isinstance(value.get('tree'), list):
        raise authority.AuthorityError('Cannot prove complete merge-group tree identity')
    entries = {}
    for item in value['tree']:
        if not isinstance(item, dict) or not isinstance(item.get('path'), str):
            raise authority.AuthorityError('Invalid tree response')
        if item['path'] in entries:
            raise authority.AuthorityError('Duplicate merge-group tree path')
        entries[item['path']] = (item.get('type'), item.get('mode'), item.get('sha'))
    return entries


def validate_proposal_packet(proposal):
    # Loaded only from the trusted main checkout, never from PR contents.
    from reconciliation import validate_proposal_packet as validate
    return validate(proposal)


@recovery_context.scoped('authority-check', reuse=False)
def check_pr(repository, number, expected_bot, target_sha=None, github=None, *, expected_head=None, report_ready=None):
    api = github or authority.github_api
    endpoint = f'repos/{repository}/pulls/{number}'
    pull = api(endpoint)
    if (not isinstance(pull, dict) or pull.get('number') != number or pull.get('state') != 'open'
            or pull.get('base', {}).get('ref') != 'main'
            or pull.get('base', {}).get('repo', {}).get('full_name') != repository
            or not authority.SHA.fullmatch(pull.get('head', {}).get('sha', ''))):
        raise authority.AuthorityError('PR is not an open main-targeting repository PR')
    head = pull['head']['sha']
    if expected_head is not None and head != expected_head:
        raise authority.AuthorityError('PR head changed before authority evaluation')
    target_sha = target_sha or head
    files = authority.collection(api, endpoint + '/files')
    if len(files) != pull.get('changed_files') or not files:
        raise authority.AuthorityError('Incomplete PR file inventory')
    paths = set()
    for item in files:
        if not isinstance(item, dict) or not isinstance(item.get('filename'), str):
            raise authority.AuthorityError('Invalid changed-file inventory')
        paths.add(item['filename'])
        if item.get('previous_filename'):
            paths.add(item['previous_filename'])
    sensitive = sorted(path for path in paths if governed(path))
    proposals = sorted(path for path in paths if PROPOSAL.fullmatch(path))
    recoveries = []
    # Read the reports once before requesting code approval, so the very first
    # blocked check can show the findings command for one combined review.
    findings_enabled = codeql_findings.enabled(api, repository, target_sha)
    findings = (codeql_findings.prepare(api, repository, target_sha,
                                      'pull_request' if target_sha == head else 'merge_group')
                if findings_enabled else None)
    if findings_enabled and target_sha == head and report_ready is not None:
        report_ready(number, head, findings)
    reviews_before = codeql_findings.review_snapshot(api, repository, number) if findings_enabled else None
    if sensitive:
        # Governance changes can be authored by humans. Their review is still
        # exact-head/current-maintainer; bot authorship applies only to proposals.
        try:
            authority.approval(api, repository, number, head, allow_sole_self_review=not proposals)
        except authority.HumanDecisionRequired as error:
            hint = codeql_findings.review_hint(repository, head, findings) if findings_enabled else ''
            raise authority.HumanDecisionRequired(str(error) + ('. ' + hint if hint else '')) from error
        for path in proposals:
            proposal = authority.document_at(api, repository, path, head)
            if authority.proposal_path(proposal) != path:
                raise authority.AuthorityError('Proposal filename does not match canonical document hash')
            authority.verify_proposal(proposal, number, repository, expected_bot,
                                      require_merged=False, github=api, allowed_paths=proposals)
            validate_proposal_packet(proposal)
            if 'recovery' in proposal['payload']:
                recoveries.append((path, proposal))
        if any(path.startswith('automation/decisions/') and not PROPOSAL.fullmatch(path) for path in paths):
            raise authority.AuthorityError('Decision ledger permits only immutable canonical proposal paths')
    if target_sha != head:
        queued, reviewed = tree(api, repository, target_sha), tree(api, repository, head)
        for path in sensitive:
            if queued.get(path) != reviewed.get(path):
                raise authority.AuthorityError('Merge-group governed content differs from approved PR head: ' + path)
        for path in proposals:
            if canonical_hash(authority.document_at(api, repository, path, target_sha)) != canonical_hash(authority.document_at(api, repository, path, head)):
                raise authority.AuthorityError('Merge-group proposal differs from exact approved PR head')
    if sensitive:
        # Packet/tree verification can take time. Never retain an earlier live
        # review or role decision across that work.
        authority.approval(api, repository, number, head, allow_sole_self_review=not proposals)
    if findings_enabled:
        findings = codeql_findings.enforce(api, repository, number, head, target_sha, report=findings)
    latest = api(endpoint)
    if latest.get('head', {}).get('sha') != head or latest.get('state') != 'open':
        raise authority.AuthorityError('PR changed while authority was being evaluated')
    for path, proposal in recoveries:
        if len(files) != 1 or files[0].get('filename') != path or files[0].get('status') != 'added':
            raise authority.AuthorityError('Recovery requires exactly one new immutable decision')
        # Recheck after the final human authorization, not just before packet
        # I/O. A queue tree may contain a concurrent decision not yet on main.
        from security_recovery import proposal as validate_recovery
        import reconciliation
        cfg = reconciliation.CHECK_CONFIG
        validate_recovery(cfg, proposal, verify_packets=False)
        if target_sha != head:
            snapshot = tree(api, repository, proposal['payload']['recovery']['mainRevision'])
            expected = {p: entry for p, entry in snapshot.items() if p.startswith('automation/decisions/') and entry[0] != 'tree'}
            expected[path] = tree(api, repository, head).get(path)
            queued = {p: entry for p, entry in tree(api, repository, target_sha).items()
                      if p.startswith('automation/decisions/') and entry[0] != 'tree'}
            if queued != expected:
                raise authority.AuthorityError('Recovery queue graph differs from exact reviewed snapshot')
        if main_revision(cfg) != proposal['payload']['recovery']['mainRevision']:
            raise authority.AuthorityError('Security recovery graph snapshot changed')
    reviews_after = codeql_findings.review_snapshot(api, repository, number) if findings_enabled else None
    if reviews_before != reviews_after:
        raise authority.AuthorityError('Reviews changed during findings authorization')
    return {'pullRequest': number, 'head': head, 'target': target_sha, 'reviewsSha256': reviews_after,
            'codeql': findings, 'governedPaths': sensitive, 'status': 'authorized' if sensitive else 'not-required'}



class ObsoleteQueueCollector(authority.AuthorityError):
    """Authenticated retired queue event; no authority check may be posted."""


def retired_queue_ref(run, repository, number, api):
    # A bare 404 is not proof: permission failures and incomplete metadata must
    # still block. Only a closed PR or one authenticated replacement establishes
    # retirement. This path never evaluates approval or publishes a check.
    pull = api(f'repos/{repository}/pulls/{number}')
    base = pull.get('base') if isinstance(pull, dict) else None
    if (not isinstance(pull, dict) or pull.get('number') != number
            or not isinstance(base, dict) or base.get('ref') != 'main'
            or not isinstance(base.get('repo'), dict) or base['repo'].get('full_name') != repository):
        raise authority.AuthorityError('Cannot authenticate retired queue PR')
    if pull.get('state') == 'closed':
        return 'queue-pr-closed'
    if pull.get('state') != 'open':
        raise authority.AuthorityError('Unknown retired queue PR state')
    refs = api(f'repos/{repository}/git/matching-refs/heads/gh-readonly-queue/main/pr-{number}-')
    if not isinstance(refs, list) or len(refs) > 1:
        raise authority.AuthorityError('Ambiguous replacement queue refs')
    if not refs:
        return None
    replacement = refs[0]
    if not isinstance(replacement, dict):
        raise authority.AuthorityError('Invalid replacement queue ref')
    ref, obj = replacement.get('ref'), replacement.get('object')
    match = QUEUE.fullmatch(ref.removeprefix('refs/heads/')) if isinstance(ref, str) and ref.startswith('refs/heads/') else None
    if (not match or int(match[1]) != number or not isinstance(obj, dict)
            or obj.get('type') != 'commit' or not isinstance(obj.get('sha'), str)
            or not authority.SHA.fullmatch(obj['sha'])):
        raise authority.AuthorityError('Invalid replacement queue identity')
    if ref == 'refs/heads/' + run['head_branch'] or obj['sha'] == run['head_sha']:
        raise authority.AuthorityError('Replacement queue conflicts with missing collector ref')
    return 'queue-ref-replaced'


def collector_targets(run, repository, github=None, *, collector_run_id=None):
    api = github or authority.github_api
    if isinstance(run, dict) and run.get('path') == codeql_findings.WORKFLOW:
        return codeql_targets(run, repository, api)
    if (not isinstance(run, dict) or run.get('path') != COLLECTOR
            or run.get('repository', {}).get('full_name') != repository
            or run.get('status') != 'completed' or run.get('conclusion') != 'success'
            or run.get('event') not in ('pull_request', 'pull_request_review', 'pull_request_review_comment', 'issue_comment', 'merge_group')
            or not authority.SHA.fullmatch(run.get('head_sha', ''))):
        raise authority.AuthorityError('Untrusted or incomplete decision-event collector run')
    if run['event'] == 'merge_group':
        match = QUEUE.fullmatch(run.get('head_branch', ''))
        if not match:
            raise authority.AuthorityError('Merge queue requires strict single-PR main queue identity')
        try:
            branch = api(f'repos/{repository}/git/ref/heads/{run["head_branch"]}')
        except authority.AuthorityAPIError as error:
            if error.http_status != 404:
                raise
            reason = retired_queue_ref(run, repository, int(match[1]), api)
            if reason:
                raise ObsoleteQueueCollector(reason) from error
            raise
        if branch.get('object', {}).get('sha') != run['head_sha']:
            raise authority.AuthorityError('Collector merge-group SHA is no longer the exact queue ref')
        return [(int(match[1]), run['head_sha'])]
    if run['event'] == 'issue_comment':
        # An all-skipped workflow can finish successfully. Ordinary issue
        # comments must not fan out into health reporting and retrigger it.
        if type(collector_run_id) is not int or collector_run_id < 1:
            raise authority.AuthorityError('Comment collector run identity required')
        jobs = api(f'repos/{repository}/actions/runs/{collector_run_id}/jobs?per_page=100')
        if (not isinstance(jobs, dict) or jobs.get('total_count') != 1
                or not isinstance(jobs.get('jobs'), list) or len(jobs['jobs']) != 1
                or jobs['jobs'][0].get('name') != 'collect'
                or jobs['jobs'][0].get('status') != 'completed'):
            raise authority.AuthorityError('Invalid comment collector job identity')
        if jobs['jobs'][0].get('conclusion') == 'skipped':
            return []
        if jobs['jobs'][0].get('conclusion') != 'success':
            raise authority.AuthorityError('Comment collector did not succeed')
    pulls = run.get('pull_requests', [])
    if not isinstance(pulls, list):
        raise authority.AuthorityError('Invalid collector PR metadata')
    if not pulls and run['event'] == 'pull_request_review':
        target = review_routing.review_target(api, repository, run, collector_run_id)
        if target is not None:
            return [(target, None)]
    if not pulls:
        # GitHub omits PR associations for review/comment workflow runs.
        # A comment is only a wakeup: resolve bounded live PRs, never its text.
        pulls = authority.collection(api, f'repos/{repository}/pulls?state=open&base=main')
    targets = []
    for pull in pulls:
        if not isinstance(pull, dict) or type(pull.get('number')) is not int or pull['number'] < 1:
            raise authority.AuthorityError('Invalid collector PR identity')
        live = api(f'repos/{repository}/pulls/{pull["number"]}')
        if live.get('state') == 'open' and live.get('base', {}).get('ref') == 'main':
            targets.append((pull['number'], None))
    return sorted(set(targets))


def codeql_targets(run, repository, api):
    if (run.get('repository', {}).get('full_name') != repository
            or run.get('status') not in ('in_progress', 'completed')
            or run.get('event') not in ('pull_request', 'merge_group')
            or not authority.SHA.fullmatch(run.get('head_sha', ''))):
        raise authority.AuthorityError('Untrusted CodeQL completion signal')
    if run['event'] == 'merge_group':
        # Reuse the existing strict, live single-PR queue identity proof.
        return collector_targets(dict(run, path=COLLECTOR, status='completed', conclusion='success'), repository, api)
    pulls = run.get('pull_requests')
    if not isinstance(pulls, list) or len(pulls) != 1:
        raise authority.AuthorityError('CodeQL PR identity is missing or ambiguous')
    number = pulls[0].get('number') if isinstance(pulls[0], dict) else None
    if type(number) is not int or number < 1:
        raise authority.AuthorityError('Invalid CodeQL PR identity')
    live = api(f'repos/{repository}/pulls/{number}')
    if live.get('state') != 'open' or live.get('head', {}).get('sha') != run['head_sha']:
        return []  # An obsolete completion must not overwrite the current head.
    return [(number, None)]


def with_live_queue_targets(targets, repository, api):
    """A review resumes both its PR and an already blocked live queue entry."""
    result = list(targets)
    for number, target in targets:
        if target is not None:
            continue
        refs = api(f'repos/{repository}/git/matching-refs/heads/gh-readonly-queue/main/pr-{number}-')
        if not isinstance(refs, list) or len(refs) > 1:
            raise authority.AuthorityError('Ambiguous live queue refs for review wakeup')
        for ref in refs:
            name = ref.get('ref', '') if isinstance(ref, dict) else ''
            match = QUEUE.fullmatch(name.removeprefix('refs/heads/'))
            obj = ref.get('object', {})
            if (not name.startswith('refs/heads/') or not match or int(match[1]) != number
                    or obj.get('type') != 'commit' or not authority.SHA.fullmatch(obj.get('sha', ''))):
                raise authority.AuthorityError('Invalid live queue review target')
            result.append((number, obj['sha']))
    return result


def run_checks(repository, run_id, expected_bot, app_id, github=None, api_post=None):
    authority.validate_context(repository, expected_bot)
    if type(run_id) is not int or run_id < 1 or type(app_id) is not int or app_id < 1:
        raise authority.AuthorityError('Invalid collector run or review App ID')
    api = github or authority.github_api
    run = api(f'repos/{repository}/actions/runs/{run_id}')
    try:
        targets = with_live_queue_targets(collector_targets(run, repository, api, collector_run_id=run_id),
                                          repository, api)
    except ObsoleteQueueCollector as error:
        return {'schema': 1, 'collectorRun': run_id, 'status': 'obsolete',
                'reason': str(error), 'checks': []}
    outcomes = []
    for number, target in targets:
        pull = api(f'repos/{repository}/pulls/{number}')
        sha = target or pull.get('head', {}).get('sha', '')
        if run.get('path') == codeql_findings.WORKFLOW:
            if not codeql_findings.enabled(api, repository, sha):
                continue  # Preparatory controller leaves legacy runs unchanged.
        receipt = None
        try:
            result = check_pr(repository, number, expected_bot, target, api,
                              expected_head=pull.get('head', {}).get('sha', ''),
                              report_ready=lambda number, head, report: announce_report(
                                  repository, number, head, report, app_id, api, api_post))
            sha = result['target']
            latest = api(f'repos/{repository}/pulls/{number}')
            if latest.get('head', {}).get('sha') != result['head'] or latest.get('state') != 'open':
                raise authority.AuthorityError('PR changed before authority check publication')
            summary = ('Eligible human approval verified for governed changes.' if result['status'] == 'authorized'
                       else 'This PR does not change governed security or delivery controls.')
            conclusion = 'success'
            report = result['codeql']
            if report is not None:
                summary += f' CodeQL findings: {report["count"]}; verified digest {report["digest"]}.'
                receipt = {key: report[key] for key in ('run', 'attempt', 'digest', 'artifacts')}
                receipt.update(schema=1, repository=repository, target=sha, head=result['head'],
                               pullRequest=number, reviewsSha256=result['reviewsSha256'])
                if 'acceptance' in report:
                    receipt.update(schema=2, acceptance=report['acceptance'])
        except codeql_findings.AnalysisPending as error:
            result = {'pullRequest': number, 'target': sha, 'status': 'analysis-pending', 'reason': str(error)}
            summary, conclusion = 'Waiting for current CodeQL scanner jobs; no authority granted.', None
        except authority.HumanDecisionRequired as error:
            result = {'pullRequest': number, 'target': sha, 'status': 'review-required', 'reason': str(error)}
            summary, conclusion = 'Maintainer decision required: ' + str(error), 'action_required'
        except (authority.AuthorityError, ValueError, KeyError, TypeError) as error:
            result = {'pullRequest': number, 'target': sha, 'status': 'verification-failed', 'reason': str(error)}
            summary, conclusion = 'Authority verification failed: ' + str(error), 'failure'
        workflow_run = os.environ.get('GITHUB_RUN_ID', '')
        details = (f'https://github.com/{repository}/actions/runs/{workflow_run}' if workflow_run.isdecimal()
                   else f'https://github.com/{repository}/pull/{number}/checks')
        post_check(repository, sha, conclusion, summary, app_id, api_post,
                   receipt=receipt, details_url=details, github=api)
        outcomes.append(result)
    return {'schema': 1, 'collectorRun': run_id, 'checks': outcomes}


def main():
    cli = parser(__doc__)
    cli.add_argument('--collector-run', type=int, required=True)
    args = cli.parse_args()
    cfg = config(args.config, live=True)
    # Packet validation runs only against this authenticated checked policy.
    import reconciliation
    reconciliation.CHECK_CONFIG = cfg
    emit(run_checks(cfg['repository'], args.collector_run, cfg['botLogin'], cfg['appId']), args.output)


if __name__ == '__main__':
    sys.exit(run(main))
