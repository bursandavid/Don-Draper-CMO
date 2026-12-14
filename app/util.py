"""Small shared helpers: subprocess, ffmpeg and fingerprints."""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


class CommandError(RuntimeError):
    pass


class JobBusy(RuntimeError):
    pass


@contextmanager
def job_lock(job_dir: Path):
    """Stops the CLI and the bot working on one job at once. The OS drops it if a run dies."""
    job_dir = Path(job_dir)
    job_dir.mkdir(parents=True, exist_ok=True)
    with open(job_dir / ".lock", "a+b") as handle:
        handle.seek(0)
        try:
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise JobBusy(f"Job {job_dir.name} is already running") from exc
        try:
            yield
        finally:
            if sys.platform == "win32":
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def run_cmd(cmd: list, timeout: int = 1800) -> str:
    args = [str(c) for c in cmd]
    try:
        done = subprocess.run(args, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout)
    except FileNotFoundError as exc:
        raise CommandError(f"'{args[0]}' is not installed or not on PATH") from exc
    except subprocess.TimeoutExpired as exc:
        raise CommandError(f"{Path(args[0]).name} timed out after {timeout}s") from exc
    if done.returncode != 0:
        raise CommandError(f"{Path(args[0]).name} failed ({done.returncode}): {done.stderr.strip()[-1500:]}")
    return done.stdout


def ffmpeg(*args, timeout: int = 1800) -> None:
    run_cmd(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args], timeout)


def fingerprint(*parts) -> str:
    blob = json.dumps(parts, sort_keys=True, default=str).encode()
    return hashlib.sha256(blob).hexdigest()[:16]


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()[:16]


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
