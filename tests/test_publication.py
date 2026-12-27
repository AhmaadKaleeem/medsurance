"""Break a run at each point and check that the old dataset stays active.

Every value in these tests is made up. No row comes from the supplied dataset.
"""

import hashlib
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import duckdb
import pytest
from sources import write_source, write_table

from medsurance.ingestion import staging
from medsurance.ingestion.source import IngestionError
from medsurance.ingestion.staging import ingest
from medsurance.storage import workspace as storage
from medsurance.storage.candidate import PUBLISHED_ROWS, build_candidate
from medsurance.storage.workspace import (
    file_lock,
    open_snapshot,
    publish,
    remove_stale_runs,
)


@pytest.fixture
def source(tmp_path: Path) -> Path:
    """Return a valid source folder with one patient."""
    return write_source(tmp_path / "source")


@pytest.fixture
def workspace(source: Path, tmp_path: Path) -> Path:
    """Return a workspace with an active dataset. The source then has two patients."""
    path = tmp_path / "workspace"
    ingest(source, path)
    write_table(source, "patients", [{}, {"Id": "p2"}])
    return path


def count_patients(workspace: Path) -> int:
    """Count the patients in the active dataset: 1 is the old one, 2 the new one."""
    with open_snapshot(workspace) as connection:
        [(count,)] = connection.execute("SELECT count(*) FROM patients").fetchall()
    assert isinstance(count, int)
    return count


def check_old_dataset_stays(workspace: Path) -> None:
    """Check that the old dataset is active and that no other file is left."""
    assert count_patients(workspace) == 1
    assert list((workspace / "runs").iterdir()) == []
    assert len(list((workspace / "snapshots").iterdir())) == 1


def test_new_dataset_replaces_the_old_one(source: Path, workspace: Path) -> None:
    """A good run becomes active, and the old dataset and private files go."""
    before = {path: hashlib.sha256(path.read_bytes()) for path in source.iterdir()}
    ingest(source, workspace)
    assert count_patients(workspace) == 2
    assert list((workspace / "runs").iterdir()) == []
    assert len(list((workspace / "snapshots").iterdir())) == 1
    for path, digest in before.items():
        assert hashlib.sha256(path.read_bytes()).digest() == digest.digest()


PATIENTS = PUBLISHED_ROWS["patients"]


@pytest.mark.parametrize(
    ("table", "query"),
    [
        pytest.param("conditions", "SELECT * FROM candidate.conditions", id="lost-row"),
        pytest.param(
            "patients",
            PATIENTS.replace("alias, name_alias", "repeat('a', 64), name_alias"),
            id="repeated-patient",
        ),
        pytest.param(
            "conditions",
            PUBLISHED_ROWS["conditions"].replace("patient.alias", "repeat('a', 64)"),
            id="unknown-patient",
        ),
        pytest.param(
            "patients",
            PATIENTS.replace("alias, name_alias", "raw_id, name_alias"),
            id="raw-identity",
        ),
        pytest.param(
            "medications",
            PUBLISHED_ROWS["medications"].replace("generic_name", "'Fakename'"),
            id="unreviewed-text",
        ),
        pytest.param(
            "medications",
            PUBLISHED_ROWS["medications"].replace(
                "start_date + offset_days, stop", "NULL, stop"
            ),
            id="missing-date",
        ),
        pytest.param(
            "patients",
            f"{PATIENTS}; CREATE TABLE candidate.links AS FROM patient_aliases",
            id="identity-mapping",
        ),
    ],
)
def test_bad_candidate_is_rolled_back(
    source: Path,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    table: str,
    query: str,
) -> None:
    """Each check before the commit stops a candidate that breaks its rule."""
    assert query != PUBLISHED_ROWS[table]
    monkeypatch.setitem(PUBLISHED_ROWS, table, query)
    with pytest.raises(IngestionError) as error:
        ingest(source, workspace)
    assert error.value.code == "CANDIDATE_INVALID"
    assert "Fakename" not in str(error.value)
    check_old_dataset_stays(workspace)


def test_raw_identity_in_the_form_of_an_alias_is_found(
    source: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A source ID can look like an alias, so the values are compared too."""
    looks_like_alias = "ab" * 32
    write_table(source, "patients", [{}, {"Id": looks_like_alias}])
    monkeypatch.setitem(
        PUBLISHED_ROWS,
        "patients",
        PATIENTS.replace(
            "alias, name_alias",
            f"if(raw_id = '{looks_like_alias}', raw_id, alias), name_alias",
        ),
    )
    with pytest.raises(IngestionError) as error:
        ingest(source, workspace)
    assert error.value.code == "CANDIDATE_INVALID"
    check_old_dataset_stays(workspace)


@pytest.mark.parametrize(
    ("function", "moment"),
    [
        ("staging.create_alias_tables", "before"),
        ("staging.create_alias_tables", "after"),
        ("staging.build_candidate", "before"),
        ("staging.build_candidate", "after"),
        ("staging.publish", "before"),
        ("workspace.write_whole", "before"),
    ],
)
def test_failure_around_each_step_keeps_the_old_dataset(
    source: Path,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    function: str,
    moment: str,
) -> None:
    """An error before active.json changes leaves the old dataset active."""
    module, name = function.split(".")
    owner = {"staging": staging, "workspace": storage}[module]
    real = getattr(owner, name)

    def fail(*arguments: object, **options: object) -> None:
        if moment == "after":
            real(*arguments, **options)
        raise OSError

    monkeypatch.setattr(owner, name, fail)
    with pytest.raises(OSError):
        ingest(source, workspace)
    check_old_dataset_stays(workspace)


KILL_SCRIPT = """
import os, sys
from pathlib import Path
from medsurance.ingestion import staging
from medsurance.storage import workspace
from pathlib import Path

module = {"staging": staging, "workspace": workspace, "path": Path}[sys.argv[3]]
real = getattr(module, sys.argv[4])

def stop(*arguments, **options):
    if sys.argv[5] == "after":
        real(*arguments, **options)
    os._exit(9)

setattr(module, sys.argv[4], stop)
staging.ingest(Path(sys.argv[1]), Path(sys.argv[2]))
"""


@pytest.mark.parametrize(
    ("module", "function", "moment", "patients"),
    [
        ("staging", "validate", "after", 1),
        ("staging", "build_candidate", "after", 1),
        # The file is in place, but active.json still names the old dataset.
        ("workspace", "write_whole", "before", 1),
        ("path", "replace", "before", 1),
        ("path", "replace", "after", 2),
    ],
)
def test_killed_process_leaves_one_whole_dataset(
    source: Path,
    workspace: Path,
    module: str,
    function: str,
    moment: str,
    patients: int,
) -> None:
    """A process that dies runs no cleanup. The next run still works."""
    command = [sys.executable, "-c", KILL_SCRIPT, str(source), str(workspace)]
    stopped = subprocess.run([*command, module, function, moment], check=False)
    assert stopped.returncode == 9
    assert count_patients(workspace) == patients
    # The private files stay for now. The system freed both locks.
    [left] = (workspace / "runs").iterdir()
    os.utime(left / "run.lock", (0, 0))

    ingest(source, workspace)
    assert count_patients(workspace) == 2
    assert list((workspace / "runs").iterdir()) == []
    assert len(list((workspace / "snapshots").iterdir())) == 1


def test_publication_waits_for_a_reader(
    source: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A reader keeps its dataset until it is done. Then the new one goes live."""
    built, reading = threading.Event(), threading.Event()

    def publish_during_read(*arguments: Any) -> None:  # noqa: ANN401
        built.set()
        assert reading.wait(20)
        publish(*arguments)

    monkeypatch.setattr(staging, "publish", publish_during_read)
    run = threading.Thread(target=ingest, args=(source, workspace))
    run.start()
    assert built.wait(20)
    with open_snapshot(workspace) as connection:
        reading.set()
        run.join(1)
        assert run.is_alive()
        query = "SELECT count(*) FROM patients JOIN conditions USING (patient_id)"
        assert connection.execute(query).fetchall() == [(1,)]
    run.join(20)
    assert not run.is_alive()
    assert count_patients(workspace) == 2


def test_lock_admits_many_readers_or_one_publisher(tmp_path: Path) -> None:
    """Readers share the lock. A publisher is alone."""
    path = tmp_path / "publish.lock"
    with file_lock(path, shared=True), file_lock(path, shared=True, timeout=0):
        with pytest.raises(IngestionError) as error, file_lock(path, timeout=0):
            pass
        assert error.value.code == "WORKSPACE_BUSY"
    with (
        file_lock(path),
        pytest.raises(IngestionError),
        file_lock(path, shared=True, timeout=0),
    ):
        pass


def test_read_only_lock_file_is_refused(tmp_path: Path) -> None:
    """SQLite gives no error for such a file, but two publishers could then run."""
    path = tmp_path / "publish.lock"
    path.touch()
    path.chmod(0o444)
    with pytest.raises(IngestionError) as error, file_lock(path):
        pass
    assert error.value.code == "WORKSPACE_BUSY"
    path.chmod(0o666)


def test_raw_data_is_gone_before_publication(
    source: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """At publication, only the candidate and the empty lock files are left."""
    found: list[str] = []

    def look(*arguments: Any) -> None:  # noqa: ANN401
        found.extend(path.name for path in (workspace / "runs").glob("*/*"))
        publish(*arguments)

    monkeypatch.setattr(staging, "publish", look)
    ingest(source, workspace)
    assert sorted(found) == [
        "candidate.duckdb",
        "run.lock",
        "run.lock-journal",
    ]


@pytest.mark.skipif(sys.platform != "win32", reason="Other systems delete open files.")
def test_locked_raw_file_stops_publication(
    source: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If Windows cannot delete the raw data, the new dataset does not go live."""
    handles = []

    def keep_open(*arguments: Any, **options: Any) -> None:  # noqa: ANN401
        build_candidate(*arguments, **options)
        [raw_folder] = (workspace / "runs").glob("*/raw-*")
        handles.append((raw_folder / "note").open("w"))

    monkeypatch.setattr(staging, "build_candidate", keep_open)
    with pytest.raises(OSError):
        ingest(source, workspace)
    handles[0].close()
    assert count_patients(workspace) == 1


@pytest.mark.skipif(sys.platform != "win32", reason="Other systems delete open files.")
def test_locked_file_after_publication_is_not_a_failure(
    source: Path,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The new dataset is active, so a file that stays gives only a warning."""
    handles = []

    def keep_open(*arguments: Any) -> None:  # noqa: ANN401
        publish(*arguments)
        [run_folder] = (workspace / "runs").iterdir()
        handles.append((run_folder / "note").open("w"))

    monkeypatch.setattr(staging, "publish", keep_open)
    ingest(source, workspace)
    handles[0].close()
    assert count_patients(workspace) == 2
    assert "could not be deleted" in caplog.text


@pytest.mark.skipif(sys.platform != "win32", reason="Other systems delete open files.")
def test_failed_cleanup_is_tried_again_by_the_next_run(tmp_path: Path) -> None:
    """A failed try must not make the folder look new for another 24 hours."""
    folder = make_run(tmp_path, "run-stale001", 25)
    with (folder / "raw-files" / "staging.duckdb").open():
        remove_stale_runs(tmp_path)
        assert folder.exists()
    remove_stale_runs(tmp_path)
    assert not folder.exists()


def test_missing_dataset_is_reported(tmp_path: Path) -> None:
    """A workspace without a dataset gives a clear error and makes no file."""
    with pytest.raises(IngestionError) as error, open_snapshot(tmp_path):
        pass
    assert error.value.code == "NO_DATASET"
    assert list(tmp_path.iterdir()) == []


def test_damaged_pointer_is_reported_and_repaired(
    source: Path, workspace: Path
) -> None:
    """A damaged active.json gives readers a safe error. The next run replaces it."""
    for content in ("[1]", "{}", "text"):
        (workspace / "active.json").write_text(content, encoding="utf-8")
        with pytest.raises(IngestionError) as error, open_snapshot(workspace):
            pass
        assert error.value.code == "WORKSPACE_DAMAGED"
    ingest(source, workspace)
    assert count_patients(workspace) == 2


def test_damaged_lock_file_gives_a_safe_error(source: Path, workspace: Path) -> None:
    """A lock file that is not a database gives a clear error, not a traceback."""
    (workspace / "publish.lock").write_bytes(b"not a database" * 100)
    with pytest.raises(IngestionError) as error:
        ingest(source, workspace)
    assert error.value.code == "WORKSPACE_BUSY"


@pytest.mark.parametrize("lost", ["active.json", "key-check.txt"])
def test_changed_key_is_found_when_another_file_is_lost(
    source: Path, workspace: Path, lost: str
) -> None:
    """A partial restore must not give each patient a new alias."""
    (workspace / lost).unlink()
    (workspace / "secrets" / "key.bin").write_bytes(bytes(32))
    with pytest.raises(IngestionError) as error:
        ingest(source, workspace)
    assert error.value.code == "KEY_CHANGED"
    assert len(list((workspace / "snapshots").iterdir())) == 1


def test_run_stopped_after_the_key_was_made_can_start_again(
    source: Path, tmp_path: Path
) -> None:
    """A process can stop between the key and its check value. Then keep the key."""
    (tmp_path / "new" / "secrets").mkdir(parents=True)
    (tmp_path / "new" / "secrets" / "key.bin").write_bytes(bytes(range(32)))
    ingest(source, tmp_path / "new")
    key = (tmp_path / "new" / "secrets" / "key.bin").read_bytes()
    assert key == bytes(range(32))


@pytest.mark.parametrize(
    ("content", "code"),
    [(None, "KEY_MISSING"), (b"short", "KEY_CHANGED"), (bytes(32), "KEY_CHANGED")],
)
def test_lost_or_changed_key_stops_the_run(
    source: Path, workspace: Path, content: bytes | None, code: str
) -> None:
    """The run never makes a new key for old data, because each alias would change."""
    key_path = workspace / "secrets" / "key.bin"
    key_path.unlink()
    if content is not None:
        key_path.write_bytes(content)
    with pytest.raises(IngestionError) as error:
        ingest(source, workspace)
    assert error.value.code == code
    assert key_path.exists() == (content is not None)
    check_old_dataset_stays(workspace)


def test_key_is_only_in_its_private_file(source: Path, tmp_path: Path) -> None:
    """The key is 32 random bytes and is in no other file."""
    keys = []
    for name in ("one", "two"):
        workspace = tmp_path / name
        ingest(source, workspace)
        key = (workspace / "secrets" / "key.bin").read_bytes()
        assert len(key) == 32
        keys.append(key)
        for path in workspace.rglob("*"):
            if path.is_file() and path.name != "key.bin":
                content = path.read_bytes()
                assert key not in content
                assert key.hex().encode() not in content
    assert keys[0] != keys[1]


@pytest.mark.skipif(sys.platform != "win32", reason="This reads Windows access rights.")
def test_other_users_cannot_open_the_key_or_the_dataset(
    source: Path, tmp_path: Path
) -> None:
    """The private files stay private in a workspace that other users can open."""
    users = "*S-1-5-32-545"
    workspace = tmp_path / "shared"
    workspace.mkdir()
    subprocess.run(
        ["icacls", str(workspace), "/grant", f"{users}:(OI)(CI)M"],
        check=True,
        capture_output=True,
    )
    ingest(source, workspace)
    [snapshot] = (workspace / "snapshots").iterdir()
    key_path = workspace / "secrets" / "key.bin"
    for path in (key_path.parent, key_path, snapshot.parent, snapshot):
        found = subprocess.run(
            ["icacls", str(path), "/findsid", users],
            check=True,
            capture_output=True,
            text=True,
        )
        assert path.name not in found.stdout


def make_run(workspace: Path, name: str, hours: float, *, lock: bool = True) -> Path:
    """Make a run folder that a stopped process could leave."""
    folder = workspace / "runs" / name
    (folder / "raw-files").mkdir(parents=True)
    (folder / "raw-files" / "staging.duckdb").write_bytes(b"raw")
    if lock:
        moment = time.time() - hours * 60 * 60
        (folder / "run.lock").touch()
        os.utime(folder / "run.lock", (moment, moment))
    return folder


def test_only_old_stopped_runs_are_deleted(tmp_path: Path) -> None:
    """New runs, active runs and folders of the user stay."""
    stale = make_run(tmp_path, "run-stale001", 25)
    recent = make_run(tmp_path, "run-recent01", 23)
    active = make_run(tmp_path, "run-active01", 25)
    no_lock = make_run(tmp_path, "run-nolock01", 25, lock=False)
    user_folder = make_run(tmp_path, "run-my-old-notes", 25)
    with file_lock(active / "run.lock"):
        remove_stale_runs(tmp_path)
    assert not stale.exists()
    for folder in (recent, active, no_lock, user_folder):
        assert (folder / "raw-files" / "staging.duckdb").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Junctions exist on Windows only.")
def test_cleanup_does_not_follow_a_junction(tmp_path: Path) -> None:
    """A link in the runs folder must not delete a folder somewhere else."""
    target = make_run(tmp_path / "elsewhere", "run-target01", 25)
    link = tmp_path / "runs" / "run-linked01"
    link.parent.mkdir()
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(target)],
        check=True,
        capture_output=True,
    )
    remove_stale_runs(tmp_path)
    assert (target / "raw-files" / "staging.duckdb").exists()


def test_failed_cleanup_is_reported_and_does_not_stop_a_run(
    source: Path,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """An old file that cannot be deleted gives a warning without a path."""
    make_run(workspace, "run-stale001", 25)

    def fail(path: Path) -> None:
        raise PermissionError

    monkeypatch.setattr("shutil.rmtree", fail)
    remove_stale_runs(workspace)
    assert "could not be deleted" in caplog.text
    assert str(workspace) not in caplog.text


def test_other_files_beside_the_datasets_stay(source: Path, workspace: Path) -> None:
    """Publication deletes the old dataset, and no file of the user."""
    copy = workspace / "snapshots" / "my-copy.duckdb"
    copy.write_bytes(b"user file")
    ingest(source, workspace)
    assert copy.read_bytes() == b"user file"


def test_two_runs_at_once_leave_one_dataset(source: Path, workspace: Path) -> None:
    """Two processes publish one after the other."""
    command = [sys.executable, "-m", "medsurance", "ingest", "--source", str(source)]
    runs = [
        subprocess.Popen(
            [*command, "--workspace", str(workspace)], stdout=subprocess.DEVNULL
        )
        for _ in range(2)
    ]
    assert [run.wait(60) for run in runs] == [0, 0]
    assert count_patients(workspace) == 2
    assert len(list((workspace / "snapshots").iterdir())) == 1


def test_open_dataset_cannot_be_written(workspace: Path) -> None:
    """The connection for readers refuses a change."""
    with open_snapshot(workspace) as connection, pytest.raises(duckdb.Error):
        connection.execute("CREATE TABLE extra (value INTEGER)")
