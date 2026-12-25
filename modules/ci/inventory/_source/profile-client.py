# SPDX-License-Identifier: Apache-2.0
"""One-shot, diagnostic-only receiver for the Nix clients started by sbomnix."""

import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from socketserver import TCPServer


PILOT_REF = "refs/heads/codex/staging/otel-pilot"
PILOT = {
    "GITHUB_ACTIONS": "true",
    "GITHUB_REPOSITORY": "closure-labs/maestro",
    "GITHUB_EVENT_NAME": "workflow_dispatch",
    "GITHUB_JOB": "qualification",
    "GITHUB_REF": PILOT_REF,
    "GITHUB_WORKFLOW_REF": f"closure-labs/maestro/.github/workflows/ci.yml@{PILOT_REF}",
    "MAESTRO_CI_MEASURE_PHASE": "inventory",
    "QUALIFICATION_MODE": "qualify-media",
}
NAMES = frozenset({
    "nix", "nix-env", "nix-store", "nix eval", "nix build", "nix path-info",
    "nix derivation show", "nix show-derivation", "nix flake metadata",
    "BuildInstallables", "CopySourcePath", "EvaluateFlakeDerivationOutput",
    "Build", "Substitute", "QueryPathInfo", "CopyPath", "FileTransfer",
    "FetchTree", "PostBuildHook", "GET", "HEAD", "POST",
})
MAX_BATCH = 1024 * 1024
MAX_BYTES = 64 * MAX_BATCH
MAX_SPANS = 100_000


def enabled(env):
    if any(env.get(key) != value for key, value in PILOT.items()):
        return False
    try:
        inputs = json.loads(Path(env["GITHUB_EVENT_PATH"]).read_bytes())["inputs"]
        return inputs in (
            {"validate_only": "false", "force_artifact": "true", "release_candidate": "false"},
            {"validate_only": False, "force_artifact": True, "release_candidate": False},
        ) and all(type(value) in (str, bool) for value in inputs.values())
    except (OSError, KeyError, TypeError, ValueError, RecursionError):
        return False


def nanoseconds(value):
    # OTLP JSON encodes uint64 as a decimal string. Also accept integer JSON.
    if type(value) not in (int, str) or not 1 <= len(str(value)) <= 20:
        raise ValueError
    if not str(value).isascii() or not str(value).isdigit() or int(value) >= 2**64:
        raise ValueError
    return int(value)


class Summary:
    def __init__(self):
        self.remaining = MAX_BYTES
        self.seen = 0
        self.rejected = 0
        self.timings = {}

    def accept(self, data):
        for resource in json.loads(data)["resourceSpans"]:
            for scope in resource["scopeSpans"]:
                for span in scope["spans"]:
                    if self.seen >= MAX_SPANS:
                        raise ValueError
                    self.seen += 1
                    name = span["name"]
                    if name not in NAMES:
                        continue
                    duration = nanoseconds(span["endTimeUnixNano"]) - nanoseconds(span["startTimeUnixNano"])
                    if not 0 <= duration <= 360 * 60 * 10**9:  # qualification job timeout
                        raise ValueError
                    item = self.timings.setdefault(name, {"count": 0, "sumNs": 0, "maxNs": 0})
                    item["count"] += 1
                    item["sumNs"] += duration
                    item["maxNs"] = max(item["maxNs"], duration)


class Handler(BaseHTTPRequestHandler):
    timeout = 1

    def log_message(self, *args):
        pass  # Never print a request, including malformed requests.

    def do_POST(self):
        summary = self.server.summary
        try:
            size = int(self.headers["Content-Length"])
            if (self.path != "/v1/traces" or self.headers.get_content_type() != "application/json"
                    or len(self.headers.get_all("Content-Length")) != 1
                    or "Transfer-Encoding" in self.headers or "Content-Encoding" in self.headers
                    or not 0 < size <= min(MAX_BATCH, summary.remaining)):
                raise ValueError
            summary.remaining -= size
            data = self.rfile.read(size)
            if len(data) != size:
                raise ValueError
            summary.accept(data)
        except (KeyError, TypeError, ValueError, RecursionError, OSError):
            summary.rejected += 1
            self.send_error(400)
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")


class Receiver(TCPServer):
    timeout = 0.05

    def handle_error(self, *args):
        self.summary.rejected += 1  # No tracebacks with untrusted request data.

    def collect(self, stop):
        while not stop.is_set():
            self.handle_request()


def child_environment(env, port):
    child = {key: value for key, value in env.items()
             if not key.startswith("OTEL_") and key not in {
                 "TRACEPARENT", "TRACESTATE", "NIX_DEBUG_OTEL", "GH_TOKEN", "GITHUB_TOKEN",
             }}
    if port is not None:
        for key in ("NO_PROXY", "no_proxy"):
            child[key] = "127.0.0.1,localhost," + env.get(key, "")
        child.update(
            OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=f"http://127.0.0.1:{port}/v1/traces",
            OTEL_EXPORTER_OTLP_COMPRESSION="none",
            OTEL_TRACES_SAMPLER="always_on",
        )
    return child


def run(destination, command):
    if not enabled(os.environ):
        return subprocess.call(command)
    receiver = None
    port = None
    stop = threading.Event()
    try:
        receiver = Receiver(("127.0.0.1", 0), Handler)
        receiver.summary = Summary()
        thread = threading.Thread(target=receiver.collect, args=(stop,), daemon=True)
        thread.start()
        port = receiver.server_address[1]
    except (OSError, RuntimeError):
        pass  # Diagnostics unavailable. Still run the original tool exactly once.
    try:
        result = subprocess.call(command, env=child_environment(os.environ, port))
    finally:
        stop.set()
        if port is not None:
            thread.join(timeout=2)
        if receiver is not None:
            receiver.server_close()
    report = {"scope": "sbomnix-nix-client", "state": "unavailable"}
    if port is not None and not thread.is_alive():
        summary = receiver.summary
        report.update(state="observed" if summary.timings else "no-allowlisted-spans",
                      spansSeen=summary.seen, rejectedRequests=summary.rejected, timings=summary.timings)
    try:
        with destination.open("x", encoding="utf-8") as output:
            json.dump(report, output, sort_keys=True)
    except OSError:
        print("Nix client timings unavailable", file=sys.stderr)
    return result


if __name__ == "__main__":
    status = run(Path(sys.argv[1]), sys.argv[2:])
    sys.exit(128 - status if status < 0 else status)
