"""Check that ingestion loads, stops and audits as designed.

Every value in these tests is made up. No row comes from the supplied dataset.
"""

import json
from pathlib import Path

import duckdb
import pytest

from medsurance.cli import main
from medsurance.ingestion.source import SOURCE_COLUMNS, IngestionError
from medsurance.ingestion.staging import TableSummary, ingest, load_table

CONDITIONS_HEADER = "START,STOP,PATIENT,ENCOUNTER,CODE,DESCRIPTION"


def write_source(folder: Path) -> Path:
    """Write a valid folder with one made-up row in each file."""
    folder.mkdir(parents=True)
    for table, columns in SOURCE_COLUMNS.items():
        row = ",".join(f"{column.lower()}-1" for column in columns)
        (folder / f"{table}.csv").write_text(
            f"{','.join(columns)}\n{row}\n", encoding="utf-8"
        )
    return folder


@pytest.fixture
def source(tmp_path: Path) -> Path:
    """Return a valid source folder."""
    return write_source(tmp_path / "source")


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    """Return a workspace path that does not exist yet."""
    return tmp_path / "workspace"


def write_conditions(source: Path, body: bytes) -> Path:
    """Replace the conditions file with the standard header and a body."""
    path = source / "conditions.csv"
    path.write_bytes(CONDITIONS_HEADER.encode() + b"\n" + body)
    return path


def read_audit(workspace: Path) -> list[dict[str, object]]:
    """Read the entries of the only audit file in the workspace."""
    [audit_path] = (workspace / "audits").iterdir()
    lines = audit_path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


def test_valid_folder_loads_and_leaves_no_staging(
    source: Path, workspace: Path
) -> None:
    """All four tables load, and the raw staging data is deleted."""
    summary = ingest(source, workspace)

    assert summary == {
        table: TableSummary(loaded=1, failed=0) for table in SOURCE_COLUMNS
    }
    assert list((workspace / "runs").iterdir()) == []
    assert read_audit(workspace) == []


def test_values_stay_text_with_a_record_number(source: Path) -> None:
    """Zeros, spaces and line breaks survive, and row order gives the number."""
    path = write_conditions(
        source, b'007,, p1 ,e1,0010,"two\nlines, one value"\n2,3,p2,e2,20,b\n'
    )

    with duckdb.connect() as connection:
        failures = load_table(connection, path, "conditions")
        rows = connection.execute(
            "SELECT * FROM conditions ORDER BY record_number"
        ).fetchall()

    assert failures == {}
    assert rows == [
        (1, "007", None, " p1 ", "e1", "0010", "two\nlines, one value"),
        (2, "2", "3", "p2", "e2", "20", "b"),
    ]


def test_reordered_columns_load_by_name(source: Path) -> None:
    """A different column order does not move values between columns."""
    path = source / "conditions.csv"
    path.write_text(
        "CODE,PATIENT,START,STOP,ENCOUNTER,DESCRIPTION\nc,p,s,t,e,d\n",
        encoding="utf-8",
    )

    with duckdb.connect() as connection:
        load_table(connection, path, "conditions")
        row = connection.execute(
            "SELECT CODE, PATIENT, START FROM conditions"
        ).fetchone()

    assert row == ("c", "p", "s")


def test_folder_name_is_not_a_wildcard(tmp_path: Path, workspace: Path) -> None:
    """Brackets in a folder name do not load a different folder."""
    source = write_source(tmp_path / "data[1]")
    decoy = write_source(tmp_path / "data1")
    write_conditions(decoy, b"")

    assert ingest(source, workspace)["conditions"].loaded == 1


@pytest.mark.parametrize(
    ("header", "code"),
    [
        ("START,STOP,PATIENT,ENCOUNTER,CODE", "MISSING_COLUMN"),
        (f"{CONDITIONS_HEADER},CODE", "DUPLICATE_COLUMN"),
        (f"{CONDITIONS_HEADER},Jane Fakename", "UNEXPECTED_COLUMN"),
        ("", "MISSING_COLUMN"),
    ],
)
def test_wrong_header_stops_the_run(
    source: Path, workspace: Path, header: str, code: str
) -> None:
    """A wrong header stops the run and does not repeat the header text."""
    (source / "conditions.csv").write_text(f"{header}\n", encoding="utf-8")

    with pytest.raises(IngestionError) as error:
        ingest(source, workspace)

    assert error.value.code == code
    assert "Fakename" not in str(error.value)
    assert list((workspace / "runs").iterdir()) == []
    assert not (workspace / "audits").exists()


def test_missing_file_stops_the_run(source: Path, workspace: Path) -> None:
    """All four files are required."""
    (source / "observations.csv").unlink()

    with pytest.raises(IngestionError) as error:
        ingest(source, workspace)

    assert error.value.code == "MISSING_FILE"


def test_only_the_patients_file_needs_rows(source: Path, workspace: Path) -> None:
    """An empty clinical file is valid. An empty patients file is not."""
    write_conditions(source, b"")
    assert ingest(source, workspace)["conditions"].loaded == 0

    header = ",".join(SOURCE_COLUMNS["patients"])
    (source / "patients.csv").write_text(f"{header}\n", encoding="utf-8")
    with pytest.raises(IngestionError) as error:
        ingest(source, workspace)

    assert error.value.code == "NO_PATIENTS"


def test_workspace_inside_the_source_stops_the_run(source: Path) -> None:
    """The run never writes into the source folder."""
    with pytest.raises(IngestionError) as error:
        ingest(source, source / "workspace")

    assert error.value.code == "WORKSPACE_IN_SOURCE"
    assert not (source / "workspace").exists()


def test_source_change_during_the_run_stops_it(
    source: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file that changes while it loads makes the run fail."""

    def load_then_change(
        connection: duckdb.DuckDBPyConnection, path: Path, table: str
    ) -> dict[int, list[str]]:
        failures = load_table(connection, path, table)
        with path.open("a", encoding="utf-8") as file:
            file.write("\n")
        return failures

    monkeypatch.setattr("medsurance.ingestion.staging.load_table", load_then_change)

    with pytest.raises(IngestionError) as error:
        ingest(source, workspace)

    assert error.value.code == "SOURCE_CHANGED"


@pytest.mark.parametrize("line_end", [b"\n", b"\r\n"])
def test_broken_rows_are_audited_without_values(
    source: Path, workspace: Path, line_end: bytes
) -> None:
    """Each broken row gets one entry that locates it and shows no value."""
    path = write_conditions(
        source,
        b'1,2,p,e,c,"two\nlines"\n'
        b"Fakename-many,\xff,p,e,c,d,extra,more\n"
        b"Fakename-few,2\n"
        b"Fakename-\xff,2,p,e,c,d\n"
        b"1,2,p,e,c,last\n",
    )
    path.write_bytes(path.read_bytes().replace(b"\n", line_end))

    summary = ingest(source, workspace)

    assert summary["conditions"] == TableSummary(loaded=2, failed=3)
    entries = read_audit(workspace)
    assert [entry["reason_codes"] for entry in entries] == [
        ["INVALID_ENCODING", "TOO_MANY_COLUMNS"],
        ["MISSING_COLUMNS"],
        ["INVALID_ENCODING"],
    ]
    content = path.read_bytes()
    for entry in entries:
        assert set(entry) == {
            "run_id",
            "source",
            "locator_type",
            "locator",
            "disposition",
            "reason_codes",
            "rule_version",
        }
        assert entry["source"] == "conditions.csv"
        assert entry["disposition"] == "PARSE_FAILED"
        assert isinstance(entry["locator"], int)
        assert content[entry["locator"] :].startswith(b"Fakename")
    assert "Fakename" not in json.dumps(entries)


@pytest.mark.parametrize(
    "body",
    [
        b'1,2,Fakename,e,c,"never closed\n1,2,p,e,c,d\n1,2,p,e,c,d\n',
        b'1,2,Fakename,e,c,"bad"quote\n1,2,p,e,c,d\n',
    ],
)
def test_quote_error_stops_the_run(
    source: Path,
    workspace: Path,
    body: bytes,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Row limits are unknown after a quote error, so nothing is accepted."""
    write_conditions(source, body)

    exit_code = main(["ingest", "--source", str(source), "--workspace", str(workspace)])

    output = capsys.readouterr()
    assert exit_code == 1
    assert output.err.startswith("Error AMBIGUOUS_ROWS: ")
    assert "Fakename" not in output.out + output.err
    assert str(source) not in output.out + output.err
    assert list((workspace / "runs").iterdir()) == []


def test_command_prints_counts_only(
    source: Path, workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The command reports the rows of each file and no path."""
    write_conditions(source, b"1,2,p,e,c,d\nshort\n")

    exit_code = main(["ingest", "--source", str(source), "--workspace", str(workspace)])

    assert exit_code == 0
    assert capsys.readouterr().out.splitlines() == [
        "patients: 1 loaded, 0 failed",
        "conditions: 1 loaded, 1 failed",
        "medications: 1 loaded, 0 failed",
        "observations: 1 loaded, 0 failed",
    ]


def test_unusable_workspace_shows_no_path(
    source: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A file access problem gives a safe message without a path."""
    workspace = tmp_path / "workspace"
    workspace.write_text("a file, not a folder", encoding="utf-8")

    exit_code = main(["ingest", "--source", str(source), "--workspace", str(workspace)])

    output = capsys.readouterr()
    assert exit_code == 1
    assert output.err.startswith("Error FILE_ACCESS: ")
    assert str(tmp_path) not in output.err


def test_database_failure_shows_no_detail(
    source: Path,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A database failure outside the CSV load also gives a safe message."""

    def fail(*_: object) -> None:
        raise duckdb.IOException("Fakename in a private path")

    monkeypatch.setattr("medsurance.ingestion.staging.duckdb.connect", fail)

    exit_code = main(["ingest", "--source", str(source), "--workspace", str(workspace)])

    output = capsys.readouterr()
    assert exit_code == 1
    assert output.err.startswith("Error FILE_ACCESS: ")
    assert "Fakename" not in output.err
