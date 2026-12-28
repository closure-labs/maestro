#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Restore attested candidate bytes for qualification, independently of human admission."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import copy_context
import hashlib
import importlib.util
import json
import os
import re
from pathlib import Path
import stat
import sys
import subprocess
import tempfile
import time

sys.path.insert(0, os.environ.get('MAESTRO_DECISION_CORE', str((Path(__file__).parent / '../../../ci/authority/_source/decisions'))))
import common
import distribution_paths

# Match graph equivalence: cold immutable-flake evaluation can exceed the
# generic subprocess budget. This changes no authentication or copy deadline.
EVALUATION_TIMEOUT = 900


def expected_paths(root):
    flake_ref = f'path:{root}'
    if os.environ.get('GITHUB_ACTIONS') == 'true' and (root / '.git').exists():
        revision = os.environ['GITHUB_SHA']
        common.require(common.command(['git', '-C', str(root), 'rev-parse', 'HEAD']).strip() == revision,
                       'Qualification checkout differs from immutable candidate')
        flake_ref = f'git+file:{root}?shallow=1&rev={revision}' 
    plan = common.load_json(root / 'modules/ci/graph/_lib/plans.json')['publish']['targets']
    paths, manifest = distribution_paths.evaluate(
        flake_ref, plan, lambda args: common.command(args, timeout=EVALUATION_TIMEOUT))
    # Historical coverage excludes installer origins. Derive both sets from
    # the same evaluation without changing the distinct admission checks.
    historical = set(paths.values())
    return historical | set(manifest['roots'].values()), historical


def cache_roots(paths):
    """Use configured trusted substituters only; never evaluate or build."""
    paths = sorted(paths)
    common.require(paths and all(isinstance(p, str) and re.fullmatch(r'/nix/store/[a-z0-9]{32}-[^/\s]+', p)
                   and not p.endswith('.drv') for p in paths), 'Only exact output paths may be substituted')
    command = ['nix-store', '--realise', '--option', 'max-jobs', '0', '--option', 'builders', '',
               '--option', 'fallback', 'false', '--option', 'require-sigs', 'true']
    config = os.environ.get('MAESTRO_QUALIFICATION_CACHE_CONFIG')
    if config:
        # Packaged from the same flake-file nixConfig accepted by ordinary
        # build commands. Do not duplicate a cache/key list in Python or CI.
        with open(config, 'rb') as stream:
            raw = stream.read(65537)
        common.require(len(raw) <= 65536, 'Oversized qualification cache configuration')
        cfg = json.loads(raw)
        common.require(isinstance(cfg, dict) and set(cfg) == {'substituters', 'keys'}
                       and all(isinstance(cfg[k], list) and cfg[k]
                               and all(isinstance(s, str) and s and not any(c.isspace() for c in s)
                                       for s in cfg[k]) for k in ('substituters', 'keys')),
                       'Invalid packaged qualification cache configuration')
        command += ['--option', 'extra-substituters', ' '.join(cfg['substituters']),
                    '--option', 'extra-trusted-public-keys', ' '.join(cfg['keys'])]
    try:
        # nix-store may exit zero even when only a subset can be substituted.
        # A known miss needs the original producer transport anyway. This
        # diagnostic can only decline an optional fetch, never approve roots.
        with tempfile.TemporaryFile() as messages:
            probe = common.operations.run([*command, '--dry-run', *paths], timeout=15,
                                          stdout=subprocess.DEVNULL, stderr=messages)
            if probe.returncode:
                return False
            messages.seek(0)
            if any(line.strip() == b"don't know how to build these paths:" for line in messages):
                print('Cache probe found unavailable paths. Loading authenticated producer transport.', file=sys.stderr)
                return False
        fetched = common.operations.run([*command, *paths], timeout=120, stdout=subprocess.DEVNULL)
        return fetched.returncode == 0 and all(Path(p).exists() for p in paths)
    except (OSError, subprocess.SubprocessError):
        # Only this optional availability attempt falls back. Authenticated
        # evidence and final NAR checks are outside this handler and must fail.
        return False


def fetch_transport(evidence, scans, download=None):
    """Fetch the same exact producer transport lazily after cache availability."""
    if download is None:
        path = Path(os.environ.get('MAESTRO_DECISION_DOWNLOAD_SOURCE',
                                  str(Path(common.__file__).parent.parent / 'decision-download.py')))
        spec = importlib.util.spec_from_file_location('qualification_download', path)
        download = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(download)
    producer = scans['producer']
    common.require(type(producer.get('runId')) is int and producer['runId'] > 0
                   and type(producer.get('runAttempt')) is int and producer['runAttempt'] > 0,
                   'Typed exact qualification producer required')
    run = download.api(f"actions/runs/{producer['runId']}")
    common.require(download.trusted(run) and run.get('id') == producer['runId']
                   and run.get('run_attempt') == producer['runAttempt']
                   and run.get('head_sha') == scans['revision']
                   and run.get('path', '').split('@')[0] == producer.get('workflow') == '.github/workflows/ci.yml',
                   'Lazy transport producer changed')
    inventory = download.api(f"actions/runs/{producer['runId']}/artifacts?per_page=100")
    common.require(type(inventory.get('total_count')) is int
                   and inventory['total_count'] == len(inventory['artifacts']) <= 100,
                   'Incomplete lazy transport artifact inventory')
    download.distribution_transport(Path(evidence), scans, run, inventory, qualification=True)


def prefetch_database(command, work):
    """The optional update owns neither a GitHub credential nor a workflow file."""
    env = {key: os.environ[key] for key in (
        'RUNNER_TEMP', 'GITHUB_ACTIONS', 'GITHUB_REPOSITORY', 'GITHUB_JOB', 'GITHUB_RUN_ID',
        'GITHUB_RUN_ATTEMPT', 'GITHUB_SHA', 'SSL_CERT_FILE', 'NIX_SSL_CERT_FILE') if key in os.environ}
    receipt = Path(work) / 'handoff'
    env.update(PATH=os.defpath, HOME=work, GITHUB_ENV=str(receipt))
    started = time.monotonic()
    try:
        common.operations.run([command], env=env, cwd=work, timeout=240, check=True,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        with os.fdopen(os.open(receipt, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 127:
                return None
            hint = stream.read(128)
        if re.fullmatch(rb'MAESTRO_GRYPE_HANDOFF=[a-f0-9]{32}:[a-f0-9]{64}\n', hint):
            return hint
    except (OSError, subprocess.SubprocessError):
        pass  # The scan still requires a live, valid database.
    finally:
        print(f'Qualification database preparation took {time.monotonic()-started:.3f}s', file=sys.stderr)
    return None


@contextmanager
def prepare_scan():
    command = os.environ.get('MAESTRO_GRYPE_PREFETCH')
    if not (command and os.environ.get('GITHUB_ACTIONS') == 'true'
            and os.environ.get('GITHUB_JOB') == 'qualification'
            and os.environ.get('QUALIFICATION_CACHE_FIRST') == 'true'
            and os.environ.get('RUNNER_TEMP') and os.environ.get('GITHUB_ENV')):
        yield
        return
    with tempfile.TemporaryDirectory(dir=os.environ['RUNNER_TEMP']) as work, \
            ThreadPoolExecutor(max_workers=1) as pool, common.operations.cancellation_scope() as stop:
        worker = pool.submit(copy_context().run, prefetch_database, command, work)
        try:
            yield
            waiting = time.monotonic()
            hint = worker.result()
        finally:
            stop.set()
        # Only a successful authenticated restore can forward this single hint.
        if hint:
            with open(os.environ['GITHUB_ENV'], 'ab') as target:
                target.write(hint)
            print(f'Qualification waited {time.monotonic()-waiting:.3f}s for Grype', file=sys.stderr)
        else:
            print('No database handoff. The scan will fetch its own database.', file=sys.stderr)


def restore(cfg, evidence, inventory, paths, transfer, source_sha=None, legacy_paths=None,
            *, substitute=None, ensure_transport=None):
    # These checks authenticate protected-main producer provenance and native
    # technical health, not risk acceptance. Expired observations can restore
    # their original bytes so a fresh native scan can be produced.
    evidence, inventory = Path(evidence), Path(inventory)
    started = time.monotonic()
    scans = common.scans(evidence / 'scans.json', cfg, allow_expired=True)
    product = common.product(evidence / 'product.json', cfg, scans)
    if source_sha is not None:
        common.require(product['revision'] == source_sha, 'Qualification source differs from exact candidate')
    identities = {value['storePath']: {'storePath': value['storePath'], 'narHash': value['narHash']}
                  for value in [*product['products'].values(), *product.get('roots', {}).values()]}
    current = set(identities) == set(paths)
    historical = legacy_paths is not None and set(identities) == set(legacy_paths)
    common.require(current or historical, 'Candidate roots differ from current evaluated qualification outputs')
    sbom = inventory / 'maestro-system.cdx.json'
    common.require(sbom.is_file() and not sbom.is_symlink(), 'Regular native inventory required')
    with sbom.open('rb') as stream:
        actual = hashlib.file_digest(stream, 'sha256').hexdigest()
    native = scans['profiles']['maestro']
    common.require(native['evidence']['inventory']['sha256'] == actual,
                   'Qualification inventory differs from authenticated native producer bytes')
    properties = {p['name']: p['value'] for p in common.load_json(sbom)['properties']}
    import json
    subjects = json.loads(properties['maestro:inventoryRoots'])
    bound = {value['storePath']: value for value in subjects}
    common.require(len(bound) == len(subjects) and bound == identities,
                   'Native inventory roots differ from authenticated product')
    print(f'Qualification evidence verification took {time.monotonic()-started:.3f}s', file=sys.stderr)
    origin = 'local-store'
    if all(Path(path).exists() for path in identities):
        transfer.verify_roots(list(identities.values()))
    elif substitute is not None and substitute(set(identities)):
        origin = 'configured-substituters'
        # A successful subprocess is never NAR authority. Mismatch must not
        # fall back and disappear into a fresh scan.
        transfer.verify_roots(list(identities.values()))
    else:
        origin = 'producer-artifact'
        if ensure_transport is not None:
            ensure_transport(evidence, scans)
        transfer.restore(evidence, scans['transport'], list(identities.values()))
    return {'schema': 1, 'status': 'restored-for-native-qualification',
            'revision': product['revision'], 'roots': sorted(identities),
            'transportSource': origin,
            'coverage': 'current' if current else 'historical-only'}


def main():
    root = Path(os.environ.get('MAESTRO_SYSTEM_ROOT', '.')).resolve()
    cfg = common.config(root / 'modules/ci/authority/_source/decision-policy.json')
    spec = importlib.util.spec_from_file_location('distribution_cache', os.environ['MAESTRO_DISTRIBUTION_CACHE_SOURCE'])
    transfer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(transfer)
    with prepare_scan():
        started = time.monotonic()
        current, historical = expected_paths(root)
        print(f'Qualification output evaluation took {time.monotonic()-started:.3f}s', file=sys.stderr)
        cache_first = os.environ.get('QUALIFICATION_CACHE_FIRST') == 'true'
        result = restore(cfg, Path(os.environ.get('QUALIFICATION_EVIDENCE', 'qualified-distribution')),
                         Path(os.environ.get('SECURITY_INVENTORY', 'candidate')), current, transfer,
                         os.environ.get('QUALIFICATION_SOURCE_SHA'), historical,
                         substitute=cache_roots if cache_first else None,
                         ensure_transport=fetch_transport if cache_first else None)
    common.emit(result)


if __name__ == '__main__':
    sys.exit(common.run(main))
