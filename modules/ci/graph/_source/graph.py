#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Validate derivation graphs and bind conservative native job decisions."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess

from bindings import digest, require

SCHEMA = 1
SHA = re.compile(r'[a-f0-9]{40}')
DRV = re.compile(r'/nix/store/[a-z0-9]{32}-[^/\s]+\.drv')
OUT = re.compile(r'/nix/store/[a-z0-9]{32}-[^/\s]+')
PHASES = {'validation', 'media', 'evidence', 'publish'}
PRODUCT_POLICIES = {'authority', 'authorityVerifier', 'boot', 'bootCommand', 'bootVerifier',
                    'qualificationInputs', 'scan', 'scanner', 'verifier'}
PIN_ONLY_WORKFLOWS = {'.github/workflows/codeql.yml', '.github/workflows/update-flake-lock.yml',
                      '.github/workflows/update-xo-input.yml'}
ACTION_PIN = re.compile(rb'^([ \t]*(?:-[ \t]+)?uses:[ \t]+[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+)'
                        rb'@[a-f0-9]{40}(?:[ \t]+# v[0-9][^ \t\r\n]*)?(?=[ \t]*\r?$)', re.MULTILINE)
# Only these control-plane files may differ without qualifying the appliance.
# The workflow, startup, source, and verifier machinery for this proof is outside that scope.
REPOSITORY_ONLY_PATHS = PIN_ONLY_WORKFLOWS | {
    '.github/workflows/open-staged-pr.yml',
    'AGENTS.md',
    'CHANGELOG.md',
    'README.md',
    'modules/ci/checks/contracts.nix',
    'modules/features/development/_lib/commands.nix',
    'modules/features/development/_lib/tasks.nix',
    'modules/features/development/_source/open-staged-pr.py',
    'modules/features/development/_source/open-staged-pr.sh',
    'modules/features/development/_tests/test_open_staged_pr.py',
}
REPOSITORY_ONLY_ROUTE = {'schema_version': 4, 'publish_required': False, 'retained_evidence': None,
                         'qualification': {'required': False, 'mode': 'skip',
                                           'artifact_run_id': None, 'media_run_id': None, 'evidence_run_id': None,
                                           'media_input': None, 'evidence_input': None}}


def validate(graph):
    require(isinstance(graph, dict) and type(graph.get('schemaVersion')) is int
            and graph['schemaVersion'] == SCHEMA, 'Unknown graph version')
    require(graph.get('system') == 'x86_64-linux'
            and ((graph.get('mode') == 'shadow' and graph.get('gatingEnabled') is False)
                 or (graph.get('mode') == 'active' and graph.get('gatingEnabled') is True)),
            'Unknown or conflicting graph scheduling mode')
    targets = graph.get('targets')
    require(isinstance(targets, dict) and targets, 'Missing graph targets')
    attributes, ordered = set(), []
    for key, target in targets.items():
        require(isinstance(target, dict) and target.get('id') == key, 'Invalid target identity')
        require(isinstance(target.get('owner'), str) and re.fullmatch(r'(features|ci|release)/[a-z0-9/-]+', target['owner']), 'Missing feature owner')
        require(target.get('attribute') not in attributes, 'Duplicate output ownership')
        attributes.add(target['attribute'])
        require(isinstance(target.get('derivation'), str) and DRV.fullmatch(target['derivation']), 'Missing derivation identity')
        require(isinstance(target.get('outputs'), dict) and target['outputs']
                and all(isinstance(v, str) and OUT.fullmatch(v) for v in target['outputs'].values()), 'Missing output identity')
        require(isinstance(target.get('phases'), list) and target['phases']
                and set(target['phases']) <= PHASES and len(set(target['phases'])) == len(target['phases']), 'Unknown obligation')
        require(isinstance(target.get('requirements'), list) and target['requirements']
                and set(target['requirements']) <= {'deterministic', 'verified-boot', 'producer-binding'}, 'Unknown validation requirements')
        # Schema-one historical graphs omit this additive inspection field.
        # Current exports read the effective derivation flags, not directory hints.
        if 'cachePolicy' in target:
            cache = target['cachePolicy']
            require(isinstance(cache, dict)
                    and all(type(cache.get(key)) is bool for key in ('allowSubstitutes', 'preferLocalBuild')),
                    'Invalid derivation cache policy')
            require(not ('validation' in target['phases'] and 'deterministic' in target['requirements'])
                    or cache['allowSubstitutes'], 'Deterministic validation must allow approved cache substitution')
        require(isinstance(target.get('dependencies'), list) and len(set(target['dependencies'])) == len(target['dependencies'])
                and all(v in targets for v in target['dependencies']), 'Unmapped dependency')
    visiting, visited = set(), set()

    def visit(key):
        require(key not in visiting, 'Graph cycle')
        if key in visited:
            return
        visiting.add(key)
        for dep in targets[key]['dependencies']:
            visit(dep)
        visiting.remove(key)
        visited.add(key)
        ordered.append(key)
    for key in sorted(targets):
        visit(key)
    require(sum('validation' in t['phases'] for t in targets.values()) == 20, 'All twenty audit obligations are required')
    return ordered


def plan(candidate, base, revision, base_revision, changed_inputs=None, force=False, fork=False):
    require(bool(SHA.fullmatch(revision)), 'Immutable candidate revision required')
    reasons, changed, equal, policies = [], [], [], []
    try:
        validate(candidate)
        require(bool(base_revision and SHA.fullmatch(base_revision)), 'Immutable base unavailable')
        require(base is not None, 'base-graph-unavailable')
        validate(base)
        require(set(candidate['targets']) == set(base['targets']), 'Target set changed')
        policies = sorted(key for key in set(candidate.get('policy', {})) | set(base.get('policy', {}))
                          if candidate.get('policy', {}).get(key) != base.get('policy', {}).get(key))
        for key, target in candidate['targets'].items():
            prior = base['targets'][key]
            (equal if (target['derivation'], target['outputs'], target['requirements']) ==
             (prior['derivation'], prior['outputs'], prior['requirements']) else changed).append(key)
        if changed_inputs is None or any(not path.startswith(('modules/', 'host/', 'docs/', '.github/'))
                                        and path not in {'flake.nix', 'flake.lock', 'devenv.nix', 'devenv.lock', 'devenv.yaml',
                                                         '.tack/default.nix', '.tack/pins.toml',
                                                         '.tack/pins.lock.json', '.tack/.gitignore', '.tack/LICENSE',
                                                         'secretspec.toml', 'README.md', 'CHANGELOG.md', 'AGENTS.md', 'VERSION', 'LICENSE', '.gitignore'}
                                        for path in changed_inputs):
            reasons.append('unmapped-inputs')
    except (ValueError, KeyError, TypeError) as error:
        reasons.append(str(error))
    if force:
        reasons.append('force-build')
    if fork:
        reasons.append('fork-restrictions')
    # This comparison alone grants no evidence reuse or permission to skip work.
    active = isinstance(candidate, dict) and candidate.get('mode') == 'active' and candidate.get('gatingEnabled') is True
    return {'schemaVersion': SCHEMA, 'mode': 'active' if active else 'shadow', 'gatingEnabled': active,
            'candidateRevision': revision, 'baseRevision': base_revision,
            'candidateGraphSha256': digest(candidate), 'baseGraphSha256': digest(base),
            'completeValidationRequired': True, 'fallbackReasons': reasons,
            'changedInputs': changed_inputs, 'changedDerivations': sorted(changed),
            'equalDerivations': sorted(equal), 'changedPolicies': policies, 'evidenceReuseAuthorized': False}


def product_graph(graph):
    require(set(graph) == {'schemaVersion', 'mode', 'gatingEnabled', 'system', 'targets', 'transport',
                           'policy', 'aspectIncludes'} and graph['mode'] == 'active',
            'Repository-only requires a current active graph')
    policy = graph['policy']
    transport = graph['transport']
    aspects = graph['aspectIncludes']
    require(isinstance(policy, dict) and set(policy) == PRODUCT_POLICIES
            and all(isinstance(value, str) and value for value in policy.values()),
            'Missing product qualification policy')
    require(isinstance(transport, dict) and set(transport) == {'appliance', 'installer', 'inventory'}
            and all(isinstance(roots, list) and roots and all(isinstance(root, dict) and root for root in roots)
                    for roots in transport.values()), 'Missing product transport bindings')
    require(isinstance(aspects, dict) and set(aspects) == {'maestro'} and isinstance(aspects['maestro'], list)
            and aspects['maestro'] and all(isinstance(aspect, str) and aspect for aspect in aspects['maestro']),
            'Missing appliance aspects')
    targets = {key: target for key, target in graph['targets'].items() if set(target['phases']) != {'validation'}}
    require(targets and all(target['phases'] for target in targets.values())
            and {phase for target in targets.values() for phase in target['phases']} >= {'media', 'evidence', 'publish'},
            'Missing product target obligations')
    return {'targets': targets, 'transport': transport, 'policy': policy, 'aspectIncludes': aspects}


def checkout_context(revision, base_revision):
    repository = os.environ.get('GITHUB_REPOSITORY')
    event_name = os.environ.get('GITHUB_EVENT_NAME')
    event_path = os.environ.get('GITHUB_EVENT_PATH')
    require(SHA.fullmatch(revision or '') and SHA.fullmatch(base_revision or '')
            and repository and event_path and event_name in ('pull_request', 'merge_group')
            and revision == os.environ.get('GITHUB_SHA') and revision != base_revision,
            'Repository-only requires the current PR or merge-group revision')
    require(os.environ.get('FORCE_BUILD') != 'true' and os.environ.get('FORCE_ARTIFACT') != 'true',
            'Forced product qualification cannot be skipped')
    event = json.loads(Path(event_path).read_text())
    require(event['repository']['full_name'] == repository, 'Event repository differs')

    def git(*args, text=True):
        return subprocess.run(['git', *args], cwd=os.environ.get('MAESTRO_SYSTEM_ROOT'),
                              check=True, capture_output=True, text=text, timeout=20).stdout

    require(git('rev-parse', 'HEAD').strip() == revision, 'Checkout differs from repository-only candidate')
    git('merge-base', '--is-ancestor', base_revision, revision)
    if event_name == 'pull_request':
        pr = event['pull_request']
        require(pr['base']['ref'] == 'main' and pr['base']['sha'] == base_revision
                and pr['base']['repo']['full_name'] == repository and pr['head']['repo']['full_name'] == repository
                and isinstance(pr['head']['sha'], str) and SHA.fullmatch(pr['head']['sha']),
                'Repository-only requires a same-repository PR to main')
        require(git('show', '-s', '--format=%P', revision).split() == [base_revision, pr['head']['sha']],
                'Checkout is not the merge of the event PR head and base')
    else:
        group = event['merge_group']
        require(group['base_ref'] == 'refs/heads/main' and group['base_sha'] == base_revision
                and group['head_sha'] == revision and group['head_ref'].startswith('refs/heads/gh-readonly-queue/main/'),
                'Repository-only requires the exact main merge group')
    paths = git('diff', '--no-ext-diff', '--no-renames', '--name-only', base_revision, revision, '--').splitlines()
    for path in PIN_ONLY_WORKFLOWS.intersection(paths):
        before, after = [git('show', f'{commit}:{path}', text=False) for commit in (base_revision, revision)]
        require(all(git('ls-tree', commit, '--', path).startswith('100644 blob ') for commit in (base_revision, revision))
                and ACTION_PIN.sub(rb'\1@<pin>', before) == ACTION_PIN.sub(rb'\1@<pin>', after),
                'Only Action pins may change in protected workflows')
    return event_name, repository, paths


def repository_only_candidate(revision, base_revision):
    event, repository, paths = checkout_context(revision, base_revision)
    require(paths and all(path in REPOSITORY_ONLY_PATHS or (path.startswith('docs/') and path.endswith('.md'))
                          for path in paths), 'Changed paths are outside the repository-only scope')
    return event, repository, paths


def deferred_route(revision, base_revision):
    # Deliberately not a valid qualification plan. Only graph planning can
    # replace this marker with a verified repository-only route.
    return {'deferQualification': True, 'candidateRevision': revision, 'baseRevision': base_revision}


def repository_only_proof(candidate, base, value):
    require(not value['fallbackReasons'], 'Graph comparison requires full qualification')
    candidate_product, base_product = product_graph(candidate), product_graph(base)
    product_digest = digest(candidate_product)
    require(product_digest == digest(base_product), 'Product graph differs')
    event, repository, paths = repository_only_candidate(value['candidateRevision'], value['baseRevision'])
    require(paths == value['changedInputs'], 'Repository-only inputs differ from the checkout')
    return {'kind': 'graph-equivalent-repository-only', 'event': event, 'repository': repository,
            'candidateRevision': value['candidateRevision'], 'baseRevision': value['baseRevision'],
            'candidateGraphSha256': value['candidateGraphSha256'], 'baseGraphSha256': value['baseGraphSha256'],
            'productGraphSha256': product_digest, 'changedInputsSha256': digest(paths)}


def verify_repository_only(directory):
    def read(name):
        path = directory / name
        require(path.is_file() and not path.is_symlink(), 'Missing or invalid repository-only artifact: ' + name)
        return path.read_text()

    actual = json.loads(read('plan.json'))
    route = json.loads(read('route.json'))
    require(digest(route) == digest(REPOSITORY_ONLY_ROUTE), 'Repository-only route grants product authority')
    candidate = json.loads(read('candidate.json'))
    base = json.loads(read('base.json'))
    paths = read('changed-inputs.txt').splitlines()
    expected = plan(candidate, base, actual['candidateRevision'], actual['baseRevision'], paths)
    proof = repository_only_proof(candidate, base, expected)
    expected = routing_plan(expected, route, repository_only=proof)
    expected['evaluatedDerivationsSha256'] = digest(json.loads(read('derivations.json')))
    require(digest(actual) == digest(expected), 'Repository-only proof or plan differs from the evaluated graphs')


def job_decisions(route):
    if not isinstance(route, dict) or route.get('schema_version') != 4:
        return {'schemaVersion': 1, 'routeKnown': False,
                'jobs': {name: {'requirement': 'complete-validation'} for name in
                         ['repository', 'appliance', 'installer', 'boot', 'inventory', 'scan', 'verify', 'signing', 'verdict']}}
    mode = route['qualification']['mode']
    require(mode in {'skip', 'reuse', 'refresh-evidence', 'qualify-media', 'qualify-media-reuse-evidence'}, 'Unknown route mode')
    qualified = route['qualification']['required']
    require(type(qualified) is bool and qualified == (mode != 'skip'), 'Conflicting route obligations')
    return {'schemaVersion': 1, 'routeKnown': True, 'routePlanSha256': digest(route),
            'jobs': {
                'repository': {'requirement': 'all-twenty-obligations'},
                'appliance': {'required': mode not in ('skip', 'reuse'), 'unless': 'authenticated-retained-evidence'},
                'installer': {'required': mode in ('qualify-media', 'qualify-media-reuse-evidence'), 'unless': 'authenticated-retained-evidence'},
                'boot': {'required': qualified, 'requirement': 'executed-or-authenticated-retained', 'unless': 'authenticated-retained-evidence'},
                'inventory': {'required': qualified, 'unless': 'authenticated-retained-evidence'},
                'scan': {'required': qualified, 'requirement': 'current-databases-and-policy', 'unless': 'authenticated-retained-evidence'},
                'verify': {'required': qualified, 'requirement': 'complete-bound-evidence'},
                'signing': {'required': qualified, 'when': 'protected-main-producer-after-validation'},
                'verdict': {'required': True, 'requirement': 'every-applicable-obligation'},
            }}


def routing_plan(value, route, validate_only=False, regenerated=False, fallback_reasons=(), repository_only=None):
    # A repository-only proof leaves the full audit required and grants no evidence authority.
    value['decisions'] = job_decisions(route)
    value['repositoryOnly'] = repository_only
    if not value['decisions']['routeKnown']:
        value['fallbackReasons'].append('legacy-or-missing-route')
    elif route['qualification']['mode'] == 'skip' and not (validate_only or repository_only):
        value['fallbackReasons'].append('unjustified-validation-only-route')
    if (value['gatingEnabled'] and value['decisions']['routeKnown']
            and route.get('retained_evidence') is not None):
        value['fallbackReasons'].append('legacy-retained-evidence-lacks-graph-binding')
    for reason in fallback_reasons:
        if reason not in value['fallbackReasons']:
            value['fallbackReasons'].append(reason)
    explicit_skip = (validate_only and value['decisions']['routeKnown']
                     and route['qualification']['mode'] == 'skip'
                     and not {'force-build', 'fork-restrictions'} & set(value['fallbackReasons']))
    value['completeQualificationRequired'] = value['gatingEnabled'] and bool(value['fallbackReasons']) and not explicit_skip
    value['routeRegenerated'] = regenerated
    return value


def ownership(graph):
    validate(graph)
    lines = ['<!-- Generated by maestro-ci-graph; do not edit. -->',
             '| Feature | Output | CI obligations |', '| --- | --- | --- |']
    for _, target in sorted(graph['targets'].items(), key=lambda row: (row[1]['owner'], row[1]['attribute'])):
        lines.append(f"| `{target['owner']}` | `{target['attribute']}` | {', '.join(target['phases'])} |")
    return '\n'.join(lines) + '\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('candidate', type=Path, nargs='?')
    parser.add_argument('--base', type=Path)
    parser.add_argument('--revision')
    parser.add_argument('--base-revision')
    parser.add_argument('--changed-inputs', type=Path)
    parser.add_argument('--force', action='store_true')
    parser.add_argument('--fork', action='store_true')
    parser.add_argument('--ownership', action='store_true')
    parser.add_argument('--route-plan', type=Path)
    parser.add_argument('--derivations', type=Path)
    parser.add_argument('--validate-only', action='store_true')
    parser.add_argument('--allow-repository-only', action='store_true')
    parser.add_argument('--probe-repository-only', action='store_true')
    parser.add_argument('--probe-discovery', action='store_true')
    parser.add_argument('--verify-repository-only', type=Path)
    parser.add_argument('--route-regenerated', action='store_true')
    parser.add_argument('--routing-fallback-reason', action='append', default=[])
    args = parser.parse_args()
    if args.probe_repository_only:
        try:
            repository_only_candidate(args.revision, args.base_revision)
        except (AttributeError, KeyError, OSError, TypeError, ValueError, subprocess.SubprocessError):
            return 1
        print(json.dumps(deferred_route(args.revision, args.base_revision), separators=(',', ':')))
        return 0
    if args.verify_repository_only is not None:
        try:
            verify_repository_only(args.verify_repository_only)
        except (AttributeError, KeyError, OSError, TypeError, ValueError, subprocess.SubprocessError) as error:
            parser.exit(1, f'Repository-only verification failed: {error}\n')
        return
    if args.candidate is None:
        parser.error('candidate is required')
    candidate = json.loads(args.candidate.read_text())
    if args.ownership:
        print(ownership(candidate), end='')
    elif args.revision:
        base = json.loads(args.base.read_text()) if args.base and args.base.is_file() else None
        inputs = args.changed_inputs.read_text().splitlines() if args.changed_inputs else None
        value = plan(candidate, base, args.revision, args.base_revision, inputs, args.force, args.fork)
        if args.probe_discovery:
            # A route can add fallback reasons. It cannot clear a comparison
            # failure on an active graph outside explicit validation-only CI.
            print('fresh' if value['gatingEnabled'] and value['fallbackReasons']
                  and not args.validate_only else 'discover')
            return
        route = json.loads(args.route_plan.read_text()) if args.route_plan else None
        if isinstance(route, dict) and 'resolveAfterGraph' in route:
            parser.exit(1, 'Native qualification has not been resolved.\n')
        repository_only = None
        deferred = (isinstance(route, dict) and route.get('deferQualification') is True
                    and route == deferred_route(args.revision, args.base_revision))
        if isinstance(route, dict) and 'deferQualification' in route and not deferred:
            parser.exit(1, 'Deferred qualification marker does not match the checkout.\n')
        if (args.allow_repository_only and not args.route_regenerated and args.route_plan
                and args.derivations and isinstance(route, dict)
                and (deferred or (route.get('schema_version') == 4
                                  and route.get('qualification', {}).get('required') is True
                                  and route.get('publish_required') is False))):
            try:
                repository_only = repository_only_proof(candidate, base, value)
            except (AttributeError, KeyError, OSError, TypeError, ValueError, subprocess.SubprocessError):
                pass
            if repository_only is not None:
                route = REPOSITORY_ONLY_ROUTE
                args.route_plan.write_text(json.dumps(route) + '\n')
        value = routing_plan(value, route, args.validate_only, args.route_regenerated, args.routing_fallback_reason,
                             repository_only)
        value['evaluatedDerivationsSha256'] = digest(json.loads(args.derivations.read_text())) if args.derivations else None
        print(json.dumps(value, sort_keys=True, indent=2))
    else:
        validate(candidate)
        print(json.dumps({'schemaVersion': SCHEMA, 'graphSha256': digest(candidate), 'targets': len(candidate['targets'])}))


if __name__ == '__main__':
    raise SystemExit(main())
