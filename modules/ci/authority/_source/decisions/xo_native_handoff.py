# SPDX-License-Identifier: Apache-2.0
"""Verify an XO handoff issued by the protected native publication workflow."""
import re

import common
import destinations
import publication_receipts
from decision_authority import document_at, document_blob
from security_decisions import canonical_hash, load_json


REPOSITORY = 'closure-labs/xo-nixpkg'
PREFIX = f'repos/{REPOSITORY}'
POLICY_PATH = 'ci/publication-policy.json'
REQUEST_PATH = '.github/release-request.json'
PUBLISHER = '.github/workflows/publish.yml'
QUALIFICATION = '.github/workflows/qualification.yml'
PROFILES = ['xo-latest', 'xo-stable', 'xo-rolling', 'libvhdi']
REQUEST_FIELDS = {'schema', 'approvalMode', 'repository', 'sourceRevision', 'qualificationRun',
                  'qualificationAttempt', 'purpose', 'environment', 'policyHash', 'productHash',
                  'scansHash', 'findingsHash', 'findingCounts', 'authorityClaim', 'product'}


def policy_at(api, revision):
    cfg = document_at(api, REPOSITORY, POLICY_PATH, revision)
    common.require(type(cfg.get('schema')) is int and cfg['schema'] == 1
                   and cfg.get('enabled') is True and cfg.get('approvalMode') == 'github-pr-v1'
                   and cfg.get('repository') == REPOSITORY and cfg.get('policyPath') == POLICY_PATH
                   and cfg.get('releaseRequestPath') == REQUEST_PATH and cfg.get('environment') == 'publication'
                   and cfg.get('publisherWorkflow') == PUBLISHER and cfg.get('producerWorkflows') == [QUALIFICATION]
                   and cfg.get('profiles') == PROFILES and cfg.get('rulesetId') == 21015412,
                   'Enabled XO native publication policy required')
    for key, maximum in (('maxEvidenceAgeHours', 48), ('maxDatabaseAgeHours', 168)):
        common.require(type(cfg.get(key)) is int and 0 < cfg[key] <= maximum, 'Invalid XO native freshness policy')
    binding = cfg.get('repositorySecretPolicy', {})
    common.require(isinstance(binding, dict) and set(binding) == {'policyId', 'policySha256'}
                   and isinstance(binding['policyId'], str) and re.fullmatch(r'[a-z][a-z0-9-]{0,127}', binding['policyId'])
                   and isinstance(binding['policySha256'], str) and common.HASH.fullmatch(binding['policySha256']),
                   'Invalid XO native secret policy binding')
    return cfg


def published_request(publication, api):
    common.require(isinstance(publication, dict) and set(publication) == {'runId', 'runAttempt'}
                   and all(type(value) is int and value > 0 for value in publication.values()),
                   'Exact XO publisher run and attempt required')
    run_id, attempt = publication['runId'], publication['runAttempt']
    endpoint = f'{PREFIX}/actions/runs/{run_id}/attempts/{attempt}'
    run = api(endpoint)
    revision = run.get('head_sha', '')
    common.require(run.get('id') == run_id and run.get('run_attempt') == attempt
                   and run.get('path') == PUBLISHER and run.get('head_branch') == 'main'
                   and run.get('event') in ('push', 'workflow_dispatch')
                   and run.get('status') == 'completed' and run.get('conclusion') == 'success'
                   and run.get('repository', {}).get('full_name') == REPOSITORY
                   and run.get('head_repository', {}).get('full_name') == REPOSITORY
                   and isinstance(revision, str) and common.SHA.fullmatch(revision),
                   'Untrusted or unsuccessful XO native publication')
    response = api(endpoint + '/jobs?per_page=100')
    jobs = response.get('jobs')
    common.require(isinstance(jobs, list) and type(response.get('total_count')) is int
                   and 0 < len(jobs) == response['total_count'] < 100, 'Incomplete XO publisher job list')
    for name in ('Validate the native-reviewed product', 'Publish reviewed immutable product'):
        matching = [job for job in jobs if job.get('name') == name]
        common.require(len(matching) == 1 and matching[0].get('head_sha') == revision
                       and matching[0].get('status') == 'completed' and matching[0].get('conclusion') == 'success',
                       'XO native publication lacks successful protected jobs')

    main = common.main_revision({'repository': REPOSITORY}, api)
    comparison = api(f'{PREFIX}/compare/{revision}...{main}?per_page=1')
    common.require(comparison.get('status') in ('ahead', 'identical')
                   and comparison.get('merge_base_commit', {}).get('sha') == revision,
                   'XO native publication is outside protected main ancestry')
    current = policy_at(api, main)
    historical = policy_at(api, revision)
    request = document_at(api, REPOSITORY, REQUEST_PATH, revision)
    common.require(set(request) == REQUEST_FIELDS and type(request.get('schema')) is int and request['schema'] == 1
                   and request.get('approvalMode') == historical['approvalMode']
                   and request.get('repository') == REPOSITORY and request.get('environment') == historical['environment']
                   and request.get('authorityClaim') is False and request.get('purpose') in ('release', 'rolling')
                   and isinstance(request.get('sourceRevision'), str) and common.SHA.fullmatch(request['sourceRevision'])
                   and all(type(request.get(key)) is int and request[key] > 0
                           for key in ('qualificationRun', 'qualificationAttempt')),
                   'Invalid protected XO release request')
    common.require(all(isinstance(request.get(key), str) and common.HASH.fullmatch(request[key])
                       for key in ('policyHash', 'productHash', 'scansHash', 'findingsHash'))
                   and request['policyHash'] == canonical_hash(historical)
                   and current['repositorySecretPolicy'] == historical['repositorySecretPolicy'],
                   'XO release request differs from accepted native policy')
    product, counts = request['product'], request['findingCounts']
    common.require(isinstance(product, dict) and product.get('repository') == REPOSITORY
                   and product.get('revision') == request['sourceRevision']
                   and product.get('repositorySecretPolicy') == current['repositorySecretPolicy']
                   and isinstance(product.get('products'), dict) and set(product['products']) == set(PROFILES)
                   and request['productHash'] == canonical_hash(product)
                   and isinstance(counts, dict) and set(counts) == set(PROFILES)
                   and all(type(value) is int and 0 <= value <= 1000000 for value in counts.values()),
                   'XO request lacks an exact qualified product and complete findings')
    cfg = dict(historical)
    for key in ('maxEvidenceAgeHours', 'maxDatabaseAgeHours'):
        cfg[key] = min(current[key], historical[key])
    return request, cfg, main


def publication_snapshot(product, policy, producer, api, *, release_tag=None):
    digest = canonical_hash(product)
    branch = f'automation/publication-{digest}'
    endpoint = f'{PREFIX}/git/ref/heads/{branch}'
    ref = api(endpoint)
    revision = ref.get('object', {}).get('sha', '')
    common.require(ref.get('ref') == f'refs/heads/{branch}' and ref.get('object', {}).get('type') == 'commit'
                   and isinstance(revision, str) and common.SHA.fullmatch(revision), 'Invalid XO publication journal ref')
    tree = api(f'{PREFIX}/git/trees/{revision}')
    entries = tree.get('tree', [])
    common.require(tree.get('truncated') is False and len(entries) == 1
                   and entries[0].get('path') == 'journal.json' and entries[0].get('type') == 'blob'
                   and entries[0].get('mode') == '100644', 'Invalid XO publication journal tree')
    entry = entries[0]
    journal = document_blob(api, REPOSITORY, entry.get('sha'), entry.get('size'))
    steps, receipts = journal.get('steps'), journal.get('receipts')
    common.require(type(journal.get('schema')) is int and journal['schema'] == 2 and journal.get('productHash') == digest
                   and isinstance(steps, list) and isinstance(receipts, dict)
                   and all(isinstance(step, dict) and isinstance(step.get('name'), str) for step in steps)
                   and len({step['name'] for step in steps}) == len(steps), 'Invalid XO publication journal')
    completed = {step['name']: step.get('identity') for step in steps if step.get('state') == 'complete'}
    handoff = {**policy['packet'], 'producer': producer}
    roots = {}
    for identity in [*product['products'].values(), *product.get('roots', {}).values()]:
        path, nar = identity['storePath'], destinations.nar_hash(identity['narHash'])
        common.require(path not in roots or roots[path] == nar, 'Conflicting published XO output identities')
        roots[path] = nar
    common.require(completed.get('handoff') == handoff and completed.get('cache') == {
        'products': product['products'], 'roots': product.get('roots', {})}, 'Incomplete or mismatched XO publication')
    expected_receipts = {'handoff': handoff, 'cache': roots}
    if release_tag is not None:
        released = {'tag': release_tag, 'revision': product['revision']}
        for name in ('project-tag', 'github-release'):
            common.require(completed.get(name) == released, 'XO publisher did not publish the selected project tag')
            expected_receipts[name] = released
    for name, expected in expected_receipts.items():
        receipt = publication_receipts.validate(receipts.get(name), digest, name)
        common.require(receipt['expected'] == expected, 'XO publication receipt differs from the qualified product')
    return endpoint, revision


def verify(directory, policy, api, *, release_tag=None):
    request, cfg, main = published_request(policy['publication'], api)
    source, profile = policy['revision'], policy['channel']
    common.require(policy.get('repository') == REPOSITORY and request['sourceRevision'] == source
                   and profile in PROFILES[:3], 'XO publication differs from exact appliance input')
    scan = common.scans(directory / 'scans.json', cfg, api)
    producer = scan['producer']
    common.require(set(scan['profiles']) == set(PROFILES) and request['scansHash'] == canonical_hash(scan)
                   and producer['runId'] == request['qualificationRun']
                   and producer['runAttempt'] == request['qualificationAttempt'],
                   'XO evidence differs from the exact reviewed qualification')
    product = common.product(directory / 'product.json', cfg, scan, api,
                             repository_secret_policy=cfg['repositorySecretPolicy'])
    expected = {key: policy[key] for key in ('storePath', 'narHash')}
    common.require(product == request['product'] and product['products'][profile] == expected,
                   'XO product differs from independently resolved appliance output')
    path = directory / f'handoff-{profile}.json'
    handoff = load_json(path)
    common.require(handoff == {'schema': 1, 'repository': REPOSITORY, 'revision': source,
                              'channel': profile, 'product': product, 'scans': scan},
                   'XO handoff differs from authenticated qualification documents')
    producer_revision = producer.get('revision', source)
    common.attest_product(path, cfg, producer_revision)
    producer_identity = dict(producer, repository=REPOSITORY, revision=producer_revision, sourceRevision=source)
    endpoint, revision = publication_snapshot(product, policy, producer_identity, api, release_tag=release_tag)
    common.require(common.main_revision({'repository': REPOSITORY}, api) == main
                   and api(endpoint).get('object', {}).get('sha') == revision, 'XO publication changed during verification')
    return {'schema': 1, 'status': 'verified', 'product': expected, 'handoffHash': canonical_hash(handoff)}
