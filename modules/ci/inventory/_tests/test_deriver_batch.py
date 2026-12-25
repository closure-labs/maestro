# SPDX-License-Identifier: Apache-2.0
"""Offline checks for the helper installed in Maestro's sbomnix package."""

import importlib.util
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch


source = Path(os.environ.get("MAESTRO_BATCH_SOURCE", Path(__file__).parents[1] / "_source/deriver_batch.py"))
spec = importlib.util.spec_from_file_location("deriver_batch", source)
lookup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lookup)


def output(index):
    return "/nix/store/" + str(index).zfill(32) + "-fixture"


def record(*paths):
    return {"outputs": {str(i): {"path": p} for i, p in enumerate(paths)}}


def response(paths):
    return {path + ".drv": record(path) for path in reversed(paths)}


class DeriverBatch(unittest.TestCase):
    def setUp(self):
        for name in ("exists", "is_file"):
            stub = patch.object(Path, name, return_value=True)
            stub.start()
            self.addCleanup(stub.stop)

    def test_exact_outputs_not_position_or_unrequested_siblings(self):
        a, b, c, other = map(output, range(4))
        records = {c + ".drv": record(c), a + ".drv": record(b, other, a)}
        self.assertEqual(lookup.match_outputs([a, b, c], records),
                         {a: a + ".drv", b: a + ".drv", c: c + ".drv"})

    def test_incomplete_ambiguous_or_malformed_response_is_not_authority(self):
        a, b = output(1), output(2)
        for bad in [None, [], {}, {a + ".drv": record(a)}, {a + ".drv": record(a, b), b + ".drv": record(b)},
                    {a + ".drv": record(a, b), b + ".drv": record(output(7))},
                    {a + ".drv": {"outputs": {"out": {"hash": "fixed"}}}},
                    {a + ".drv": {"outputs": {"out": None}}}, {a + ".drv": []},
                    {a: record(a, b)}, {"/tmp/fake.drv": record(a, b)}, {a + "/bad.drv": record(a, b)}]:
            with self.subTest(bad=bad):
                self.assertEqual(lookup.match_outputs([a, b], bad), {})
        with patch.object(Path, "is_file", return_value=False):
            self.assertEqual(lookup.match_outputs([a, b], response([a, b])), {})

    def test_query_failure_isolates_the_unresolved_pair(self):
        paths = tuple(map(output, range(8)))
        def query(chunk):
            if paths[4] in chunk:
                raise ValueError("unusable batch")
            return response(chunk)
        selected = lookup.prefetch(paths, query)
        self.assertEqual(selected, {p: p + ".drv" for p in paths[:4] + paths[6:]})
        for error in (OSError("argv limit"), ValueError("invalid reply")):
            self.assertEqual(lookup.prefetch(paths[:2], Mock(side_effect=error)), {})
        self.assertEqual(lookup.prefetch(paths[:2], lambda _: {}), {})

    def test_bounded_queries_preserve_traversal_order(self):
        paths = list(map(output, range(65)))
        query = Mock(side_effect=response)
        result = list(lookup.batches(iter(paths), query, lambda p: False))
        self.assertEqual([p for group, _ in result for p in group], paths)
        self.assertEqual([len(group) for group, _ in result], [32, 32, 1])
        self.assertEqual([args.args[0] for args in query.call_args_list], [tuple(paths[:32]), tuple(paths[32:64])])
        self.assertEqual(result[-1][1], {})

    def test_only_existing_uncached_store_outputs_are_prefetched(self):
        a, b, missing, cached = map(output, range(4))
        paths = [a, missing, "--file", "relative", cached, a + ".drv", a + "/bin/file", b]
        query = Mock(side_effect=response)
        with patch.object(Path, "exists", lambda path: str(path) != missing):
            (group, selected), = lookup.batches(paths, query, lambda path: path == cached)
        query.assert_called_once_with((a, b))
        self.assertEqual(group, tuple(paths))
        self.assertEqual(selected, {a: a + ".drv", b: b + ".drv"})


if __name__ == "__main__":
    unittest.main()
