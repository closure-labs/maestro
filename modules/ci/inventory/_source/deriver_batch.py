# SPDX-License-Identifier: Apache-2.0
"""Resolve only unambiguous Nix output paths. All other lookups stay with sbomnix."""

from itertools import islice
from pathlib import Path
import re


BATCH_SIZE = 32
STORE_PATH = re.compile(r"/nix/store/[0-9a-z]{32}-[a-zA-Z0-9+._?=-]+")


def match_outputs(paths, records):
    # Nix returns a set of derivations, with no positional relationship to
    # the arguments. A derivation can have additional, unrequested outputs.
    if not isinstance(records, dict) or not records:
        return {}
    owners = {}
    requested = set(paths)
    for drv, record in records.items():
        if (not isinstance(drv, str) or not STORE_PATH.fullmatch(drv)
                or not drv.endswith(".drv") or not Path(drv).is_file()
                or not isinstance(record, dict)):
            return {}
        outputs = record.get("outputs")
        if not isinstance(outputs, dict) or not outputs:
            return {}
        matched = False
        for output in outputs.values():
            path = output.get("path") if isinstance(output, dict) else None
            # Some content-addressed outputs have no known path. A partial
            # response cannot prove which input selected each derivation.
            if not isinstance(path, str) or not STORE_PATH.fullmatch(path):
                return {}
            if path in requested:
                if path in owners:
                    return {}
                owners[path] = drv
                matched = True
        if not matched:
            return {}
    return owners if owners.keys() == requested else {}


def prefetch(paths, query):
    if len(paths) < 2:
        return {}
    try:
        resolved = match_outputs(paths, query(paths))
    except (ValueError, TypeError, AttributeError, OSError, RecursionError):
        resolved = {}
    if resolved:
        return resolved
    # One absent deriver can fail an entire query. Isolate it and leave
    # singleton paths to the original find_deriver, including its errors.
    middle = len(paths) // 2
    return prefetch(paths[:middle], query) | prefetch(paths[middle:], query)


def batches(paths, query, cached):
    iterator = iter(paths)
    while batch := tuple(islice(iterator, BATCH_SIZE)):
        eligible = tuple(p for p in batch if isinstance(p, str)
                         and STORE_PATH.fullmatch(p) and not p.endswith(".drv")
                         and not cached(p) and Path(p).exists())
        yield batch, prefetch(eligible, query)
