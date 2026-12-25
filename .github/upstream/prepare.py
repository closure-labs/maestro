#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Generate one reviewed Determinate removal and check the actual appliance Nix."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import textwrap

PLATFORM = Path("modules/features/platform/nix.nix")
PATCH = PLATFORM.parent / "_source/determinate-cxa-throw.patch"
CONTRACT = Path("modules/ci/checks/contracts.nix")
FIXTURES = CONTRACT.parent / "_tests/flake-validation.py"
LOCK = Path("flake.lock")
NIX_REV = "c767ae7a4446ed6ab469bd44b3850ea11bb91bb2"
NIXPKGS_REV = "1fbe61b5b2777efca71359c92e61e1a638760997"
NIX_FLAGS = ["--accept-flake-config", "--no-write-lock-file"]
APPLIANCE = ".#nixosConfigurations.maestro."
URL = "git+ssh://[fe80::818c:da4d:8975:415c%25enp0s25]:8080/repo"

# Each digest covers only the lines being removed. The other workarounds
# can be retired in either order, and unrelated changes are preserved.
BLOCKS = {
    "maestro-boost": ("# Match Nixpkgs", 3, "52cda2db86738ddf26e8932a467f6a51eec6921ee8be69e57574262d6f70c57a"),
    "maestro-build": ("# The Nixpkgs Cargo", 8, "71da237120697ec74e83ac35a0c384e8cb8f697f3334ad5b8a3db06e5f8a2422"),
    "maestro-cxa": ("# Keep exception forwarding", 11, "10b8333282a57aa7d76ecbc6c650f75f263f834fd2e6a83a05eaebd92d080552"),
}


def output(*args):
    return subprocess.check_output(args, text=True, timeout=300).strip()


def eligible(key):
    lock = json.loads(LOCK.read_text())
    nodes = lock["nodes"]
    root = nodes[lock["root"]]["inputs"]
    source = nodes[nodes[root["determinate"]]["inputs"]["nix"]]["locked"]["rev"]
    packages = nodes[root["nixpkgs"]]["locked"]["rev"]
    if not all(re.fullmatch("[0-9a-f]{40}", rev) for rev in [source, packages]):
        raise ValueError("Expected immutable Nix and Nixpkgs revisions")
    if key == "maestro-cxa":
        return source != NIX_REV
    if key == "maestro-build":
        return (source, packages) != (NIX_REV, NIXPKGS_REV)

    issue = json.loads(output("gh", "api", "repos/DeterminateSystems/nix-src/issues/875"))
    pr = json.loads(output("gh", "api", "repos/NixOS/nixpkgs/pulls/601518"))
    if issue["state"] != "closed" or issue.get("state_reason") == "not_planned" or pr["merged"] is not True:
        return False
    boost = output("nix", "eval", *NIX_FLAGS, "--raw", APPLIANCE + "pkgs.boost.version")
    return bool(re.fullmatch(r"\d+\.\d+(?:\.\d+)?", boost)) and tuple(map(int, boost.split("."))) >= (1, 93)


def check_block(old, digest):
    if hashlib.sha256(old.encode()).hexdigest() != digest:
        raise ValueError("Workaround changed. Review the removal before retrying.")


def replace_block(path, start, end, digest, new):
    text = path.read_text()
    left = text.index(start)
    right = text.index(end, left)
    check_block(text[left:right], digest)
    return text[:left] + new + text[right:]


def retire_patch():
    check_block(PATCH.read_text(), "2b3b60f1ea0c7b926c4a1e792d95d5a62c9acd237e06c4b49ce2d79c9bad744f")
    # Keep preflight source-only. The retirement worker additionally probes
    # the full runtime, whose realization is too expensive for preflight.
    contract = replace_block(CONTRACT, "    # Check the production patch", "  in {\n    checks =",
        "952fb916328131396bb4af064ad77594648c4f46ab0c6e6649dc1644bc85a2d1",
        """    # Test the unmodified interposer against libstdc++ loaded first.
    determinateExceptions =
      pkgs.runCommandLocal "maestro-determinate-exceptions" {
        nativeBuildInputs = [pkgs.stdenv.cc (import _lib/exception-probe.nix {inherit pkgs;})];
      } ''
        c++ -std=c++17 -shared -fPIC -o interposer.so \\
          ${inputs.determinate.inputs.nix}/nix-meson-build-support/common/cxa-throw/interpose-cxa-throw.cc -ldl
        maestro-exception-probe "$PWD/interposer.so"
        touch "$out"
      '';
""")
    if contract.count("test -e ${determinatePatch}") != 1:
        raise ValueError("Missing patch preflight")
    tests = replace_block(FIXTURES, "    def test_preflight_checks_the_installed_determinate_patch",
        "    def test_health_classes_are_all_selected_once",
        "a13089e0ceab857f41fc515760bffefcb95082323e9c1c80068afd8c36eeae2c",
        """    def test_preflight_checks_exception_forwarding_against_the_same_pin(self):
        contract = (ROOT / 'modules/ci/checks/contracts.nix').read_text()
        self.assertIn('test -e ${determinateExceptions}', contract)
        self.assertIn('${inputs.determinate.inputs.nix}/nix-meson-build-support', contract)
        self.assertIn('maestro-exception-probe "$PWD/interposer.so"', contract)
        self.assertNotIn('determinate-cxa-throw.patch', (ROOT / 'modules/features/platform/nix.nix').read_text())

""")
    return {CONTRACT: contract.replace("${determinatePatch}", "${determinateExceptions}"),
            FIXTURES: tests, PATCH: None}


def changes(key):
    marker, length, digest = BLOCKS[key]
    text = PLATFORM.read_text()
    if marker not in text:
        return {}
    if text.count(marker) != 1:
        raise ValueError("Ambiguous workaround")
    # Once the last scope override is gone, the Boost selection is one
    # indentation level shallower. Check its canonical bytes either way.
    flat = "determinateComponents = determinateSource.lib.makeComponents {" in text
    indent = " " * (12 if flat else 14)
    start = indent + marker
    offset = text.index(start)
    old = "".join(text[offset:].splitlines(keepends=True)[:length])
    check_block(textwrap.indent(old, "  ") if flat else old, digest)
    if not eligible(key):
        return {}
    replacement = indent + "inherit pkgs;\n" if key == "maestro-boost" else ""
    updated = text.replace(old, replacement)
    empty = "            }).overrideScope (_: prev: {\n            });"
    if empty in updated:
        header = "determinateComponents =\n            (determinateSource.lib.makeComponents {\n"
        left = updated.index(header)
        right = updated.index(empty, left)
        body = textwrap.dedent(updated[left + len(header):right])
        updated = (updated[:left] + "determinateComponents = determinateSource.lib.makeComponents {\n"
                   + textwrap.indent(body, " " * 12) + "          };" + updated[right + len(empty):])
    result = {PLATFORM: updated}
    if key == "maestro-cxa":
        result.update(retire_patch())
    return result


def validate(key):
    # The wrapper contains nix-everything, including its Wasmtime, libstore
    # and URL tests, built using the appliance's actual dependency selection.
    build = ["nix", "build", *NIX_FLAGS, "--no-link"]
    if key == "maestro-cxa":
        subprocess.run([*build, ".#checks.x86_64-linux.workflow-policy"], check=True, timeout=1200)
    path = subprocess.check_output([*build, "--print-out-paths", APPLIANCE + "config.nix.package"],
                                   text=True, timeout=5400).strip()
    binary = Path(path) / "bin/nix"
    result = output(binary, "--extra-experimental-features", "nix-command flakes",
                    "eval", "--raw", "--expr", f'builtins.flakeRefToString (builtins.parseFlakeRef "{URL}")')
    if result != URL:
        raise ValueError("Scoped IPv6 URL did not round-trip")
    if key == "maestro-cxa":
        libraries = re.findall(r"^\s*libnixutil\S* => (/nix/store/\S+)", output("ldd", binary), re.M)
        library, = libraries
        subprocess.run(["maestro-exception-probe", library], check=True, timeout=30)


def prepare(key):
    edits = changes(key)
    if not edits:
        print(f"{key} has no eligible change")
        return
    original = {path: path.read_bytes() for path in edits}
    try:
        for path, content in edits.items():
            if content is None:
                path.unlink()
            else:
                path.write_text(content)
        validate(key)
    except BaseException:
        for path, content in original.items():
            path.write_bytes(content)
        raise


if __name__ == "__main__":
    prepare(sys.argv[1])
