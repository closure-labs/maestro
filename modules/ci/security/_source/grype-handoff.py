# SPDX-License-Identifier: Apache-2.0
"""Carry a fresh Grype v6 install across two steps of one qualification job."""

import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import time


FILES = {"import.json": 64 * 1024, "vulnerability.db": 8 * 1024**3}


def require(condition):
    if not condition:
        raise ValueError("invalid Grype handoff")


def context():
    env = os.environ
    require(env["GITHUB_ACTIONS"] == "true" and env["GITHUB_JOB"] == "qualification"
            and env["GITHUB_REPOSITORY"] == "closure-labs/maestro")
    temp = Path(env["RUNNER_TEMP"])
    require(temp.is_absolute() and temp.is_dir())
    run, attempt, sha = (env[key] for key in ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "GITHUB_SHA"))
    require(re.fullmatch("[1-9][0-9]*", run) and re.fullmatch("[1-9][0-9]*", attempt)
            and re.fullmatch("[a-f0-9]{40}", sha))
    return temp, (run, attempt, sha, os.path.realpath(shutil.which("grype") or ""))


def seal(directory, job, nonce):
    # Grype's own database integrity and age checks still run at scan time.
    # Bind both hydrated bytes and import metadata independently to this job.
    info = directory.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()
            and stat.S_IMODE(info.st_mode) == 0o700 and set(os.listdir(directory)) == set(FILES))
    hashes = {}
    for name, limit in FILES.items():
        with os.fdopen(os.open(directory / name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as stream:
            info = os.fstat(stream.fileno())
            require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == os.getuid()
                    and 0 < info.st_size <= limit)
            hashes[name] = hashlib.file_digest(stream, "sha256").hexdigest()
    return hashlib.sha256(json.dumps([job, nonce, hashes], sort_keys=True).encode()).hexdigest()


def prefetch():
    temp, job = context()
    nonce = secrets.token_hex(16)
    with tempfile.TemporaryDirectory(dir=temp) as work:
        home = Path(work)
        config = home / "grype.yaml"
        config.write_text("{}\n")
        db = home / "db"
        # Never pass runner credentials, inherited Grype settings or workflow
        # command files to the downloader. Use a newly empty database directory.
        env = {key: os.environ[key] for key in ("SSL_CERT_FILE", "NIX_SSL_CERT_FILE") if key in os.environ}
        env.update(HOME=work, TMPDIR=work, GRYPE_DB_CACHE_DIR=str(db), GRYPE_DB_VALIDATE_AGE="true",
                   GRYPE_DB_MAX_ALLOWED_BUILT_AGE="48h", GRYPE_DB_AUTO_UPDATE="true",
                   GRYPE_DB_REQUIRE_UPDATE_CHECK="true", GRYPE_DB_VALIDATE_BY_HASH_ON_START="true")
        subprocess.run([job[-1], "--config", str(config), "db", "update"], cwd=work, env=env,
                       timeout=420, check=True)
        # Never transfer last_update_check. The scan must contact the feed again.
        export = home / "export"
        export.mkdir(mode=0o700)
        for name in FILES:
            (db / "6" / name).rename(export / name)
        digest = seal(export, job, nonce)
        export.rename(temp / ("maestro-grype-" + nonce))
        with open(os.environ["GITHUB_ENV"], "a", encoding="ascii") as out:
            print(f"MAESTRO_GRYPE_HANDOFF={nonce}:{digest}", file=out)


def claim(work):
    temp, job = context()
    token = re.fullmatch("([0-9a-f]{32}):([0-9a-f]{64})", os.environ["MAESTRO_GRYPE_HANDOFF"])
    require(token and work.parent.samefile(temp))
    nonce, digest = token.groups()
    # Atomically take the hint once. Only a fully verified directory can ever
    # become GRYPE_DB_CACHE_DIR/6. A rejected hint stays out of the scan path.
    claimed = work / "claimed"
    (temp / ("maestro-grype-" + nonce)).rename(claimed)
    require(secrets.compare_digest(digest, seal(claimed, job, nonce)))
    cache = work / "grype-db"
    cache.mkdir(mode=0o700)
    claimed.rename(cache / "6")


if __name__ == "__main__":
    start = time.monotonic()
    try:
        if sys.argv[1:] == ["prefetch"]:
            prefetch()
        elif len(sys.argv) == 3 and sys.argv[1] == "claim":
            claim(Path(sys.argv[2]))
        else:
            raise ValueError("unknown Grype handoff action")
    except (KeyError, OSError, ValueError, subprocess.SubprocessError):
        sys.exit("Grype handoff unavailable")
    print(f"Grype {sys.argv[1]} completed in {time.monotonic()-start:.2f}s", file=sys.stderr)
