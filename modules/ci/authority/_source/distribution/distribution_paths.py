# SPDX-License-Identifier: Apache-2.0
"""Project the exact publication outputs directly from a single source revision."""
import json
import re


PRIMARY = "nixosConfigurations.maestro.config.system.build.toplevel"
TARGET = re.compile(r"(packages\.x86_64-linux|nixosConfigurations\.maestro\.config)"
                    r"\.([a-zA-Z_][a-zA-Z0-9_-]*(?:\.[a-zA-Z_][a-zA-Z0-9_-]*)*)")


def evaluate(flake_ref, targets, command):
    # Keep selection lazy. Evaluating every package or serializing the full
    # NixOS config can force unrelated, unsupported or recursive attributes.
    groups = {}
    for attribute in sorted({PRIMARY, *(target["attribute"] for target in targets)}):
        match = TARGET.fullmatch(attribute)
        if not match:
            raise ValueError("Unsupported distribution target attribute")
        prefix, suffix = match.groups()
        groups.setdefault(prefix, {})[attribute] = suffix

    paths = {}
    args = ["nix", "eval", "--accept-flake-config", "--no-write-lock-file", "--json"]
    for prefix, selections in groups.items():
        # Only validated attribute identifiers enter the Nix expression.
        projection = "x: { " + " ".join(
            f'"{attribute}" = x.{suffix}.outPath;' for attribute, suffix in selections.items()
        ) + " }"
        values = json.loads(command([*args, "--apply", projection, f"{flake_ref}#{prefix}"]))
        if (not isinstance(values, dict) or values.keys() != selections.keys()
                or not all(isinstance(path, str) and re.fullmatch(r"/nix/store/[a-z0-9]{32}-[^/\s]+", path)
                           for path in values.values())):
            raise ValueError("Invalid evaluated distribution outputs")
        paths.update(values)

    qualification = json.loads(command([*args, f"{flake_ref}#lib.ciInstallerQualification.x86_64-linux"]))
    return paths, qualification
