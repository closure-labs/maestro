#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Keep root and split output findings bound to exact shipped files."""
from copy import deepcopy
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('normalizer', Path(__file__).parents[4] / 'modules/ci/security/_source/security-normalize.py')
normalizer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(normalizer)


def reject(call, message):
    try:
        call()
    except ValueError as error:
        assert message in str(error), str(error)
        return
    raise AssertionError('ambiguous or incomplete package identity accepted')


def component(ref, letter, output, *, name='openssl', version='1.0.1'):
    root = '/nix/store/' + letter * 32 + f'-{name}-{version}'
    return {'type': 'library', 'bom-ref': ref, 'name': name, 'version': version,
            'purl': f'pkg:nix/{name}@{version}', 'properties': [
                {'name': 'nix:output_path', 'value': root},
                {'name': 'maestro:outputName', 'value': output}]}


root, binary = component('openssl:out', 'a', 'out'), component('openssl:bin', 'b', 'bin')
sbom = {'metadata': {'component': root}, 'components': [binary], 'dependencies': [], 'properties': [
    {'name': 'maestro:inventoryVersion', 'value': '2'},
    {'name': 'maestro:runtimeContext', 'value': '{}'},
    {'name': 'maestro:runtimeContextDigest', 'value': normalizer.digest({})},
    {'name': 'maestro:inventoryRoots', 'value': json.dumps([{
        'storePath': root['properties'][0]['value'], 'narHash': 'sha256-' + 'A' * 43 + '='}])}]}
report = {'matches': [{'artifact': {'id': item['bom-ref'], 'name': item['name'],
                                  'version': item['version'], 'purl': item['purl']},
                       'vulnerability': {'id': 'CVE-fixture', 'namespace': 'fixture', 'severity': 'High'},
                       'matchDetails': [{'type': 'exact-direct-match'}]} for item in (root, binary)]}
with patch.object(normalizer, 'component_locations', side_effect=lambda item: [item['properties'][0]['value'] + '/bin/openssl']):
    values = normalizer.observations(report, sbom)
assert {value['evidence']['binding']['component_ref'] for value in values} == {'openssl:out', 'openssl:bin'}
assert {value['exposureBindings'][0]['outputName'] for value in values} == {'out', 'bin'}
assert len({value['locations'][0] for value in values}) == 2

ambiguous = deepcopy(report)
ambiguous['matches'][0]['artifact']['id'] = 'unbound-scanner-id'
reject(lambda: normalizer.normalize(ambiguous, sbom, {}), 'ambiguous or absent')
duplicate = deepcopy(sbom)
duplicate['components'].append(deepcopy(root))
reject(lambda: normalizer.normalize(report, duplicate, {}), 'duplicate inventory identity')

now = datetime.now(timezone.utc).isoformat()
database, audit = {'valid': True, 'built': now}, {'vulnerabilities': {'list': []}}
incomplete = deepcopy(sbom)
incomplete['metadata']['component']['properties'].pop()
with patch.object(normalizer.Path, 'exists', return_value=True), \
        patch.object(normalizer, 'security_context', return_value={'schema': 1}):
    reject(lambda: normalizer.security_result({'matches': []}, incomplete, audit, database, now, {}),
           'exact output coverage')
    assert normalizer.security_result({'matches': []}, sbom, audit, database, now, {})['status'] == 'complete'

system_menu = component('menu:system', 'c', 'out', name='maestro-menu', version='0.7.0')
installer_menu = component('menu:installer', 'd', 'out', name='maestro-menu', version='0.7.0')
menu_roots = [menu['properties'][0]['value'] for menu in (system_menu, installer_menu)]
rust_audit = {'vulnerabilities': {'list': [{
    'advisory': {'id': 'RUSTSEC-2026-0001'}, 'package': {'name': 'serde_json', 'version': '1.0.154'},
}]}}
with patch.object(normalizer.Path, 'exists', lambda path: str(path) in menu_roots), \
        patch.object(normalizer.Path, 'is_file', return_value=False), \
        patch.object(normalizer.os, 'walk', side_effect=lambda root, **kw: [(root + '/bin', [], ['maestro-menu'])]):
    menu_inventory = {'components': [installer_menu, system_menu]}
    findings = normalizer.rust_observations(rust_audit, menu_inventory)
    assert len(findings) == 1 and findings[0]['component'] == 'pkg:cargo/serde_json@1.0.154'
    assert findings[0]['locations'] == [root + '/bin/maestro-menu' for root in menu_roots]
    assert findings[0]['exposureBindings'] == [
        {'location': location, 'outputName': 'out', 'relativePath': 'bin/maestro-menu'}
        for location in findings[0]['locations']]

    duplicate_menu = deepcopy(system_menu)
    duplicate_menu['bom-ref'] = 'menu:system-alias'
    menu_inventory['components'] = [system_menu, duplicate_menu, installer_menu]
    assert normalizer.rust_observations(rust_audit, menu_inventory) == findings
    duplicate_menu['properties'][1]['value'] = 'bin'
    reject(lambda: normalizer.rust_observations(rust_audit, menu_inventory), 'conflicting RustSec')

    missing_menu = component('menu:missing', 'f', 'out', name='maestro-menu', version='0.7.0')
    reject(lambda: normalizer.rust_observations(rust_audit, {'components': [system_menu, missing_menu]}),
           'shipped component location is unavailable')
    reject(lambda: normalizer.rust_observations(rust_audit, {'components': []}), 'requires a shipped maestro-menu')
print('Root package and multiple output scanner identity fixtures passed.')
