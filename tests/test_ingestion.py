"""Check that ingestion loads, stops and audits as designed.

Every value in these tests is made up. No row comes from the supplied dataset.
"""

import json
import random
import re
import subprocess
import sys
from itertools import accumulate
from pathlib import Path

import duckdb
import pytest
from sources import write_source, write_table

from medsurance.cli import main
from medsurance.ingestion.source import (
    SOURCE_COLUMNS,
    IngestionError,
    RecordCheck,
    check_records,
    read_header,
)
from medsurance.ingestion.staging import TableSummary, ingest, load_table
from medsurance.validation.checks import Outcome

CONDITIONS_HEADER = "START,STOP,PATIENT,ENCOUNTER,CODE,DESCRIPTION"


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


def stage_conditions(path: Path) -> tuple[list[tuple[object, ...]], list[int]]:
    """Return the staged rows in record order, and the offsets of failed rows."""
    with duckdb.connect() as connection:
        check = load_table(
            connection, path, "conditions", read_header(path, "conditions"), path.parent
        )
        rows = connection.execute(
            "SELECT * FROM conditions ORDER BY record_number"
        ).fetchall()
    assert check.records == len(rows) + len(check.failures)
    return rows, [failure.start for failure in check.failures]


def read_audit(workspace: Path) -> list[dict[str, object]]:
    """Read the entries of the only audit file in the workspace."""
    [audit_path] = (workspace / "audits").glob("*/ingestion.jsonl")
    lines = audit_path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


def test_valid_folder_loads_and_leaves_no_staging(
    source: Path, workspace: Path
) -> None:
    """All four tables load, and the raw staging data is deleted."""
    summary = ingest(source, workspace)

    assert summary == {
        table: TableSummary(
            loaded=1, failed=0, outcome=Outcome(accepted=1, rejected=0, duplicates=0)
        )
        for table in SOURCE_COLUMNS
    }
    assert list((workspace / "runs").iterdir()) == []
    assert read_audit(workspace) == []


def test_values_stay_text_with_a_record_number(source: Path) -> None:
    """Zeros, spaces and line breaks survive, and row order gives the number."""
    path = write_conditions(
        source, b'007,, p1 ,e1,0010,"two\nlines, one value"\n2,3,p2,e2,20,b\n'
    )

    rows, failed = stage_conditions(path)

    assert failed == []
    assert rows == [
        (1, "007", None, " p1 ", "e1", "0010", "two\nlines, one value"),
        (2, "2", "3", "p2", "e2", "20", "b"),
    ]


@pytest.mark.parametrize(
    ("raw", "value"),
    [
        (b'""', ""),
        (b"", None),
        (b"NULL", "NULL"),
        (b"#1", "#1"),
        (b"\\", "\\"),
        (b"  a ", "  a "),
        (b'"a ""b"", c"', 'a "b", c'),
        (b'5" pipe', '5" pipe'),
        (b'x "a"', 'x "a"'),
        (b'" ""a"""', ' "a"'),
        (b'"a\n\n1,2,p,e,c,d\nb"', "a\n\n1,2,p,e,c,d\nb"),
    ],
)
def test_raw_values_are_not_changed(
    source: Path, raw: bytes, value: str | None
) -> None:
    """Quotes, blanks and literal characters load as the file gives them."""
    path = write_conditions(source, b"1,2," + raw + b",e,c,d\n")

    assert stage_conditions(path) == ([(1, "1", "2", value, "e", "c", "d")], [])


def test_reordered_columns_load_by_name(source: Path) -> None:
    """A different column order does not move values between columns."""
    path = source / "conditions.csv"
    path.write_text(
        "CODE,PATIENT,START,STOP,ENCOUNTER,DESCRIPTION\nc,p,s,t,e,d\n",
        encoding="utf-8",
    )

    assert stage_conditions(path)[0] == [(1, "s", "t", "p", "e", "c", "d")]


def test_extra_columns_stay_in_staging_under_neutral_names(source: Path) -> None:
    """Rows that differ only in an extra column stay different."""
    path = source / "conditions.csv"
    path.write_text(
        f'"x\'); DROP TABLE conditions; --",{CONDITIONS_HEADER},start\n'
        "morning,1,2,p,e,c,d,x\nevening,1,2,p,e,c,d,x\n",
        encoding="utf-8",
    )

    with duckdb.connect() as connection:
        load_table(
            connection, path, "conditions", read_header(path, "conditions"), source
        )
        rows = connection.execute(
            "SELECT PATIENT, extra_0, extra_7 FROM conditions ORDER BY record_number"
        ).fetchall()

    assert rows == [("p", "morning", "x"), ("p", "evening", "x")]


@pytest.mark.parametrize("folder", ["STATE=MA", "patient=other"])
def test_folder_name_does_not_replace_a_column(tmp_path: Path, folder: str) -> None:
    """DuckDB can read name=value folders as columns. Medsurance must not."""
    source = write_source(tmp_path / folder / "csv")
    write_table(source, "patients", [{"STATE": "state-1"}])
    write_table(source, "conditions", [{"PATIENT": "patient-1"}])

    with duckdb.connect() as connection:
        for table, column in (("patients", "STATE"), ("conditions", "PATIENT")):
            path = source / f"{table}.csv"
            load_table(connection, path, table, read_header(path, table), tmp_path)
            assert connection.execute(f"SELECT {column} FROM {table}").fetchall() == [
                (f"{column.lower()}-1",)
            ]


def test_broken_row_after_a_read_buffer_keeps_later_rows(source: Path) -> None:
    """DuckDB lost each row after a broken row near byte 32,000,000."""
    text = "d" * 1480
    rows = [f"{number},2,p,e,c,{text}\n" for number in range(23_000)]
    ends = accumulate(len(row) for row in rows)
    after_edge = next(n for n, end in enumerate(ends, 1) if end > 32_000_000)
    rows.insert(after_edge, "broken,1\n")
    path = write_conditions(source, "".join(rows).encode())

    staged, failed = stage_conditions(path)

    assert len(failed) == 1
    assert path.read_bytes()[failed[0] :].startswith(b"broken,1\n")
    assert [row[1] for row in staged] == [str(number) for number in range(23_000)]
    assert {row[6] for row in staged} == {text}


def test_quoted_lines_that_look_like_rows_stay_one_value(source: Path) -> None:
    """DuckDB's parallel reader loaded lines from inside a value as rows."""
    note = "\n".join(["9,9,fake,e,c,d"] * 3000)
    path = write_conditions(
        source, "".join(f'{n},2,p,e,c,"{note}"\n' for n in range(250)).encode()
    )

    staged, failed = stage_conditions(path)

    assert failed == []
    assert staged == [(n + 1, str(n), "2", "p", "e", "c", note) for n in range(250)]


@pytest.mark.parametrize(
    "broken", [b"1,2,p,e,c,d,", b"1,,2,p,e,c,", b'1,2,p,e,c,d,""', b"1,2,p,e,c,d,,"]
)
def test_surplus_empty_fields_fail(source: Path, broken: bytes) -> None:
    """DuckDB drops a surplus empty field, which can hide shifted values."""
    path = write_conditions(source, broken + b"\n1,2,p,e,c,d\n")

    rows, failed = stage_conditions(path)

    assert rows == [(2, "1", "2", "p", "e", "c", "d")]
    assert failed == [len(CONDITIONS_HEADER) + 1]


def test_record_number_is_the_position_in_the_source(source: Path) -> None:
    """A failed row keeps its number, so a loaded row can be found again."""
    path = write_conditions(
        source, b"a,2,p,e,c,d\nbad\nbad\nb,2,p,e,c,d\nbad\nc,2,p,e,c,d\n"
    )

    rows, _ = stage_conditions(path)

    assert [row[:2] for row in rows] == [(1, "a"), (4, "b"), (6, "c")]


@pytest.mark.parametrize("line_end", [b"\n", b"\r\n"])
def test_blank_lines_are_counted_and_do_not_move_offsets(
    source: Path, workspace: Path, line_end: bytes
) -> None:
    """A blank line is not a record. A row of empty fields is one."""
    path = write_conditions(
        source, b'\n\n,,,,,\n\n\n\nFakename,1\n1,2,p,e,c,"a\n\nb"\n\n'
    )
    path.write_bytes(path.read_bytes().replace(b"\n", line_end))

    summary = ingest(source, workspace)

    conditions = summary["conditions"]
    assert (conditions.loaded, conditions.failed) == (2, 1)
    assert conditions.blank_lines == 6
    [entry] = [
        entry
        for entry in read_audit(workspace)
        if entry["row_status"] == "PARSE_FAILED"
    ]
    assert path.read_bytes().index(b"Fakename") == entry["locator"]


def test_byte_order_mark_is_not_part_of_the_header(source: Path) -> None:
    """A spreadsheet can write this mark before the first column name."""
    path = source / "conditions.csv"
    header = f'\ufeff"START",{CONDITIONS_HEADER[6:]}\n'.encode()
    path.write_bytes(header + b"bad\n1,2,p,e,c,d\n")

    assert stage_conditions(path) == (
        [(2, "1", "2", "p", "e", "c", "d")],
        [len(header)],
    )


def test_random_files_keep_each_value_and_each_row(source: Path) -> None:
    """Expected values come from how each file is built, not from a parser."""
    chance = random.Random(2026)
    alphabet = ["a", "7", ",", '"', "\n", " ", "é", "漢", "#", "'", "\\", "NULL"]
    for _ in range(80):
        line_end = chance.choice(["\n", "\r\n"])
        content = CONDITIONS_HEADER + line_end
        expected, offsets, number = [], [], 0
        for _ in range(chance.randrange(1, 40)):
            if chance.random() < 0.1:
                content += line_end
                continue
            number += 1
            if chance.random() < 0.15:
                offsets.append(len(content.encode()))
                content += ",".join(["x"] * chance.choice([2, 5, 7, 8])) + line_end
                continue
            values = [
                "".join(chance.choices(alphabet, k=chance.randrange(6)))
                for _ in range(6)
            ]
            quoted = [
                chance.random() < 0.3 or bool(set(value) & set(',"\n'))
                for value in values
            ]
            content += ",".join(
                '"' + value.replace('"', '""') + '"' if quote else value
                for value, quote in zip(values, quoted, strict=True)
            )
            content += line_end
            expected.append(
                (
                    number,
                    *(
                        value if value or quote else None
                        for value, quote in zip(values, quoted, strict=True)
                    ),
                )
            )
        path = source / "conditions.csv"
        path.write_bytes(content.encode())

        assert stage_conditions(path) == (expected, offsets)


def test_missing_loaded_row_stops_the_run(
    source: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run fails if DuckDB loads fewer rows than the record check found."""

    def count_one_more(path: Path, width: int) -> RecordCheck:
        check = check_records(path, width)
        return check._replace(records=check.records + 1)

    monkeypatch.setattr("medsurance.ingestion.staging.check_records", count_one_more)

    with pytest.raises(IngestionError) as error:
        ingest(source, workspace)

    assert error.value.code == "ROWS_NOT_CONSERVED"
    assert list((workspace / "runs").iterdir()) == []


def test_duckdb_version_is_the_checked_one() -> None:
    """The reader settings were checked on this version only."""
    assert duckdb.__version__ == "2.0.1"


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
        (f"{CONDITIONS_HEADER},Fakename,Fakename", "DUPLICATE_COLUMN"),
        ("", "MISSING_COLUMN"),
        (f'{CONDITIONS_HEADER},"Fakename', "INVALID_HEADER"),
        (f'{CONDITIONS_HEADER},"no"Fakename', "INVALID_HEADER"),
        # The second quote closes the first, so two rows look like a name.
        (f'{CONDITIONS_HEADER},"x\n1,2,Fakename,e,c,d,"\n1,2,p', "INVALID_HEADER"),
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
    assert not workspace.exists()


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


@pytest.mark.parametrize(
    ("source_name", "workspace_name"),
    [("data", "data/workspace"), ("work/audits", "work"), ("data", "data")],
)
def test_overlapping_folders_stop_the_run(
    tmp_path: Path, source_name: str, workspace_name: str
) -> None:
    """The run never writes into the source folder."""
    source = write_source(tmp_path / source_name)

    with pytest.raises(IngestionError) as error:
        ingest(source, tmp_path / workspace_name)

    assert error.value.code == "FOLDERS_OVERLAP"
    assert len(list(source.iterdir())) == 4


def test_late_source_change_stops_the_run(
    source: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A change to a file that already loaded makes the run fail."""

    def change_the_first_file(
        connection: duckdb.DuckDBPyConnection,
        path: Path,
        table: str,
        header: list[str],
        run_folder: Path,
    ) -> RecordCheck:
        check = load_table(connection, path, table, header, run_folder)
        if table == "observations":
            with (source / "patients.csv").open("a", encoding="utf-8") as file:
                file.write("\n")
        return check

    monkeypatch.setattr(
        "medsurance.ingestion.staging.load_table", change_the_first_file
    )

    with pytest.raises(IngestionError) as error:
        ingest(source, workspace)

    assert error.value.code == "SOURCE_CHANGED"
    assert not (workspace / "audits").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="icacls exists on Windows only")
def test_other_users_cannot_open_the_audit(source: Path, workspace: Path) -> None:
    """The audit stays private in a workspace that other users can change."""
    users = "*S-1-5-32-545"
    workspace.mkdir()
    subprocess.run(
        ["icacls", str(workspace), "/grant", f"{users}:(OI)(CI)M"],
        check=True,
        capture_output=True,
    )
    ingest(source, workspace)

    def users_have_access(path: Path) -> bool:
        found = subprocess.run(
            ["icacls", str(path), "/findsid", users],
            check=True,
            capture_output=True,
            text=True,
        )
        return path.name in found.stdout

    [audit_path] = (workspace / "audits").glob("*/ingestion.jsonl")
    assert users_have_access(workspace)
    assert not users_have_access(audit_path.parent)
    assert not users_have_access(audit_path)


@pytest.mark.parametrize("line_end", [b"\n", b"\r\n"])
def test_broken_rows_are_audited_without_values(
    source: Path, workspace: Path, line_end: bytes
) -> None:
    """Each broken row gets one entry that locates it and shows no value."""
    path = write_conditions(
        source,
        b'2010-01-01,,p1,e,1234,"two\nlines"\n'
        b"Fakename-many,\xff,p,e,c,d,extra,more\n"
        b"Fakename-few,2\n"
        b"Fakename-\xff,2,p,e,c,d\n"
        b"2010-01-01,,p1,e,1234,last\n",
    )
    path.write_bytes(path.read_bytes().replace(b"\n", line_end))

    summary = ingest(source, workspace)

    assert summary["conditions"] == TableSummary(
        loaded=2, failed=3, outcome=Outcome(accepted=2, rejected=0, duplicates=0)
    )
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
            "row_status",
            "reason_codes",
            "rule_version",
        }
        assert entry["source"] == "conditions.csv"
        assert entry["row_status"] == "PARSE_FAILED"
        assert isinstance(entry["locator"], int)
        assert content[entry["locator"] :].startswith(b"Fakename")
    assert "Fakename" not in json.dumps(entries)


@pytest.mark.parametrize(
    "body",
    [
        b'1,2,Fakename,e,c,"never closed\n1,2,p,e,c,d\n1,2,p,e,c,d\n',
        b'1,2,Fakename,e,c,"bad"quote\n1,2,p,e,c,d\n',
        b'1,2,Fakename,e,c, "space, first"\n1,2,p,e,c,d\n',
        b'1,2,Fakename,e,c,"space after" \n1,2,p,e,c,d\n',
        b"1,2,Fakename,e,c,bare\rreturn\n1,2,p,e,c,d\n",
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


def test_command_prints_a_report_without_values(
    source: Path, workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The report gives files, counts and time, and no path or value."""
    (source / "conditions.csv").write_text(
        f"{CONDITIONS_HEADER},Fakename\n2010-01-01,,p1,e,1234,d,x\n\nshort\n",
        encoding="utf-8",
    )

    exit_code = main(["ingest", "--source", str(source), "--workspace", str(workspace)])

    *lines, total, note = capsys.readouterr().out.splitlines()
    assert exit_code == 0
    one_accepted = "  1 accepted, 0 rejected, 0 duplicate(s) removed"
    assert lines == [
        "[---------------------] 0/7  Reading patients",
        "[###------------------] 1/7  Reading conditions",
        "[######---------------] 2/7  Reading medications",
        "[#########------------] 3/7  Reading observations",
        "[############---------] 4/7  Checking each row for errors (longest step)",
        "[###############------] 5/7  Replacing names and ID numbers with made-up IDs",
        "[##################---] 6/7  Saving the new dataset",
        "[#####################] 7/7  Done",
        "All 4 files have the required columns.",
        "patients.csv: 1 loaded, 0 failed",
        one_accepted,
        (
            "conditions.csv: 1 loaded, 1 failed, 1 extra column(s) not used, "
            "1 blank line(s)"
        ),
        one_accepted,
        "  Review 1 record(s) that could change the research answer.",
        "medications.csv: 1 loaded, 0 failed",
        one_accepted,
        "observations.csv: 1 loaded, 0 failed",
        one_accepted,
    ]
    assert re.fullmatch(
        r"Total: 4 loaded, 1 failed, 4 accepted, 0 rejected, "
        r"0 duplicate\(s\) removed in \d+\.\d\d seconds",
        total,
    )
    assert note == (
        "The new dataset is active. It holds made-up IDs, not real identities."
    )


def test_unquoted_path_with_a_space_is_not_repeated(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A wrong command gives a safe message without the text that was typed."""
    with pytest.raises(SystemExit) as stop:
        main(["ingest", "--source", "D:/My", "Clinic/Fakename", "--workspace", "w"])

    output = capsys.readouterr()
    assert stop.value.code == 2
    assert output.err.startswith("Error INVALID_COMMAND: ")
    assert "Clinic" not in output.out + output.err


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
    assert output.err.startswith("Error DATABASE: ")
    assert "Fakename" not in output.err
