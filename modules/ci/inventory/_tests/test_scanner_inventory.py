# SPDX-License-Identifier: Apache-2.0
"""Exercise the installed scanner with a fixed closure and no external I/O."""
import sys
import unittest
from unittest.mock import patch

sys.path[:0] = sys.argv.pop(1).split(":")
import pandas as pd
from sbomnix import cpe, sbomdb


class ScannerInventory(unittest.TestCase):
    def setUp(self):
        self.rows = pd.DataFrame([
            ("a.drv", "app", ["app", "dev"]),
            ("b.drv", "lib", ["lib", "shared"]),
            ("c.drv", "other", ["shared"]),
            ("d.drv", "tool", []),
        ], columns=["store_path", "name", "outputs"])
        self.edges = pd.DataFrame([
            ("app", "app"), ("lib", "app"), ("lib", "app"), ("shared", "dev"),
            ("d.drv", "a.drv"), ("missing", "app"), ("app", "b.drv"),
        ], columns=["src_path", "target_path"])

    def scan(self, metadata, enabled=True):
        with patch.object(sbomdb, "find_deriver", return_value="a.drv"), \
                patch.object(sbomdb, "NixDependencies") as graph, \
                patch.object(sbomdb, "Store") as store, patch.object(sbomdb, "Meta") as meta:
            graph.return_value.to_dataframe.return_value = self.edges
            store.return_value.to_dataframe.return_value = self.rows.copy()
            fetch = meta.return_value.get_nixpkgs_meta
            fetch.side_effect = metadata
            db = sbomdb.SbomDb("app", flakeref="fixture#app", include_meta=enabled)
            if enabled:
                fetch.assert_called_once_with("fixture#app")
            else:
                meta.assert_not_called()
            return db

    def test_both_exports_share_exact_edges_and_joined_metadata(self):
        db = self.scan(lambda _: pd.DataFrame([{"name": "app", "license": "MIT"}]))
        app, lib, other, tool = db.df_sbomdb.itertuples()
        self.assertEqual(app.license, "MIT")
        for _ in range(2):
            self.assertEqual(db._lookup_dependencies(app), ["b.drv", "c.drv", "d.drv"])
            for drv in (lib, other, tool):
                self.assertEqual(db._lookup_dependencies(drv), [])
        self.assertEqual(db._lookup_dependencies(app, uid="name"), ["lib", "other", "tool"])

    def test_no_edges_no_metadata(self):
        self.edges = None
        db = self.scan(None, enabled=False)
        self.assertIsNone(db._lookup_dependencies(next(db.df_sbomdb.itertuples())))

    def test_metadata_failure_reaches_the_caller(self):
        with self.assertRaisesRegex(ValueError, "invalid source"):
            self.scan(ValueError("invalid source"))

    def test_only_unambiguous_cpe_products_match(self):
        with patch.object(cpe, "LockedDfCache") as cache:
            cache.return_value.get.return_value = pd.DataFrame([
                ("app", "owner"), ("lib", "one"), ("lib", "one"),
                ("other", "one"), ("other", "two"), ("x", "ignored"),
            ], columns=["product", "vendor"])
            lookup = cpe.CPE()
            self.assertEqual(lookup._candidate_vendor("app2"), "owner")
            for product in ("lib", "other", "x", "unknown"):
                self.assertEqual(lookup._candidate_vendor(product), product)
            self.assertEqual(cpe.CPE(include_cpe=False)._candidate_vendor("app"), "app")


if __name__ == "__main__":
    unittest.main()
