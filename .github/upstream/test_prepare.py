#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Offline retirement fixtures. Never modify the real lock or build an appliance."""
from contextlib import chdir
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import prepare as worker


class Retirement(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).resolve().parents[2]
        tmp = self.enterContext(TemporaryDirectory())
        self.enterContext(chdir(tmp))
        for path in (worker.LOCK, worker.PLATFORM, worker.PATCH, worker.CONTRACT, worker.FIXTURES):
            if (root / path).is_file():
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_bytes((root / path).read_bytes())

    def test_same_pins_need_no_build(self):
        nodes = json.loads(worker.LOCK.read_text())["nodes"]
        inputs = nodes["root"]["inputs"]
        nodes[inputs["nixpkgs"]]["locked"]["rev"] = worker.NIXPKGS_REV
        source = nodes[inputs["determinate"]]["inputs"]["nix"]
        nodes[source]["locked"]["rev"] = worker.NIX_REV
        worker.LOCK.write_text(json.dumps({"nodes": nodes, "root": "root"}))
        for key in ("maestro-build", "maestro-cxa"):
            self.assertFalse(worker.eligible(key))
        nodes[source]["locked"]["rev"] = "a" * 40
        worker.LOCK.write_text(json.dumps({"nodes": nodes, "root": "root"}))
        for key in ("maestro-build", "maestro-cxa"):
            self.assertTrue(worker.eligible(key))

    def test_boost_requires_resolution_and_available_fix(self):
        for state, merged, version, expected in (
            ("open", True, "1.93.0", False), ("closed", False, "1.93.0", False),
            ("closed", True, "1.92.0", False), ("closed", True, "1.93.0", True),
        ):
            responses = [json.dumps({"state": state}), json.dumps({"merged": merged}), version]
            with patch.object(worker, "output", side_effect=responses):
                self.assertEqual(worker.eligible("maestro-boost"), expected)

    @patch.object(worker, "eligible", return_value=True)
    def test_independent_removals_and_rollback(self, _eligible):
        for key in ("maestro-build", "maestro-cxa", "maestro-boost"):
            marker = worker.BLOCKS[key][0]
            if marker not in worker.PLATFORM.read_text():
                self.assertEqual(worker.changes(key), {})
                continue
            before = {path: path.read_bytes() for path in worker.changes(key)}
            with patch.object(worker, "validate", side_effect=ValueError("runtime")):
                with self.assertRaisesRegex(ValueError, "runtime"):
                    worker.prepare(key)
            self.assertEqual(before, {path: path.read_bytes() for path in before})
            with patch.object(worker, "validate") as validate:
                worker.prepare(key)
                validate.assert_called_once_with(key)
            self.assertNotIn(marker, worker.PLATFORM.read_text())
            self.assertEqual(worker.changes(key), {})
        self.assertNotIn("overrideScope", worker.PLATFORM.read_text())
        self.assertFalse(worker.PATCH.exists())
        self.assertIn("maestro-exception-probe", worker.CONTRACT.read_text())
        compile(worker.FIXTURES.read_text(), str(worker.FIXTURES), "exec")

    def test_unrecognized_workaround_is_preserved(self):
        marker = worker.BLOCKS["maestro-cxa"][0]
        worker.PLATFORM.write_text(" " * 14 + marker + " modified")
        with self.assertRaisesRegex(ValueError, "Workaround changed"):
            worker.changes("maestro-cxa")

    def test_actual_cli_must_preserve_ipv6_zone(self):
        with patch.object(worker.subprocess, "check_output", side_effect=["/nix/store/candidate", "bad URL"]):
            with self.assertRaisesRegex(ValueError, "IPv6"):
                worker.validate("maestro-boost")

    def test_probes_resolved_library(self):
        library = "/nix/store/fixture/lib/libnixutil.so"
        with (patch.object(worker.subprocess, "run") as run,
              patch.object(worker.subprocess, "check_output", return_value="/nix/store/candidate"),
              patch.object(worker, "output", side_effect=[worker.URL, "libnixutil.so => " + library])):
            worker.validate("maestro-cxa")
            self.assertEqual(run.call_args.args[0], ["maestro-exception-probe", library])


if __name__ == "__main__":
    unittest.main()
