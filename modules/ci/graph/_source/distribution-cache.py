#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Transport authenticated exact Nix closures between jobs without a public cache."""
import argparse
from contextlib import closing, ExitStack
import os
import sys
import time
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import tarfile
import tempfile
import select
import shutil
import stat
import threading

sys.path.insert(0, os.environ.get('MAESTRO_DECISION_CORE', str((Path(__file__).parent / '../../authority/_source/decisions'))))
import operations
import destinations

PART_BYTES = 1_800_000_000
MAX_BYTES = 32 * 1024**3
MAX_MEMBERS = 100_000
READ_BLOCK = 128 * 1024
PART = re.compile(r'distribution-cache\.tar\.part-[0-9]{3}')
NAR = re.compile(r'sha256-[A-Za-z0-9+/]{43}=')
STORE = re.compile(r'/nix/store/[a-z0-9]{32}-[^/\s]+')


def require(value, message):
    if not value:
        raise ValueError(message)


def digest(path):
    with Path(path).open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


def identities(roots):
    require(isinstance(roots, list) and roots, 'Exact distribution roots are required')
    result = {}
    for root in roots:
        require(isinstance(root, dict) and set(root) == {'storePath', 'narHash'}
                and isinstance(root['storePath'], str) and STORE.fullmatch(root['storePath'])
                and isinstance(root['narHash'], str) and NAR.fullmatch(root['narHash']), 'Invalid distribution root identity')
        require(root['storePath'] not in result or result[root['storePath']] == root['narHash'], 'Conflicting distribution root identities')
        result[root['storePath']] = root['narHash']
    return result


def command(args, timeout=1800, *, receipt_directory=None):
    if args[:2] == ['nix', 'copy']:
        return copy_stream(args, timeout, receipt_directory)
    return operations.run(args, capture_output=True, check=True, timeout=timeout).stdout


def copy_stream(args, timeout, receipt_directory):
    """Stream copy stderr; retain only its bounded tail if supervision fails."""
    tail = bytearray()
    stopped = threading.Event()
    read_fd, write_fd = os.pipe()
    started = time.monotonic()

    def disk():
        try:
            usage = shutil.disk_usage(tempfile.gettempdir())
            return {'totalBytes': usage.total, 'freeBytes': usage.free}
        except OSError:
            return None

    before = disk()

    def drain():
        deadline = None
        try:
            while True:
                if stopped.is_set() and deadline is None:
                    deadline = time.monotonic() + 1
                if deadline is not None and time.monotonic() >= deadline:
                    return
                if not select.select([read_fd], [], [], .05)[0]:
                    if stopped.is_set():
                        return
                    continue
                block = os.read(read_fd, 8192)
                if not block:
                    return
                tail.extend(block)
                del tail[:-8192]
                try:
                    view = memoryview(block)
                    while view:
                        view = view[os.write(2, view):]
                except OSError:
                    pass  # A closed log sink must not stop draining the child.
        finally:
            os.close(read_fd)

    reader = threading.Thread(target=drain, daemon=True)
    reader.start()
    failure = None
    try:
        operations.run(args, stdout=subprocess.DEVNULL, stderr=write_fd,
                       check=True, timeout=timeout)
        return b''
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        failure = error
        raise
    finally:
        os.close(write_fd)
        stopped.set()
        reader.join(1.1)
        if failure is not None and receipt_directory is not None:
            receipt = {'schemaVersion': 1, 'operation': 'nix-copy',
                       'direction': 'export' if '--to' in args else 'restore',
                       'exitCode': getattr(failure, 'returncode', None),
                       'timedOut': isinstance(failure, subprocess.TimeoutExpired),
                       'elapsedSeconds': round(time.monotonic() - started, 3),
                       'stderrTail': bytes(tail).decode('utf-8', errors='replace'),
                       'stderrTailLimitBytes': 8192, 'streamComplete': not reader.is_alive(),
                       'temporaryDiskBefore': before, 'temporaryDiskAfter': disk()}
            try:
                path = Path(receipt_directory) / ('copy-' + receipt['direction'] + '.failure.json')
                path.write_text(json.dumps(receipt, sort_keys=True) + '\n')
            except OSError:
                print('Could not retain copy failure receipt; original failure preserved.', file=sys.stderr)


def verify_roots(roots):
    expected = identities(roots)
    records = json.loads(command(['nix', 'path-info', '--json', *sorted(expected)]))
    if isinstance(records, list):
        require(len({record['path'] for record in records}) == len(records), 'Duplicate imported root metadata')
        records = {record['path']: record for record in records}
    require(isinstance(records, dict) and set(records) == set(expected), 'Imported roots differ from exact requested identities')
    require(all(records[path].get('narHash') == nar_hash for path, nar_hash in expected.items()), 'Distribution NAR identity mismatch')


def safe_name(name):
    require(isinstance(name, str) and name and len(name) <= 512 and not name.startswith('/')
            and re.fullmatch(r'[A-Za-z0-9_./+-]+', name)
            and all(part not in ('', '.', '..') for part in name.split('/'))
            and str(PurePosixPath(name)) == name, 'Unsafe cache archive member')
    return name


class _PartWriter:
    """Hash the deterministic tar stream and split it without a staging archive."""
    def __init__(self, directory, rollback):
        self.directory = directory
        self.rollback = rollback
        self.parts = {}
        self.target = None
        self.archive_hash = hashlib.sha256()
        self.size = 0

    def tell(self):
        return self.size

    def close_part(self):
        if self.target is not None:
            self.target.close()
            self.parts[self.name] = {'sha256': self.part_hash.hexdigest(), 'size': self.written}
            self.target = None

    def write(self, data):
        # Include PAX headers, end markers and record padding in the byte budget.
        require(self.size + len(data) <= MAX_BYTES, 'Distribution archive exceeds 32 GiB transport budget')
        self.archive_hash.update(data)
        view = memoryview(data)
        while view:
            if self.target is None:
                index = len(self.parts)
                require(index < 1000, 'Too many distribution transport parts')
                self.name = f'distribution-cache.tar.part-{index:03d}'
                path = self.directory / self.name
                self.target = path.open('xb')
                self.rollback.callback(path.unlink, missing_ok=True)
                self.rollback.callback(self.target.close)
                self.part_hash = hashlib.sha256()
                self.written = 0
            block = view[:PART_BYTES - self.written]
            require(self.target.write(block) == len(block), 'Short distribution part write')
            self.part_hash.update(block)
            self.written += len(block)
            self.size += len(block)
            view = view[len(block):]
            if self.written == PART_BYTES:
                self.close_part()
        return len(data)


def pack(cache, archive):
    count, total = 0, 0
    with tarfile.open(fileobj=archive, mode='w', format=tarfile.PAX_FORMAT, copybufsize=1024 * 1024) as output:
        for path in sorted(Path(cache).rglob('*')):
            require(not path.is_symlink() and (path.is_dir() or path.is_file()), 'Cache transport permits regular files and directories only')
            name = safe_name(path.relative_to(cache).as_posix())
            count += 1
            require(count <= MAX_MEMBERS, 'Cache has too many members')
            info = tarfile.TarInfo(name)
            info.uid = info.gid = info.mtime = 0
            info.uname = info.gname = ''
            if path.is_dir():
                info.type, info.mode = tarfile.DIRTYPE, 0o755
                output.addfile(info)
            else:
                info.size, info.mode = path.stat().st_size, 0o644
                total += info.size
                require(total <= MAX_BYTES, 'Distribution closure exceeds 32 GiB transport budget')
                with path.open('rb') as handle:
                    output.addfile(info, handle)


def export(directory, roots):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    require(not any(path.name.startswith('distribution-cache.tar.part-') for path in directory.iterdir()), 'Refusing to overwrite an existing immutable distribution transport')
    expected = identities(roots)
    verify_roots(roots)
    with ExitStack() as rollback:
        archive = _PartWriter(directory, rollback)
        with tempfile.TemporaryDirectory() as temporary:
            cache = Path(temporary) / 'cache'
            # Explicit fast compression avoids XZ's expensive default for transient
            # multi-GiB CI transports. NAR identity is independent of compression.
            command(['nix', 'copy', '--to', cache.as_uri() + '?compression=zstd&compression-level=3', *sorted(expected)], receipt_directory=directory)
            require(cache.is_dir() and (cache / 'nix-cache-info').is_file(), 'Nix did not export a valid binary cache')
            pack(cache, archive)
            archive.close_part()
        manifest = {'schema': 1, 'parts': archive.parts, 'archiveSha256': archive.archive_hash.hexdigest(),
                    'archiveSize': archive.size}
        rollback.pop_all()
        return manifest


def _blocks(path, size):
    # Re-open only regular files, including on the second pass. Never follow
    # a replacement symlink or block on a FIFO substituted after inventory.
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_size == size, 'Invalid distribution part')
        while size:
            length = min(size, READ_BLOCK)
            chunk = stream.read(length)
            require(len(chunk) == length, 'Truncated distribution part')
            size -= length
            yield chunk
        require(not stream.read(1), 'Extended distribution part')


def validate_manifest(directory, manifest):
    return _validate_manifest(directory, manifest, None)


def _validate_manifest(directory, manifest, checkpoints):
    require(isinstance(manifest, dict) and set(manifest) == {'schema', 'parts', 'archiveSha256', 'archiveSize'}
            and type(manifest['schema']) is int and manifest['schema'] == 1
            and isinstance(manifest['parts'], dict) and manifest['parts']
            and type(manifest['archiveSize']) is int and 0 < manifest['archiveSize'] <= MAX_BYTES
            and isinstance(manifest['archiveSha256'], str) and re.fullmatch(r'[a-f0-9]{64}', manifest['archiveSha256']), 'Invalid authenticated transport manifest')
    parts = sorted(manifest['parts'])
    require(parts == [f'distribution-cache.tar.part-{index:03d}' for index in range(len(parts))]
            and len(parts) <= 1000, 'Incomplete distribution transport part sequence')
    actual = {p.name for p in directory.iterdir() if p.name.startswith('distribution-cache.tar.part-')}
    require(actual == set(parts), 'Missing or unexpected distribution transport parts')
    total = 0
    archive = hashlib.sha256()
    for name in parts:
        record = manifest['parts'][name]
        path = directory / name
        require(PART.fullmatch(name) and isinstance(record, dict) and set(record) == {'sha256', 'size'}
                and type(record['size']) is int and 0 < record['size'] <= PART_BYTES
                and isinstance(record['sha256'], str) and re.fullmatch(r'[a-f0-9]{64}', record['sha256'])
                and not path.is_symlink() and path.is_file() and path.stat().st_size == record['size'],
                'Distribution transport part integrity mismatch')
        total += record['size']
        require(total <= manifest['archiveSize'], 'Transport exceeds declared archive size')
        part = hashlib.sha256()
        for chunk in _blocks(path, record['size']):
            part.update(chunk)
            if checkpoints is not None:
                archive.update(chunk)
                checkpoints.append(archive.digest())
        require(part.hexdigest() == record['sha256'], 'Distribution transport part integrity mismatch')
    require(total == manifest['archiveSize'], 'Transport part sizes differ from archive size')
    if checkpoints is not None:
        require(archive.hexdigest() == manifest['archiveSha256'], 'Reassembled distribution archive integrity mismatch')
    return parts


def _verified_blocks(directory, manifest, parts, checkpoints):
    # Prefix digests are in-memory snapshots of the authenticated archive.
    # Recheck each prefix before tarfile sees even a header from that block.
    archive = hashlib.sha256()
    index = 0
    for name in parts:
        for chunk in _blocks(directory / name, manifest['parts'][name]['size']):
            archive.update(chunk)
            require(index < len(checkpoints) and archive.digest() == checkpoints[index],
                    'Distribution transport changed after authentication')
            index += 1
            yield chunk
    require(index == len(checkpoints), 'Incomplete distribution archive')


class _ArchiveReader:
    """Expose verified chunks to the forward-only tar reader."""
    def __init__(self, chunks):
        self.chunks = chunks
        self.pending = b''

    def read(self, size):
        if not self.pending:
            self.pending = next(self.chunks, b'')
        result, self.pending = self.pending[:size], self.pending[size:]
        return result


def unpack(archive, cache):
    seen, total = set(), 0
    with tarfile.open(fileobj=archive, mode='r|', bufsize=READ_BLOCK) as source:
        for member in source:
            name = safe_name(member.name)
            require(name not in seen and len(seen) < MAX_MEMBERS and (member.isfile() or member.isdir())
                    and not member.linkname, 'Duplicate or nonregular cache archive member')
            seen.add(name)
            total += member.size
            require(0 <= member.size <= MAX_BYTES and total <= MAX_BYTES, 'Expanded cache exceeds transport budget')
            path = cache / name
            if member.isdir():
                path.mkdir(parents=True, exist_ok=True)
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            with source.extractfile(member) as data, path.open('xb') as target:
                remaining = member.size
                while remaining:
                    block = data.read(min(1024 * 1024, remaining))
                    require(block, 'Truncated cache archive member')
                    target.write(block)
                    remaining -= len(block)
    require((cache / 'nix-cache-info').is_file(), 'Transport lacks binary cache metadata')


def restore(directory, manifest, roots, recursive_verify=True, closure_metadata=None):
    """Caller MUST authenticate scans/product/manifest before calling this function."""
    directory = Path(directory)
    expected = identities(roots)
    checkpoints = []
    started = time.monotonic()
    parts = _validate_manifest(directory, manifest, checkpoints)
    authenticated = time.monotonic()
    with tempfile.TemporaryDirectory() as temporary:
        cache = Path(temporary) / 'cache'
        cache.mkdir()
        with closing(_verified_blocks(directory, manifest, parts, checkpoints)) as chunks:
            unpack(_ArchiveReader(chunks), cache)
            # The tar end marker can precede archive padding or whole parts.
            for _ in chunks:
                pass
        unpacked = time.monotonic()
        with operations.budget(600):
            retained = None
            if closure_metadata is not None:
                retained = destinations.closure_identities(json.loads(command([
                    'nix', 'path-info', '--json', '--recursive', '--store', cache.as_uri(), *sorted(expected)], timeout=30)), expected)
            copying = time.monotonic()
            command(['nix', 'copy', '--from', cache.as_uri(), '--no-check-sigs', *sorted(expected)], receipt_directory=directory)
            copied = time.monotonic()
            verify_roots(roots)
            checked = time.monotonic()
            if recursive_verify:
                command(['nix', 'store', 'verify', '--no-trust', '--recursive', *sorted(expected)])
            verified = time.monotonic()
            if retained is not None:
                require(recursive_verify, 'Publication repair requires recursive byte verification')
                local = destinations.closure_identities(json.loads(command([
                    'nix', 'path-info', '--json', '--recursive', *sorted(expected)], timeout=30)), expected)
                require(local == retained, 'Imported closure differs from authenticated retained identities')
                Path(closure_metadata).write_text(json.dumps({path: {'narHash': digest}
                    for path, digest in retained.items()}, sort_keys=True) + '\n')
    print('Distribution restore timing ' + json.dumps({
        'archiveBytes': manifest['archiveSize'], 'parts': len(parts), 'roots': len(expected),
        'authenticateSeconds': round(authenticated - started, 3), 'unpackSeconds': round(unpacked - authenticated, 3),
        'copySeconds': round(copied - copying, 3), 'rootsSeconds': round(checked - copied, 3),
        'recursiveVerifySeconds': round(verified - checked, 3) if recursive_verify else None,
    }), file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--export', dest='exporting', action='store_true')
    action.add_argument('--restore', dest='restoring', action='store_true')
    parser.add_argument('--directory', type=Path, required=True)
    parser.add_argument('--roots', type=Path, required=True)
    parser.add_argument('--manifest', type=Path, required=True)
    args = parser.parse_args()
    roots = json.loads(args.roots.read_text())
    if args.exporting:
        args.manifest.write_text(json.dumps(export(args.directory, roots), sort_keys=True, indent=2) + '\n')
    else:
        restore(args.directory, json.loads(args.manifest.read_text()), roots)


if __name__ == '__main__':
    main()
