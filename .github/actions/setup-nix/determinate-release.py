# SPDX-License-Identifier: Apache-2.0
"""Read reviewed pins offline. Only the input updater resolves upstream releases."""

import json
from pathlib import Path
import re
import sys
from urllib.request import Request, urlopen


NUMBER = r'(?:0|[1-9][0-9]*)'
VERSION = rf'{NUMBER}\.{NUMBER}\.{NUMBER}'
REV = r'[0-9a-f]{40}'
UUID = r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}'
DAEMONS = {'aarch64-darwin': 'macOS', 'aarch64-linux': 'aarch64-linux', 'x86_64-linux': 'x86_64-linux'}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def pinned(node, kind):
    locked = node['locked']
    require(locked['type'] == kind and re.fullmatch(r'sha256-[A-Za-z0-9+/]{43}=', locked['narHash']),
            'expected a content-hashed Determinate input')
    return locked


def flake_version(node, name):
    original = f'https://flakehub.com/f/DeterminateSystems/{name}/%2A'
    require(node['original'] == {'type': 'tarball', 'url': original}, f'unexpected {name} input')
    locked = pinned(node, 'tarball')
    prefix = f'https://api.flakehub.com/f/pinned/DeterminateSystems/{name}/'
    match = re.fullmatch(re.escape(prefix) + rf'({VERSION})/{UUID}/source\.tar\.gz', locked['url'])
    require(match and re.fullmatch(REV, locked['rev']), f'invalid {name} pin')
    return match[1]


def determinate(doc):
    nodes = doc['nodes']
    return nodes[nodes[doc['root']]['inputs']['determinate']]


def locked_version(doc) -> str:
    root = determinate(doc)
    version = flake_version(root, 'determinate')
    inputs, nodes = root['inputs'], doc['nodes']
    require(flake_version(nodes[inputs['nix']], 'nix-src') == version, 'nix-src version mismatch')
    prefix = 'determinate-nixd-'
    require({key.removeprefix(prefix) for key in inputs if key.startswith(prefix)} == DAEMONS.keys(),
            'unexpected Determinate daemon inputs')
    for system, suffix in DAEMONS.items():
        node = nodes[inputs[prefix + system]]
        url = f'https://install.determinate.systems/determinate-nixd/tag/v{version}/{suffix}'
        require(node['flake'] is False and node['original'] == {'type': 'file', 'url': url}
                and pinned(node, 'file')['url'] == url, f'unexpected {system} daemon pin')
    return version


def github(path):
    url = f'https://api.github.com/repos/DeterminateSystems/{path}'
    with urlopen(Request(url, headers={'Accept': 'application/vnd.github+json'}), timeout=20) as response:
        require(response.url == url, 'unexpected upstream redirect')
        return json.loads(response.read(1024 * 1024))


def latest(doc):
    current = locked_version(doc)
    release = github('determinate/releases/latest')
    installer = github('nix-installer/releases/latest')
    tag = release['tag_name']
    require(re.fullmatch('v' + VERSION, tag), 'expected a stable Determinate tag')
    for repo, metadata in [('determinate', release), ('nix-installer', installer)]:
        require(metadata['draft'] is False and metadata['prerelease'] is False
                and metadata['tag_name'] == tag
                and metadata['html_url'] == f'https://github.com/DeterminateSystems/{repo}/releases/tag/{tag}',
                f'{repo} has no matching stable release')
    require(any(asset['name'] == 'nix-installer-x86_64-linux' and asset['state'] == 'uploaded'
                for asset in installer['assets']), 'no Linux installer for this release')
    ref = github(f'determinate/git/ref/tags/{tag}')
    revision = ref['object']['sha']
    require(ref['ref'] == f'refs/tags/{tag}' and ref['object']['type'] == 'commit'
            and re.fullmatch(REV, revision), 'expected a direct Determinate commit tag')
    version = tag[1:]
    require(tuple(map(int, version.split('.'))) >= tuple(map(int, current.split('.'))),
            'refusing a Determinate downgrade')
    require(version != current or revision == determinate(doc)['locked']['rev'], 'release tag moved')
    return f'{version} {revision}'


def verify(previous, candidate, release):
    version = locked_version(candidate)
    pin = determinate(candidate)['locked']
    require(release == f"{version} {pin['rev']}", 'FlakeHub pin disagrees with selected stable release')
    if version == locked_version(previous):
        require(pin == determinate(previous)['locked'], 'existing Determinate release changed')


def read_lock(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


if __name__ == '__main__':
    try:
        if len(sys.argv) == 3 and sys.argv[1] in ('locked', 'latest'):
            resolve = locked_version if sys.argv[1] == 'locked' else latest
            print(resolve(read_lock(sys.argv[2])))
        elif len(sys.argv) == 5 and sys.argv[1] == 'verify':
            verify(read_lock(sys.argv[2]), read_lock(sys.argv[3]), sys.argv[4])
        else:
            sys.exit('usage: determinate-release.py {locked LOCK | latest LOCK | verify LOCK CANDIDATE RELEASE}')
    except (KeyError, TypeError, ValueError, OSError) as error:
        sys.exit(f'Determinate release check failed: {error}')
