# SPDX-License-Identifier: Apache-2.0
"""Exercise both the manual dispatch boundary and an in-process loopback OTLP client."""

from contextlib import redirect_stderr
from http.client import HTTPConnection
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit


SOURCE = Path(os.environ.get("MAESTRO_PROFILE_CLIENT", Path(__file__).resolve().parents[1] / "_source/profile-client.py"))
SPEC = importlib.util.spec_from_file_location("profile_client", SOURCE)
client = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(client)


def batch(*spans):
    return json.dumps({"resourceSpans": [{"resource": {"name": "discard-me"},
                                         "scopeSpans": [{"spans": spans}]}]})


class Profile(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.event = Path(temp.name) / "event.json"
        self.output = Path(temp.name) / "report.json"
        self.inputs = dict(validate_only="false", force_artifact="true", release_candidate="false")
        self.event.write_text(json.dumps({"inputs": self.inputs}))
        self.env = dict(
            GITHUB_ACTIONS="true", GITHUB_REPOSITORY="closure-labs/maestro",
            GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_JOB="qualification",
            GITHUB_REF="refs/heads/codex/staging/otel-pilot", GITHUB_EVENT_PATH=str(self.event),
            GITHUB_WORKFLOW_REF="closure-labs/maestro/.github/workflows/ci.yml@refs/heads/codex/staging/otel-pilot",
            QUALIFICATION_MODE="qualify-media", MAESTRO_CI_MEASURE_PHASE="inventory",
            OTEL_EXPORTER_OTLP_ENDPOINT="https://discard-me.invalid", OTEL_EXPORTER_OTLP_HEADERS="discard-me",
            GH_TOKEN="discard-me", GITHUB_TOKEN="discard-me", NIX_DEBUG_OTEL="1",
            TRACEPARENT="discard-me", TRACESTATE="discard-me", NIX_CONFIG="public",
        )

    def test_exact_manual_branch_context_only(self):
        self.assertTrue(client.enabled(self.env))
        for key, wrong in {
            "GITHUB_ACTIONS": "false", "GITHUB_REPOSITORY": "another/repo", "GITHUB_EVENT_NAME": "push",
            "GITHUB_JOB": "signing", "GITHUB_REF": "refs/heads/main", "GITHUB_WORKFLOW_REF": "other.yml",
            "GITHUB_EVENT_PATH": "absent", "QUALIFICATION_MODE": "refresh-evidence",
            "MAESTRO_CI_MEASURE_PHASE": "scan",
        }.items():
            with self.subTest(key=key):
                self.assertFalse(client.enabled(dict(self.env, **{key: wrong})))
        for key, value in self.inputs.items():
            wrong = {key: "false" if value == "true" else "true"}
            self.event.write_text(json.dumps({"inputs": dict(self.inputs, **wrong)}))
            self.assertFalse(client.enabled(self.env))
        self.event.write_text("bad input")
        with patch.dict(os.environ, self.env, clear=True), patch.object(client, "Receiver") as server, \
                patch.object(subprocess, "call", return_value=37) as child:
            self.assertEqual(client.run(self.output, ["sbomnix"]), 37)
            server.assert_not_called()
            child.assert_called_once_with(["sbomnix"])
        self.assertFalse(self.output.exists())

    def test_loopback_only_fixed_data_and_exact_status(self):
        def send(command, *, env):
            self.assertEqual(command, ["sbomnix", "one argument"])
            self.assertEqual(env["NIX_CONFIG"], "public")
            self.assertNotIn("discard-me", str(env))
            self.assertNotIn("NIX_DEBUG_OTEL", env)
            self.assertIn("127.0.0.1", env["no_proxy"])
            self.assertEqual(env["OTEL_EXPORTER_OTLP_COMPRESSION"], "none")
            target = urlsplit(env["OTEL_EXPORTER_OTLP_TRACES_ENDPOINT"])
            self.assertEqual((target.scheme, target.hostname, target.path), ("http", "127.0.0.1", "/v1/traces"))

            def post(body, expected, path=target.path, **headers):
                connection = HTTPConnection(target.hostname, target.port, timeout=3)
                connection.request("POST", path, body, {"Content-Type": "application/json", **headers})
                response = connection.getresponse()
                self.assertEqual(response.status, expected)
                response.read()
                connection.close()

            span = dict(name="QueryPathInfo", startTimeUnixNano="11", endTimeUnixNano="31",
                        attributes=[{"url": "discard-me"}], status={"message": "discard-me"})
            post(batch(span, dict(span, name="discard-me")), 200)
            post(batch(dict(span, endTimeUnixNano=42)), 200)
            post(batch(span), 400, "/discard-me")
            post("discard-me", 400)
            post(batch(span), 400, **{"Content-Encoding": "gzip"})
            post(batch(dict(span, endTimeUnixNano=10)), 400)
            post(batch(span), 400, **{"Content-Length": str(client.MAX_BATCH + 1)})
            return 42

        errors = io.StringIO()
        with patch.dict(os.environ, self.env, clear=True), redirect_stderr(errors), \
                patch.object(subprocess, "call", side_effect=send) as child:
            self.assertEqual(client.run(self.output, ["sbomnix", "one argument"]), 42)
            self.assertEqual(os.environ, self.env)
            self.assertEqual(child.call_count, 1)
        self.assertEqual(errors.getvalue(), "")
        self.assertEqual(json.loads(self.output.read_text()), {
            "scope": "sbomnix-nix-client", "state": "observed", "rejectedRequests": 5,
            "spansSeen": 4, "timings": {"QueryPathInfo": {"count": 2, "sumNs": 51, "maxNs": 31}},
        })

    def test_limits_and_bad_timestamps(self):
        summary = client.Summary()
        summary.seen = client.MAX_SPANS
        with self.assertRaises(ValueError):
            summary.accept(batch({"name": "Build", "startTimeUnixNano": 1, "endTimeUnixNano": 12}))
        self.assertFalse(summary.timings)
        for value in (True, 1.5, -1, str(2**64), "1e6", "3" * 100):
            with self.assertRaises(ValueError):
                client.nanoseconds(value)

    def test_unavailable_receiver_still_runs_once_without_an_exporter(self):
        with patch.dict(os.environ, self.env, clear=True), patch.object(client, "Receiver", side_effect=OSError), \
                patch.object(subprocess, "call", return_value=17) as child:
            self.assertEqual(client.run(self.output, ["sbomnix"]), 17)
            self.assertEqual(child.call_count, 1)
            self.assertFalse(any(key.startswith("OTEL_") for key in child.call_args.kwargs["env"]))
        self.assertEqual(json.loads(self.output.read_text())["state"], "unavailable")

    def test_diagnostic_write_failure_keeps_signal_exit_status(self):
        self.output.write_text("existing")
        result = subprocess.run([sys.executable, "-I", "-B", str(SOURCE), str(self.output),
                                 sys.executable, "-c", "import os; os.kill(os.getpid(), 15)"],
                                env=self.env, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 143, result.stderr)
        self.assertEqual(self.output.read_text(), "existing")


if __name__ == "__main__":
    unittest.main()
