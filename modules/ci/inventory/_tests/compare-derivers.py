# SPDX-License-Identifier: Apache-2.0
"""Staging only. Compare the two readers on the same realized distribution."""
from collections import Counter
import json
import os
from pathlib import Path
import runpy
import sys
import time
from unittest.mock import patch

profile, libraries, root, destination = sys.argv[1:]
if not runpy.run_path(profile)["enabled"](os.environ):
    sys.exit("Expected a non-release profiling dispatch")
sys.path[:0] = libraries.split(":")
from sbomnix import nix
from nixgraph.graph import NixDependencies

dependencies = NixDependencies(root, buildtime=False).to_dataframe()
paths = sorted(set(dependencies["src_path"].tolist() + dependencies["target_path"].tolist()))
if len(paths) < 32:
    sys.exit("Expected a full realized distribution")
original_exec = nix.exec_cmd


def trial(inputs, batched):
    calls = Counter()
    pairs = []

    def observe(args, **kwargs):
        calls["show" if args[:3] == ["nix", "derivation", "show"] else "other"] += 1
        return original_exec(args, **kwargs)

    # Record precisely what would be handed to the downstream loader.
    def update(drv_path, nixpath):
        pairs.append((nixpath, drv_path))
        store.derivations[drv_path] = drv_path
        store.derivations[nixpath] = drv_path

    store = nix.Store(buildtime=False, include_cpe=False)
    with patch.object(nix, "exec_cmd", observe), patch.object(store, "_update", update):
        started = time.monotonic_ns()
        if batched:
            store.add_paths(inputs)
        else:
            for path in inputs:
                store.add_path(path)
        elapsed = time.monotonic_ns() - started
    return (pairs, store.derivations), dict(elapsedNs=elapsed, show=calls["show"], other=calls["other"])


records = []
# Balance first-reader effects over disjoint sets of the same closure.
for i in range(0, len(paths), 128):
    group = paths[i:i + 128]
    order = ("batch", "single") if (i // 128) % 2 else ("single", "batch")
    results = {name: trial(group, name == "batch") for name in order}
    if results["batch"][0] != results["single"][0]:
        sys.exit("Mismatched ordered derivers or cache associations")
    records.append(dict(size=len(group), first=order[0], **{k: v[1] for k,v in results.items()}))
with Path(destination).open("x") as output:
    json.dump(dict(inputs=len(paths), equal=True, groups=records), output)
