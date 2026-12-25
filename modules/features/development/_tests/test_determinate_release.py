# SPDX-License-Identifier: Apache-2.0
import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[4]
SCRIPT = ROOT / '.github/actions/setup-nix/determinate-release.py'
SPEC = importlib.util.spec_from_file_location('determinate_release', SCRIPT)
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)
LOCK = ROOT / 'flake.lock'
DOC = json.loads(LOCK.read_text())
PIN = release.determinate(DOC)['locked']
CURRENT = PIN['url'].split('/')[-3]
NEXT = CURRENT.rsplit('.', 1)[0] + '.' + str(int(CURRENT.split('.')[-1]) + 1)
COMMIT = 'd' * 40


def upstream(version=NEXT, revision=COMMIT):
    tag = 'v' + version
    metadata = [{'draft': False, 'prerelease': False, 'tag_name': tag,
                 'html_url': f'https://github.com/DeterminateSystems/{repo}/releases/tag/{tag}'}
                for repo in ('determinate', 'nix-installer')]
    metadata[1]['assets'] = [{'name': 'nix-installer-x86_64-linux', 'state': 'uploaded'}]
    return [*metadata, {'ref': f'refs/tags/{tag}', 'object': {'type': 'commit', 'sha': revision}}]


def latest(metadata):
    with patch.object(release, 'github', side_effect=metadata):
        return release.latest(DOC)


class DeterminateReleaseTests(unittest.TestCase):
    def test_reviewed_lock_is_read_offline(self):
        output = subprocess.check_output([sys.executable, SCRIPT, 'locked', LOCK], text=True)
        self.assertEqual(output, CURRENT + '\n')
        release.verify(DOC, DOC, latest(upstream(CURRENT, PIN['rev'])))

    def test_rejects_mixed_or_misdirected_pins(self):
        for name in ['nix', *['determinate-nixd-' + system for system in release.DAEMONS]]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                doc = copy.deepcopy(DOC)
                node = doc['nodes'][release.determinate(doc)['inputs'][name]]
                node['locked']['url'] = node['locked']['url'].replace(CURRENT, NEXT)
                release.locked_version(doc)
        for field, update in (('original', '%3D' + CURRENT), ('locked', CURRENT + '-rc1'),
                              ('locked', '0' + CURRENT), ('locked', CURRENT + '?other')):
            with self.subTest(update=update), self.assertRaises(ValueError):
                doc = copy.deepcopy(DOC)
                pin = release.determinate(doc)[field]
                pin['url'] = pin['url'].replace('%2A' if field == 'original' else CURRENT, update)
                release.locked_version(doc)

    def test_rejects_prereleases_even_with_plain_numeric_tags(self):
        for index in (0, 1):
            for field in ('draft', 'prerelease'):
                with self.subTest(index=index, field=field), self.assertRaises(ValueError):
                    metadata = upstream()
                    metadata[index][field] = True
                    latest(metadata)

    def test_rejects_inconsistent_or_incomplete_metadata(self):
        for index, field, value in [(1, 'tag_name', 'v' + CURRENT), (1, 'assets', []),
                                    (2, 'ref', 'refs/heads/main'), (2, 'object', {'type': 'tag', 'sha': COMMIT})]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                metadata = upstream()
                metadata[index][field] = value
                latest(metadata)
        for version in (CURRENT, '0.0.1', NEXT + '-rc1', NEXT + '\n', NEXT + '+build'):
            with self.subTest(version=version), self.assertRaises(ValueError):
                latest(upstream(version))

    def test_only_accepts_the_exact_selected_candidate(self):
        selected = latest(upstream())
        self.assertEqual(selected, f'{NEXT} {COMMIT}')
        candidate = json.loads(json.dumps(DOC).replace(CURRENT, NEXT))
        with self.assertRaises(ValueError):
            release.verify(DOC, candidate, selected)
        release.determinate(candidate)['locked']['rev'] = COMMIT
        release.verify(DOC, candidate, selected)
        with self.assertRaises(ValueError):
            release.verify(DOC, DOC, selected)


if __name__ == '__main__':
    unittest.main()
