#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Read-only official release integrity; never current health or risk admission."""
from contextlib import contextmanager
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import resource
import shutil
import subprocess
import sys
import tempfile
import importlib.util
import zipfile


def module(name, variable, fallback):
    spec = importlib.util.spec_from_file_location(name, os.environ.get(variable, Path(__file__).parent / fallback))
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


publication = module('public_probe_publication', 'MAESTRO_NATIVE_PUBLICATION_SOURCE', 'native-publication.py')
native = publication.native
require = native.require
locator = module('public_probe_locator', 'MAESTRO_NATIVE_RELEASE_TARGET_SOURCE', 'native-release-target.py')
refresh = module('public_probe_refresh', 'MAESTRO_NATIVE_REFRESH_SOURCE', 'native-refresh.py')
BUDGET_SECONDS = 3000
MAX_ISO = 32 * 1024**3
MAX_DOCUMENT = 64 * 1024**2
PUBLICATION_JOBS = {
    '.github/workflows/release.yml': ('Stage attest and publish exact reviewed native release',
                                    'maestro-native-release-result', 'native-release-result.json'),
    '.github/workflows/publication.yml': ('native_publish', 'maestro-native-consumer-{run}-{attempt}',
                                        'native-publication-result.json'),
}


@contextmanager
def probe_stage(name):
    try:
        yield
    except Exception as error:
        if not hasattr(error, 'public_probe_stage'):
            error.public_probe_stage = name
        raise


def completed_publication(loader, api=native.api):
    """Resolve one protected publication attempt as a hint for independent verification."""
    run = os.environ.get('NATIVE_PROBE_PUBLISH_RUN', '')
    attempt = os.environ.get('NATIVE_PROBE_PUBLISH_ATTEMPT', '')
    sha = os.environ.get('NATIVE_PROBE_PUBLISH_SHA', '')
    require(os.environ.get('GITHUB_REPOSITORY') == native.REPO and os.environ.get('GITHUB_REF') == 'refs/heads/main'
            and os.environ.get('GITHUB_EVENT_NAME') == 'workflow_run'
            and re.fullmatch(r'[1-9][0-9]{0,19}', run) and re.fullmatch(r'[1-9][0-9]{0,9}', attempt)
            and re.fullmatch(r'[0-9a-f]{40}', sha), 'Exact publication producer required')
    run, attempt = int(run), int(attempt)
    prefix = f'actions/runs/{run}/attempts/{attempt}'
    source = api(prefix)
    path = source.get('path', '').split('@')[0]
    require(path in PUBLICATION_JOBS and source.get('id') == run and source.get('run_attempt') == attempt
            and source.get('head_sha') == sha and source.get('head_branch') == 'main'
            and source.get('event') == 'workflow_dispatch' and source.get('status') == 'completed'
            and source.get('conclusion') == 'success'
            and all((source.get(key) or {}).get('full_name') == native.REPO
                    for key in ('repository', 'head_repository')), 'Untrusted publication completion')
    job_name, artifact, filename = PUBLICATION_JOBS[path]
    rows = api(prefix + '/jobs?per_page=30')
    jobs = rows['jobs']
    matches = [job for job in jobs if job['name'] == job_name]
    require(len(jobs) == rows['total_count'] <= 30 and len(matches) == 1
            and matches[0].get('run_attempt') == attempt and matches[0].get('status') == 'completed',
            'Incomplete publication job inventory')
    if matches[0].get('conclusion') == 'skipped':
        return None
    require(matches[0].get('conclusion') == 'success', 'Unsuccessful publication job')
    with tempfile.TemporaryDirectory(prefix='maestro-publication-result-') as temp:
        root = Path(temp)
        row = loader.select(run, sha, artifact.format(run=run, attempt=attempt))
        loader.download(row, root, {filename: filename}, [0], 2 * 1024**2)
        result = native.load_json(root / filename)
    require(api(f'actions/runs/{run}').get('run_attempt') == attempt, 'Publication reran during selection')
    require(re.fullmatch(r'[0-9a-f]{64}', result.get('productHash', '')), 'Bounded publication product required')
    if path.endswith('/release.yml'):
        require(result.get('status') == 'published' and result.get('policyRevision') == sha
                and result.get('isoBytesVerified') is True and re.fullmatch(r'v[0-9]+\.[0-9]+\.[0-9]+', result.get('tag', '')),
                'Exact published release result required')
    else:
        require(result.get('status') == 'verified' and result.get('downloadedBytesVerified') is True
                and result.get('signaturesVerified') is True, 'Verified cache publication result required')
    return result


def select(policy, api=native.api, tag=None):
    require(os.environ.get('GITHUB_REPOSITORY') == native.REPO
        and os.environ.get('GITHUB_REF') == 'refs/heads/main'
        and os.environ.get('GITHUB_EVENT_NAME') in ('schedule', 'workflow_dispatch', 'workflow_run')
        and isinstance(policy, str) and re.fullmatch(r'[0-9a-f]{40}', policy),
        'Protected official public probe required')
    if tag is not None:
        return locator.fetch(tag, None, policy, discover_signer=True)
    latest = api('releases/latest')
    require(type(latest.get('id')) is int and latest['id'] > 0 and latest.get('draft') is False
        and latest.get('prerelease') is False, 'Stable official release required')
    target = locator.fetch(latest.get('tag_name'), None, policy, discover_signer=True)
    require(target['releaseId'] == latest['id'], 'Official release changed during selection')
    return target


def current(target, policy, api=native.api, *, exact=False):
    if not exact:
        refresh.official_current(target, api=api)
    require(locator.fetch(target['tag'], target['publicationRevision'], policy) == target,
            'Official signed release changed during consumer verification')


def download(row, path, execute=native.operations.run):
    size = row['size']
    def cap():
        resource.setrlimit(resource.RLIMIT_FSIZE, (size, size))
    with path.open('xb') as out, tempfile.TemporaryFile() as err:
        execute(['gh', 'api', '--method', 'GET', '-H', 'Accept: application/octet-stream',
            f'repos/{native.REPO}/releases/assets/{row["id"]}'], stdout=out, stderr=err,
            check=True, timeout=600, preexec_fn=cap)
        require(out.tell() == size and err.tell() <= MAX_DOCUMENT, 'Public asset transfer differs from bound')
    require('sha256:' + native.file_hash(path) == row['digest'], 'Public asset bytes differ from signed inventory')


def assets(bundle, target, root, api=native.api, transfer=download, verify=native.response):
    records = target['assets']
    base = 'maestro-' + target['tag']
    filename = base + '.iso'
    parts = sorted(name for name in records if name.startswith(filename + '.part-'))
    extras = {filename + '.sha256'} | {base + '.' + kind + '.json.gz' + suffix
        for kind in ('spdx', 'cdx') for suffix in ('', '.sha256')}
    require(0 < len(parts) <= 18 and parts == [filename + '.part-' + f'{i:02d}' for i in range(1, len(parts) + 1)]
        and set(records) == set(parts) | extras, 'Exact supported public asset layout required')
    total = sum(records[name]['size'] for name in parts)
    require(0 < total <= MAX_ISO and all(0 < records[n]['size'] <= MAX_DOCUMENT for n in extras)
        and all(records[n]['size'] > 0 for n in parts), 'Public release exceeds consumer bounds')
    require(shutil.disk_usage(root).free >= total + max(records[n]['size'] for n in parts) + 256 * 1024**2,
        'Insufficient disposable consumer disk headroom')
    release = api('releases/tags/' + target['tag'])
    rows = release.get('assets', [])
    require(release.get('id') == target['releaseId'] and len(rows) == len(records) + 1
        and len({r.get('name') for r in rows}) == len(rows), 'Public inventory changed before download')
    remote = {r['name']: r for r in rows}
    require(set(remote) == set(records) | {'native-release-staging.json'}, 'Unexpected public receipt asset')
    for name, record in records.items():
        row = remote.get(name, {})
        require(type(row.get('id')) is int and row['id'] > 0 and row.get('state') == 'uploaded'
            and type(row.get('size')) is int and row['size'] == record['size']
            and row.get('digest') == 'sha256:' + record['sha256'], 'Public asset descriptor changed')
    iso = root / filename
    with iso.open('xb') as output:
        for name in parts:
            path = root / name
            transfer(remote[name], path)
            with path.open('rb') as source:
                shutil.copyfileobj(source, output, 1024**2)
            path.unlink()
    require(iso.stat().st_size == total and native.file_hash(iso) == target['isoSha256'],
        'Public ISO differs from authenticated boot/inventory')
    for name in sorted(extras):
        transfer(remote[name], root / name)
    require((root / (filename + '.sha256')).read_bytes() == (target['isoSha256'] + '  ' + filename + '\n').encode(),
        'Public ISO checksum differs')
    for kind in ('spdx', 'cdx'):
        name = base + '.' + kind + '.json.gz'
        path = root / name
        require((root / (name + '.sha256')).read_bytes() == (records[name]['sha256'] + '  ' + name + '\n').encode(),
            'Public SBOM checksum differs')
        original = bundle['directory'] / ('maestro-system.' + kind + '.json')
        remaining = original.stat().st_size
        digest = hashlib.sha256()
        with gzip.open(path, 'rb') as stream:
            while remaining:
                block = stream.read(min(1024**2, remaining))
                require(block, 'Public SBOM truncated')
                remaining -= len(block)
                digest.update(block)
            require(not stream.read(1), 'Public SBOM exceeds authenticated inventory')
        require(digest.hexdigest() == native.file_hash(original), 'Public SBOM differs from authenticated inventory')
    spdx = native.load_json(bundle['directory'] / 'maestro-system.spdx.json')
    with probe_stage('final-iso-attestations'):
        for predicate in ('https://slsa.dev/provenance/v1', 'https://spdx.dev/Document/v2.3'):
            # gh's full JSON repeats the SPDX document inside the encoded
            # bundle and the decoded statement. Keep only matching statements
            # from its cryptographically verified results, deduplicated.
            projection = (
                '[.[].verificationResult.statement | select(.predicateType == '
                + json.dumps(predicate) + ' and any(.subject[]; .name == ' + json.dumps(filename)
                + ' and .digest.sha256 == ' + json.dumps(target['isoSha256']) + '))] | unique'
            )
            proof = verify('attestation', 'verify', str(iso), '--repo', native.REPO,
                '--signer-workflow', native.REPO + '/.github/workflows/release.yml', '--source-ref', 'refs/heads/main',
                '--source-digest', target['publicationRevision'], '--signer-digest', target['publicationRevision'],
                '--deny-self-hosted-runners', '--predicate-type', predicate, '--format', 'json', '--jq', projection,
                max_response=MAX_DOCUMENT + native.MAX_RESPONSE)
            require(isinstance(proof, list) and any(
                statement.get('predicateType') == predicate and any(
                    s.get('name') == filename and s.get('digest', {}).get('sha256') == target['isoSha256']
                    for s in statement.get('subject', []))
                and (predicate != 'https://spdx.dev/Document/v2.3' or statement.get('predicate') == spdx)
                for statement in proof), 'Exact final-name ISO provenance/SPDX required')
    iso.unlink()
    return dict(isoBytesVerified=True, releaseAssetsVerified=True, finalNameAttestationsVerified=True)


def run():
    policy = os.environ.get('GITHUB_SHA')
    loader = module('public_probe_stage', 'MAESTRO_NATIVE_STAGE_SOURCE', 'native-stage.py')
    published = None
    if os.environ.get('GITHUB_EVENT_NAME') == 'workflow_run':
        with probe_stage('publication-result'):
            published = completed_publication(loader)
        if published is None:
            publication.emit(dict(status='publication-skipped', authorization=False, publicationReady=False))
            return
    exact_tag = published.get('tag') if published else None
    with probe_stage('release-receipt'):
        target = select(policy, tag=exact_tag)
        if exact_tag is not None:
            digests = {name: row['sha256'] for name, row in target['assets'].items()}
            digests[locator.NAME] = target['receiptSha256']
            require(published['productHash'] == native.common.canonical_hash(
                dict(repository=native.REPO, revision=target['revision'], assets=digests)),
                'Publication result differs from exact signed public release')
    reader = module('public_probe_reader', 'MAESTRO_NATIVE_CONSUMER_SOURCE', '../../../release/consumer/_source/consumer-probe.py')
    with tempfile.TemporaryDirectory(prefix='maestro-public-probe-', dir=os.environ.get('RUNNER_TEMP')) as temp:
        root = Path(temp)
        directory = root / 'original'
        payload = root / 'public'
        payload.mkdir()
        with probe_stage('retained-evidence'):
            origin = loader.stage_refresh(directory, target['runId'], target['runAttempt'], target['revision'], None, discover_origin=True)
        with probe_stage('original-inventory'), native.verified_inventory(
                directory, target['runId'], target['runAttempt'], target['revision'],
                Path(os.environ['MAESTRO_NATIVE_PREPARE_POLICY']), origin, policy_revision=policy) as bundle:
            refresh.official_binding(bundle, target)
            if published and exact_tag is None and published['productHash'] != native.common.canonical_hash(bundle['product']):
                publication.emit(dict(status='cache-product-is-not-current-release', authorization=False, publicationReady=False))
                return
            with probe_stage('public-assets'):
                result = assets(bundle, target, payload)
            with probe_stage('cold-public-cache'):
                result.update(reader.probe(bundle['product'], publication.CACHE, publication.KEY))
            with probe_stage('release-readback'):
                current(target, policy, exact=exact_tag is not None)
    result.update(status='verified-public-release-integrity', authorization=False, publicationReady=False,
        findingsAccepted=False, currentHealthVerified=False, inventoryVerified=True, narBytesVerified=True,
        tag=target['tag'], sourceRevision=target['revision'], sourceRun=target['runId'], sourceAttempt=target['runAttempt'])
    publication.emit(result)


def main():
    with native.operations.budget(BUDGET_SECONDS):
        run()


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, EOFError, subprocess.SubprocessError, MemoryError, RecursionError, zipfile.BadZipFile) as error:
        publication.emit(dict(status='blocked', authorization=False, publicationReady=False,
            findingsAccepted=False, currentHealthVerified=False, error=type(error).__name__,
            probeStage=getattr(error, 'public_probe_stage', 'setup'),
            **native.failure_context(error)), error=True)
        sys.exit(2)
