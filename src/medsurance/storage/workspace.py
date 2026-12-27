"""Own the files in the workspace: the lock, the key, the datasets and old runs.

publish.lock              one publisher, or any number of readers
active.json               the name of the dataset that readers use
secrets/key.bin           the secret key for the aliases
key-check.txt             shows a changed key, and does not reveal the key
snapshots/run-*.duckdb    the published dataset
runs/run-*/               private files of a run in progress
"""

import json
import logging
import os
import secrets
import shutil
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

import duckdb

from medsurance.ingestion.source import IngestionError
from medsurance.privacy.aliases import NAMESPACE, make_alias

KEY_BYTES = 32
STALE_SECONDS = 24 * 60 * 60

# A reader needs only its own database. Two readers in one process share one DuckDB
# instance, so each reader must use the same settings.
READER_SETTINGS: dict[str, str | bool | int | float | list[str]] = {
    "enable_external_access": False,
    "autoinstall_known_extensions": False,
    "autoload_known_extensions": False,
    "allow_community_extensions": False,
    "python_enable_replacements": False,
    "memory_limit": "2GB",
    "max_temp_directory_size": "0KB",  # Never write patient data to a temporary file.
    "lock_configuration": True,
}


@contextmanager
def file_lock(
    path: Path, *, shared: bool = False, timeout: float = 30
) -> Iterator[None]:
    """Hold a lock between processes. The system frees it if the process stops.

    SQLite is part of Python and locks a file in the same way on each system. The
    lock file holds no data.

    Raises:
        IngestionError: Another process keeps the lock for longer than the timeout.
    """
    try:
        lock = sqlite3.connect(path, timeout=timeout, isolation_level=None)
    except sqlite3.DatabaseError:
        raise busy_error() from None
    with closing(lock):
        try:
            if shared:
                lock.execute("BEGIN")
                lock.execute("SELECT * FROM sqlite_master").fetchall()
            else:
                lock.execute("BEGIN EXCLUSIVE")
                # For a read-only file, SQLite takes no lock and gives no error. This
                # change does give an error. It is never saved.
                lock.execute("PRAGMA user_version = 1")
        except sqlite3.DatabaseError:
            raise busy_error() from None
        yield


def busy_error() -> IngestionError:
    """Return the error for a lock that is not available."""
    return IngestionError(
        "WORKSPACE_BUSY",
        "The workspace is in use, or its lock file is damaged or not accessible. "
        "Try again later.",
    )


def read_active(path: Path) -> str:
    """Return the name of the active dataset.

    Raises:
        IngestionError: The file was changed by something else.
    """
    try:
        return f"{json.loads(path.read_text(encoding='utf-8'))['snapshot_id']}"
    except (KeyError, TypeError, ValueError):
        raise IngestionError(
            "WORKSPACE_DAMAGED",
            "The active.json file in the workspace is damaged. A new run replaces it.",
        ) from None


def write_whole(path: Path, content: bytes) -> None:
    """Write a file so that a reader sees all of the content or none of it."""
    temporary = path.with_suffix(".tmp")
    with temporary.open("wb") as file:
        file.write(content)
        file.flush()
        os.fsync(file.fileno())
    temporary.replace(path)


def load_key(workspace: Path) -> bytes:
    """Return the secret key. Create it only in a workspace that never had one.

    Raises:
        IngestionError: The key is missing, damaged or not the one used before.
    """
    key_path = workspace / "secrets" / "key.bin"
    check_path = workspace / "key-check.txt"
    with file_lock(workspace / "publish.lock"):
        used = check_path.exists() or (workspace / "snapshots").exists()
        if not key_path.exists():
            if used:
                raise IngestionError(
                    "KEY_MISSING",
                    "The secret key of this workspace is missing. Restore it, "
                    "or use a new workspace. A new key would change every alias.",
                )
            # Mode 0o700 lets only the owner and administrators open the folder.
            key_path.parent.mkdir(mode=0o700, exist_ok=True)
            write_whole(key_path, secrets.token_bytes(KEY_BYTES))
        key = key_path.read_bytes()
        # An alias of a fixed word is the same only for the same key.
        check = make_alias(key, NAMESPACE, "key-check").encode()
        if not used:
            write_whole(check_path, check)
        if (
            len(key) != KEY_BYTES
            or not check_path.exists()
            or check_path.read_bytes() != check
        ):
            raise IngestionError(
                "KEY_CHANGED",
                "The secret key does not match this workspace. "
                "Restore secrets/key.bin and key-check.txt.",
            )
    return key


def publish(workspace: Path, candidate: Path, snapshot_id: str) -> None:
    """Make a finished candidate the active dataset.

    Readers use the old dataset until active.json is replaced in one step.
    """
    snapshots = workspace / "snapshots"
    snapshot = snapshots / f"{snapshot_id}.duckdb"
    with file_lock(workspace / "publish.lock"):
        snapshots.mkdir(mode=0o700, exist_ok=True)
        candidate.rename(snapshot)
        try:
            write_whole(
                workspace / "active.json",
                json.dumps({"snapshot_id": snapshot_id}).encode(),
            )
        except OSError:
            snapshot.unlink()
            raise
        # The lock proves that no reader is active. Windows does not protect an open
        # DuckDB file from deletion.
        for old in snapshots.glob("run-????????.duckdb"):
            if old != snapshot:
                delete_old(old)


@contextmanager
def open_snapshot(workspace: Path) -> Iterator[duckdb.DuckDBPyConnection]:
    """Open the active dataset for reading. No run can delete it before the exit.

    Raises:
        IngestionError: There is no dataset, or a publication takes too long.
    """
    active_path = workspace / "active.json"
    if not active_path.is_file():
        raise IngestionError("NO_DATASET", "The workspace has no published dataset.")
    with file_lock(workspace / "publish.lock", shared=True):
        name = read_active(active_path)
        with duckdb.connect(
            workspace / "snapshots" / f"{name}.duckdb",
            read_only=True,
            config=READER_SETTINGS,
        ) as connection:
            yield connection


def remove_stale_runs(workspace: Path) -> None:
    """Delete the private files that a stopped run left more than 24 hours ago.

    This runs at the start of each ingestion. Deletion at an exact time, with the
    program closed, needs a scheduled task of the operating system.
    """
    for run_folder in (workspace / "runs").glob("run-????????"):
        lock_path = run_folder / "run.lock"
        if run_folder.is_symlink() or run_folder.is_junction():
            continue
        try:
            started = lock_path.stat().st_mtime
        except OSError:
            # Only a run makes this lock file, so another folder is never deleted.
            continue
        if time.time() - started < STALE_SECONDS:
            continue
        try:
            with file_lock(lock_path, timeout=0):
                pass
        except IngestionError:
            # The run is still active.
            continue
        delete_old(run_folder)


def delete_old(path: Path) -> None:
    """Delete a dataset or run folder. If that fails, a later run tries again.

    The deletion of a folder stops at the first error. The raw data comes before
    run.lock in the folder, so remove_stale_runs can still find what is left.
    """
    try:
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
    except OSError:
        logging.getLogger(__name__).warning(
            "An old private file could not be deleted. A later run tries again."
        )
