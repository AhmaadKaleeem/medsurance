"""Test the rules that accept, reject and normalize staged records.

Every value in these tests is made up. No row comes from the supplied dataset.
"""

import json
import re
from collections.abc import Iterator
from pathlib import Path

import duckdb
import pytest
from sources import write_source, write_table

from medsurance.cli import REASON_MEANING, main
from medsurance.ingestion.source import SOURCE_COLUMNS, IngestionError, read_header
from medsurance.ingestion.staging import ingest, load_table
from medsurance.validation.catalog import CATEGORIES
from medsurance.validation.checks import (
    REJECT_RULES,
    WARNING_RULES,
    Outcome,
    validate,
)


@pytest.fixture
def source(tmp_path: Path) -> Path:
    """Return a valid source folder."""
    return write_source(tmp_path / "source")


@pytest.fixture
def connection() -> Iterator[duckdb.DuckDBPyConnection]:
    """Return an empty private database."""
    with duckdb.connect(config={"threads": 2}) as database:
        yield database


def load_and_validate(
    connection: duckdb.DuckDBPyConnection, source: Path
) -> dict[str, Outcome]:
    """Load all four files into staging and validate them."""
    for table in SOURCE_COLUMNS:
        path = source / f"{table}.csv"
        load_table(connection, path, table, read_header(path, table), source)
    return validate(connection)


def accepted(connection: duckdb.DuckDBPyConnection, table: str) -> list[int]:
    """Return the record numbers that passed validation."""
    rows = connection.execute(
        f"SELECT record_number FROM valid_{table} ORDER BY record_number"
    ).fetchall()
    return [number for (number,) in rows]


def reason_codes(connection: duckdb.DuckDBPyConnection, table: str) -> list[list[str]]:
    """Return the reasons of every record, in source order."""
    rows = connection.execute(
        f"SELECT reason_codes FROM {table}_checked ORDER BY record_number"
    ).fetchall()
    return [codes for (codes,) in rows]


def test_exact_duplicate_keeps_the_earliest_record(
    connection: duckdb.DuckDBPyConnection, source: Path
) -> None:
    """Only a copy of every source value is a duplicate."""
    write_table(
        source,
        "observations",
        [{"VALUE": "6.1"}, {"VALUE": "6.2"}, {"VALUE": "6.1"}, {"VALUE": "6.1"}],
    )

    outcome = load_and_validate(connection, source)["observations"]

    assert accepted(connection, "observations") == [1, 2]
    assert outcome == Outcome(
        accepted=2, rejected=0, duplicates=2, reasons={"EXACT_DUPLICATE": 2}
    )


@pytest.mark.parametrize(
    "change",
    [
        {"DATE": "2011-01-01T09:00:00Z"},
        {"VALUE": "6.10"},
        {"DESCRIPTION": "Hemoglobin A1c "},
        {"site": "north"},
    ],
)
def test_records_that_differ_in_one_raw_value_are_kept(
    connection: duckdb.DuckDBPyConnection, source: Path, change: dict[str, str]
) -> None:
    """A later hour, a space or an extra column makes a separate record."""
    write_table(source, "observations", [{}, change], extra=("site",))

    assert load_and_validate(connection, source)["observations"].duplicates == 0
    assert accepted(connection, "observations") == [1, 2]


def test_empty_text_and_no_value_are_different_records(
    connection: duckdb.DuckDBPyConnection, source: Path
) -> None:
    """A quoted empty value is not a copy of a missing value."""
    path = source / "conditions.csv"
    row = "2010-01-01,{stop},p1,e1,44054006,Diabetes\n"
    with path.open("a", encoding="utf-8", newline="") as file:
        file.write(row.format(stop='""') + row.format(stop=""))

    # Record 1 comes from the fixture and has no STOP, like record 3.
    load_and_validate(connection, source)

    assert accepted(connection, "conditions") == [1, 2]


@pytest.mark.parametrize(
    ("change", "reasons"),
    [
        ({"Id": ""}, {"MISSING_ID": 1}),
        ({"Id": "  "}, {"MISSING_ID": 1}),
        ({"BIRTHDATE": ""}, {"MISSING_DATE": 1}),
        ({"BIRTHDATE": "1980-02-30"}, {"INVALID_DATE": 1}),
        ({"BIRTHDATE": "01/05/1980"}, {"INVALID_DATE": 1}),
        ({"DEATHDATE": "1979-01-01"}, {"DEATH_BEFORE_BIRTH": 1}),
        ({"Id": "", "BIRTHDATE": ""}, {"MISSING_ID": 1, "MISSING_DATE": 1}),
    ],
)
def test_invalid_patient_is_rejected_once(
    connection: duckdb.DuckDBPyConnection,
    source: Path,
    change: dict[str, str],
    reasons: dict[str, int],
) -> None:
    """A record with two problems is one rejected record with two reasons."""
    write_table(source, "patients", [{}, {"Id": "p2", **change}])

    outcome = load_and_validate(connection, source)["patients"]

    assert accepted(connection, "patients") == [1]
    assert (outcome.accepted, outcome.rejected) == (1, 1)
    assert outcome.reasons == reasons


def test_optional_patient_values_can_be_missing(
    connection: duckdb.DuckDBPyConnection, source: Path
) -> None:
    """Only the ID and the birth date are required."""
    load_and_validate(connection, source)

    rows = connection.execute(
        "SELECT patient_id, birth_date::VARCHAR, death_date FROM valid_patients"
    ).fetchall()
    assert rows == [("p1", "1980-05-01", None)]


@pytest.mark.parametrize("death", ["2020-13-01", "unknown", "2020"])
def test_unreadable_death_date_is_unknown(
    connection: duckdb.DuckDBPyConnection, source: Path, death: str
) -> None:
    """The patient and the events stay, and a warning says the date is unknown."""
    write_table(source, "patients", [{"DEATHDATE": death}])

    outcomes = load_and_validate(connection, source)

    assert outcomes["patients"].warnings == {"INVALID_DEATH_DATE": 1}
    assert [outcome.accepted for outcome in outcomes.values()] == [1, 1, 1, 1]
    # The text stays, so nobody can mistake this patient for one without a death.
    assert connection.execute(
        "SELECT death_date, death_text FROM valid_patients"
    ).fetchall() == [(None, death)]


@pytest.mark.parametrize("second_id", ["p1", " p1"])
def test_two_different_records_for_one_patient_stop_the_run(
    source: Path, tmp_path: Path, second_id: str
) -> None:
    """The run does not choose between two versions of a patient."""
    write_table(source, "patients", [{}, {"Id": second_id, "BIRTHDATE": "1990-01-01"}])

    with pytest.raises(IngestionError) as error:
        ingest(source, tmp_path / "workspace")

    assert error.value.code == "CONFLICTING_PATIENTS"
    assert "p1" not in str(error.value)


def test_no_valid_patient_stops_the_run(source: Path, tmp_path: Path) -> None:
    """A patients file with only an unusable record has no patients."""
    write_table(source, "patients", [{"Id": "", "BIRTHDATE": ""}])

    with pytest.raises(IngestionError) as error:
        ingest(source, tmp_path / "workspace")

    assert error.value.code == "NO_PATIENTS"


def test_audit_locates_each_removed_record_without_values(
    source: Path, tmp_path: Path
) -> None:
    """An entry has a record number and reasons, and no source value."""
    write_table(
        source, "patients", [{}, {"Id": "", "BIRTHDATE": "Fakename"}, {}, {"Id": "p2"}]
    )

    summary = ingest(source, tmp_path / "workspace")["patients"]

    [audit_path] = (tmp_path / "workspace" / "audits").glob("*/ingestion.jsonl")
    entries = [json.loads(line) for line in audit_path.read_text("utf-8").splitlines()]
    run_id = audit_path.parent.name
    assert entries == [
        {
            "run_id": run_id,
            "source": "patients.csv",
            "locator_type": "record_number",
            "locator": number,
            "row_status": row_status,
            "reason_codes": reasons,
            "rule_version": "3.1",
        }
        for number, row_status, reasons in [
            (2, "REJECTED", ["MISSING_ID", "INVALID_DATE"]),
            (3, "DUPLICATE", ["EXACT_DUPLICATE"]),
        ]
    ]
    outcome = summary.outcome
    assert summary.loaded == 4
    assert (outcome.accepted, outcome.rejected, outcome.duplicates) == (2, 1, 1)


@pytest.mark.parametrize("table", ["conditions", "medications", "observations"])
def test_unusable_event_is_rejected(
    connection: duckdb.DuckDBPyConnection, source: Path, table: str
) -> None:
    """Every event needs a valid patient, a code and a possible date."""
    date = "DATE" if table == "observations" else "START"
    expected = [
        ({}, []),
        ({"PATIENT": ""}, ["MISSING_PATIENT"]),
        ({"PATIENT": "stranger"}, ["UNKNOWN_PATIENT"]),
        ({"PATIENT": "rejected"}, ["UNKNOWN_PATIENT"]),
        ({"CODE": ""}, ["MISSING_CODE"]),
        ({date: ""}, ["MISSING_DATE"]),
        ({date: "2010-02-30T08:00:00Z"}, ["INVALID_DATE"]),
        ({date: "2010-01-01T25:00:00Z"}, ["INVALID_DATE"]),
        ({date: "2010-01-01T08:00"}, ["INVALID_DATE"]),
        ({date: "1980-04-30T23:59:59Z"}, ["BEFORE_BIRTH"]),
        ({"PATIENT": "", date: ""}, ["MISSING_PATIENT", "MISSING_DATE"]),
    ]
    write_table(source, "patients", [{}, {"Id": "rejected", "BIRTHDATE": ""}])
    write_table(source, table, [change for change, _ in expected])

    outcome = load_and_validate(connection, source)[table]

    assert reason_codes(connection, table) == [codes for _, codes in expected]
    assert (outcome.accepted, outcome.rejected) == (1, 10)


def test_optional_event_values_can_be_missing(
    connection: duckdb.DuckDBPyConnection, source: Path
) -> None:
    """An event without an encounter, an end or an indication is accepted."""
    for table in ("conditions", "medications", "observations"):
        write_table(source, table, [{"ENCOUNTER": ""}])

    outcomes = load_and_validate(connection, source)

    assert [outcome.accepted for outcome in outcomes.values()] == [1, 1, 1, 1]


@pytest.mark.parametrize(
    ("start", "stop"),
    [
        ("2010-01-02T08:00:00Z", "2010-01-01T08:00:00Z"),
        ("2010-01-01T08:00:00Z", "2010-01-01T07:59:59Z"),
        ("2010-01-01T08:00:00", "2010-01-01T07:00:00"),
        ("2010-01-02", "2010-01-01"),
        # The times are in order, but the written dates run backwards.
        ("2010-01-02T01:00:00+05:00", "2010-01-01T23:00:00Z"),
        # The written dates are in order, but the times run backwards.
        ("2010-01-01T23:00:00-05:00", "2010-01-02T01:00:00Z"),
    ],
)
def test_stop_before_start_is_rejected(
    connection: duckdb.DuckDBPyConnection, source: Path, start: str, stop: str
) -> None:
    """The full times and the written dates must both be in order."""
    write_table(source, "medications", [{"START": start, "STOP": stop}])

    assert load_and_validate(connection, source)["medications"].reasons == {
        "NEGATIVE_DURATION": 1
    }


@pytest.mark.parametrize(
    ("start", "stop"),
    [
        ("2010-01-01T08:00:00Z", "2010-01-01T08:00:00Z"),
        ("2010-01-01T08:00:00Z", ""),
        # One value has no time, so only the dates can be compared.
        ("2010-01-01T08:00:00Z", "2010-01-01"),
        # One value has no offset, so the two times cannot be compared.
        ("2010-01-01T08:00:00+05:00", "2010-01-01T07:00:00"),
    ],
)
def test_possible_duration_is_accepted(
    connection: duckdb.DuckDBPyConnection, source: Path, start: str, stop: str
) -> None:
    """The same start and stop, no stop, or an unclear order is not an error."""
    write_table(source, "medications", [{"START": start, "STOP": stop}])

    assert load_and_validate(connection, source)["medications"].accepted == 1


def test_date_stays_as_written(
    connection: duckdb.DuckDBPyConnection, source: Path
) -> None:
    """A timezone offset does not move an event to another day."""
    write_table(source, "observations", [{"DATE": "2011-01-01T23:30:00-05:00"}])
    load_and_validate(connection, source)

    rows = connection.execute(
        "SELECT start_date::VARCHAR FROM valid_observations"
    ).fetchall()
    assert rows == [("2011-01-01",)]


def test_event_after_death_is_kept_and_flagged(
    connection: duckdb.DuckDBPyConnection, source: Path
) -> None:
    """A result can arrive after death. A result on the last day is normal."""
    write_table(source, "patients", [{"DEATHDATE": "2011-01-01"}])
    write_table(source, "observations", [{}, {"DATE": "2011-01-02T00:00:00Z"}])

    outcome = load_and_validate(connection, source)["observations"]

    assert (outcome.accepted, outcome.rejected) == (2, 0)
    assert outcome.warnings == {"AFTER_DEATH": 1}


def test_drug_name_needs_a_reviewed_code_or_an_exact_reviewed_text(
    connection: duckdb.DuckDBPyConnection, source: Path
) -> None:
    """A word in the text never decides the drug. It can only show a conflict."""
    unmapped, conflict = ["UNMAPPED_DRUG"], ["DRUG_CONFLICT"]
    metformin_text = (
        "24 HR metFORMIN  hydrochloride 500 MG Extended Release Oral Tablet"
    )
    expected = [
        ("860975", metformin_text, "metformin", []),
        ("860975", "Metformin hydrochloride 500 MG Tablet", "metformin", []),
        ("860975", "", "metformin", []),
        ("1049221", "Acetaminophen 325 MG / oxyCODONE Hydrochloride 5 MG Oral Tablet",
         "acetaminophen / oxycodone", []),
        ("106892", "insulin human  isophane 70 UNT/ML / Regular Insulin  Human 30",
         "insulin human isophane / regular insulin human", []),
        # RxNorm gives the ingredients of a code that has only a brand name here.
        ("1946840", "Verzenio 100 MG Oral Tablet", "abemaciclib", []),
        ("749882", "Norinyl 1+50 28 Day Pack", "mestranol / norethindrone", []),
        ("1946840", "Yaz 28 Day Pack", None, conflict),
        ("1946840", "Some other brand", None, conflict),
        # An unlisted code needs a text that is reviewed in full.
        ("9", metformin_text, "metformin", []),
        ("9", "Metformin", "metformin", []),
        ("9", "metFORMIN hydrochloride 850 MG Oral Tablet", None, unmapped),
        ("9", "glipiZIDE 5 MG / metformin hydrochloride 500 MG Oral Tablet",
         None, unmapped),
        ("9", "Glucophage 500 MG Oral Tablet", None, unmapped),
        ("9", "", None, unmapped),
        ("860975", "Aspirin 81 MG Oral Tablet", None, conflict),
        ("860975", "Metforminol 5 MG Oral Tablet", None, conflict),
        ("314076", "Metformin hydrochloride 500 MG Oral Tablet", None, conflict),
        ("314076", "Metformin", None, conflict),
        ("1373463", "canagliflozin 50 MG / metformin 500 MG Oral Tablet",
         None, conflict),
        ("314076", "lisinopril 10 MG / hydrochlorothiazide 12.5 MG Oral Tablet",
         None, conflict),
        # Glucophage is a brand of metformin, but the text is not reviewed.
        ("314076", "Glucophage 500 MG Oral Tablet", None, conflict),
        # RxNorm says that this code is acetaminophen and hydrocodone.
        ("833036", "Captopril 25 MG Oral Tablet", None, conflict),
    ]  # fmt: skip
    write_table(
        source,
        "medications",
        [{"CODE": code, "DESCRIPTION": text} for code, text, _, _ in expected],
    )

    outcome = load_and_validate(connection, source)["medications"]

    rows = connection.execute(
        """
        SELECT code, generic_name, reason_codes
        FROM medications_checked ORDER BY record_number
        """
    ).fetchall()
    assert rows == [(code, name, codes) for code, _, name, codes in expected]
    assert (outcome.accepted, outcome.rejected) == (9, 14)
    assert outcome.warnings == {"DRUG_MATCHED_BY_NAME": 2}
    # Every rejected drug could be metformin, except the two with a text that is
    # reviewed in full as another drug: Yaz and captopril.
    assert outcome.needs_review == 12


def test_lab_result_gets_one_number_type_and_unit(
    connection: duckdb.DuckDBPyConnection, source: Path
) -> None:
    """Only a reviewed unit is accepted, and the number keeps every digit."""
    alt, egfr, globulin = "1742-6", "33914-3", "10834-0"
    expected = [
        ("4548-4", "5.7", "%", ("5.7", "%"), []),
        ("4548-4", "5.6999999999999999", "%", ("5.6999999999999999", "%"), []),
        ("4548-4", "5.70000000000000000001", "%", ("5.70000000000000000001", "%"), []),
        # A 21st decimal place would be rounded, so the value is rejected.
        ("4548-4", "5.700000000000000000001", "%", None, ["INVALID_NUMBER"]),
        ("38265-5", "-2.5", "{T-score}", ("-2.5", "{T-score}"), []),
        (alt, "40.1", "U/L", ("40.1", "U/L"), []),
        (alt, "40.2", "[iU]/L", None, ["UNSUPPORTED_UNIT"]),
        (egfr, "60.0", "mL/min/{1.73_m2}",
         ("60.", "mL/min/{1.73_m2}"), []),
        (egfr, "60.0", "mL/min", None, ["UNSUPPORTED_UNIT"]),
        (globulin, "3.3", "g/dL", ("3.3", "g/dL"), []),
        (globulin, "2.7", "g/L", None, ["SUSPECTED_UNIT_MISMATCH"]),
        (globulin, "27", "mg/dL", None, ["UNSUPPORTED_UNIT"]),
        # 139 mmol/mol is possible, so the percentage limit must not apply to it.
        ("4548-4", "139", "mmol/mol", None, ["UNSUPPORTED_UNIT"]),
        ("4548-4", "6.1", "", None, ["MISSING_UNIT"]),
        ("99999-9", "6.1", "%", None, ["UNKNOWN_LAB_CODE"]),
        ("4548-4", "", "%", None, ["MISSING_VALUE"]),
        *[
            ("4548-4", value, "%", None, ["INVALID_NUMBER"])
            for value in ("NaN", "Infinity", "-inf", "1e3", "5,7", ">6", "0x1F", "٥.٧")
        ],
    ]  # fmt: skip
    write_table(
        source,
        "observations",
        [{"CODE": c, "VALUE": v, "UNITS": u} for c, v, u, _, _ in expected],
    )

    outcome = load_and_validate(connection, source)["observations"]

    assert reason_codes(connection, "observations") == [row[4] for row in expected]
    rows = connection.execute(
        """
        SELECT rtrim(value_numeric::VARCHAR, '0'), unit_code
        FROM valid_observations ORDER BY record_number
        """
    ).fetchall()
    assert rows == [row[3] for row in expected if row[3]]
    # Each rejected HbA1c result can change the answer to the main question. The one
    # record with an unknown code can too, because it could be HbA1c.
    assert outcome.needs_review == 12 + 1


def test_numbers_next_to_the_threshold_compare_exactly(
    connection: duckdb.DuckDBPyConnection, source: Path
) -> None:
    """The smallest step above or below 5.7 stays on its own side."""
    below = ["5.6", "5.69", "5.6999999999999999", "5.69999999999999999999"]
    equal = ["5.7", "5.70", "+5.7", "05.7", "5.70000000000000000000"]
    above = ["5.70000000000000000001", "5.7000000000000001", "5.71", "5.8"]
    write_table(source, "observations", [{"VALUE": v} for v in below + equal + above])

    load_and_validate(connection, source)

    rows = connection.execute(
        """
        SELECT sign(value_numeric - 5.7), value_numeric > 5.7
        FROM valid_observations ORDER BY record_number
        """
    ).fetchall()
    assert rows == [(-1, False)] * 4 + [(0, False)] * 5 + [(1, True)] * 4


def test_impossible_lab_result_is_rejected(
    connection: duckdb.DuckDBPyConnection, source: Path
) -> None:
    """Each limit is tested at its exact value and one smallest step beside it."""
    step = "00000000000000000001"
    hba1c, protein = ("4548-4", "%"), ("2885-2", "g/dL")
    expected = [
        (hba1c, "-5", False),
        (hba1c, f"-0.{step}", False),
        (hba1c, "0", False),
        (hba1c, f"0.{step}", True),
        (hba1c, "100", True),
        (hba1c, f"100.{step}", False),
        (hba1c, "570", False),
        (protein, "7.2", True),
        (protein, "20", True),
        (protein, f"20.{step}", False),
        (protein, "72", False),
        # The limits belong to their own test only.
        (("2093-3", "mg/dL"), "187.6", True),
    ]
    write_table(
        source,
        "observations",
        [{"CODE": c, "UNITS": u, "VALUE": v} for (c, u), v, _ in expected],
    )

    outcome = load_and_validate(connection, source)["observations"]

    assert reason_codes(connection, "observations") == [
        [] if possible else ["IMPLAUSIBLE_VALUE"] for _, _, possible in expected
    ]
    # Only the five rejected HbA1c results can change the research answer.
    assert outcome.needs_review == 5


def test_only_reviewed_categories_are_kept_as_text(
    connection: duckdb.DuckDBPyConnection, source: Path
) -> None:
    """Free text, such as an ECG report, never passes as a category."""
    ecg = "29303009"
    expected = [
        ("72166-2", "Never smoker", "text", []),
        ("72166-2", "Fakename smokes", "text", ["UNREVIEWED_TEXT"]),
        (ecg, "Fakename has a normal ECG", "text", ["UNREVIEWED_TEXT"]),
        ("4548-4", "6.1", "text", ["UNREVIEWED_TEXT"]),
        ("72166-2", "Never smoker", "numeric", ["INVALID_NUMBER", "UNKNOWN_LAB_CODE"]),
        ("4548-4", "6.1", "", ["INVALID_TYPE"]),
        ("4548-4", "6.1", "image", ["INVALID_TYPE"]),
    ]
    write_table(
        source,
        "observations",
        [{"CODE": c, "VALUE": v, "TYPE": t} for c, v, t, _ in expected],
    )

    load_and_validate(connection, source)

    assert reason_codes(connection, "observations") == [row[3] for row in expected]
    rows = connection.execute(
        """
        SELECT value_type, value_numeric, value_text, unit_code
        FROM valid_observations
        """
    ).fetchall()
    assert rows == [("text", None, "Never smoker", None)]


def test_rejected_metformin_record_needs_review(
    connection: duckdb.DuckDBPyConnection, source: Path
) -> None:
    """A lost metformin start can change the answer. Another drug cannot."""
    reversed_dates = {"STOP": "2009-01-01T08:00:00Z"}
    write_table(
        source,
        "medications",
        [
            {},
            reversed_dates,
            {**reversed_dates, "CODE": "314076", "DESCRIPTION": "lisinopril 10 MG"},
        ],
    )

    outcome = load_and_validate(connection, source)["medications"]

    assert (outcome.rejected, outcome.needs_review) == (2, 1)


def test_audit_lists_accepted_records_with_a_warning(
    source: Path, tmp_path: Path
) -> None:
    """A name match keeps its record, and the audit says that it was used."""
    write_table(source, "medications", [{}, {"CODE": "9", "DESCRIPTION": "Metformin"}])

    ingest(source, tmp_path / "workspace")

    [audit_path] = (tmp_path / "workspace" / "audits").glob("*/ingestion.jsonl")
    [entry] = [json.loads(line) for line in audit_path.read_text("utf-8").splitlines()]
    assert entry["locator"] == 2
    assert entry["row_status"] == "ACCEPTED"
    assert entry["reason_codes"] == ["DRUG_MATCHED_BY_NAME"]
    assert "Metformin" not in json.dumps(entry)


def test_repeated_record_stops_the_run(
    source: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A category that is listed twice repeats a record, and the gate finds it."""
    monkeypatch.setitem(CATEGORIES, "4548-4", ("6.1", "6.1"))

    with pytest.raises(IngestionError) as error:
        ingest(source, tmp_path / "workspace")

    assert error.value.code == "ROWS_NOT_CONSERVED"
    assert list((tmp_path / "workspace" / "runs").iterdir()) == []


def test_command_reports_each_rule_without_values(
    source: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Every loaded record is in the report once, with the effect of each rule."""
    write_table(source, "patients", [{"DEATHDATE": "2011-06-01"}])
    write_table(
        source,
        "medications",
        [
            {},
            {},
            {"PATIENT": "Fakename", "START": ""},
            {"CODE": "9", "DESCRIPTION": "Fakename 5 MG"},
            {"CODE": "9", "DESCRIPTION": "Metformin"},
        ],
    )

    exit_code = main(
        ["ingest", "--source", str(source), "--workspace", str(tmp_path / "work")]
    )

    output = capsys.readouterr().out
    assert exit_code == 0
    lines = output.splitlines()
    start = lines.index("medications.csv: 5 loaded, 0 failed")
    assert lines[start + 1 : start + 8] == [
        "  2 accepted, 2 rejected, 1 duplicate(s) removed",
        "  1: repeats an earlier row exactly (EXACT_DUPLICATE)",
        "  1: the required date is blank (MISSING_DATE)",
        "  1: the patient is not in the accepted patient list (UNKNOWN_PATIENT)",
        "  1: the drug is not in the reviewed list (UNMAPPED_DRUG)",
        "  1 kept: the drug code is unknown, so the drug name was used "
        "(DRUG_MATCHED_BY_NAME)",
        "  Review 2 record(s) that could change the research answer.",
    ]
    assert "Fakename" not in output
    assert re.search(
        r"^Total: 8 loaded, 0 failed, 5 accepted, 2 rejected, "
        r"1 duplicate\(s\) removed in \d+\.\d\d seconds$",
        output,
        re.MULTILINE,
    )


def test_each_rule_has_a_plain_meaning() -> None:
    """A rule without a meaning would stop the report after a good load."""
    rules = {
        code
        for group in (REJECT_RULES, WARNING_RULES)
        for table_rules in group.values()
        for code in table_rules
    }
    assert set(REASON_MEANING) == rules | {"EXACT_DUPLICATE"}


@pytest.mark.parametrize("space", [" ", "\t", "\u00a0"])
def test_space_around_a_value_does_not_change_its_meaning(
    connection: duckdb.DuckDBPyConnection, source: Path, space: str
) -> None:
    """A padded code still finds its unit, its drug and its review flag."""
    stop = {"STOP": "2009-01-01T08:00:00Z"}
    codes = {"conditions": "44054006", "medications": "860975"}
    for table, code in codes.items():
        padded = {"CODE": f"{space}{code}{space}", "DESCRIPTION": ""}
        write_table(source, table, [padded, {**padded, **stop}])
    write_table(
        source,
        "observations",
        [{"CODE": f"{space}4548-4", "UNITS": f"%{space}", "VALUE": f"6.1{space}"}],
    )

    outcomes = load_and_validate(connection, source)

    assert outcomes["observations"].accepted == 1
    for table, code in codes.items():
        assert (outcomes[table].accepted, outcomes[table].needs_review) == (1, 1)
        assert connection.execute(f"SELECT code FROM valid_{table}").fetchall() == [
            (code,)
        ]


def test_padded_patient_id_is_the_same_patient(
    connection: duckdb.DuckDBPyConnection, source: Path
) -> None:
    """A tab after an ID must not turn one patient into two."""
    write_table(source, "patients", [{}, {"Id": "p1\t", "BIRTHDATE": "1990-01-01"}])

    with pytest.raises(IngestionError) as error:
        load_and_validate(connection, source)

    assert error.value.code == "CONFLICTING_PATIENTS"


@pytest.mark.parametrize("table", ["conditions", "medications", "observations"])
def test_rejected_record_without_a_code_needs_review(
    connection: duckdb.DuckDBPyConnection, source: Path, table: str
) -> None:
    """The missing code can be the one that the research question needs."""
    write_table(source, table, [{"CODE": "", "DESCRIPTION": ""}])

    assert load_and_validate(connection, source)[table].needs_review == 1


@pytest.mark.parametrize(
    ("table", "row", "needs_review"),
    [
        # A damaged diagnosis code could be the diabetes code. It is never corrected.
        ("conditions", {"CODE": "44054006.0"}, 1),
        ("conditions", {"CODE": "4.4054006E7"}, 1),
        ("conditions", {"CODE": "SCT44054006"}, 1),
        ("conditions", {"CODE": "4405400\u0666"}, 1),  # The last digit is Arabic.
        ("conditions", {"CODE": "44054006", "START": "never"}, 1),
        # A whole code of another disease is known, also if no list here has it.
        ("conditions", {"CODE": "38341003", "START": "never"}, 0),
        ("conditions", {"CODE": "999999999999999999", "PATIENT": "ghost"}, 0),
        # A lab code that nobody reviewed could be HbA1c.
        ("observations", {"CODE": "LOINC 4548-4"}, 1),
        ("observations", {"CODE": "45484"}, 1),
        ("observations", {"CODE": "17856-6"}, 1),  # HbA1c by another method.
        ("observations", {"CODE": "4548-4.", "TYPE": "text"}, 1),
        ("observations", {"CODE": "4548-4", "UNITS": "mmol/mol"}, 1),
        # These codes are reviewed, and they are not HbA1c.
        ("observations", {"CODE": "1742-6", "UNITS": "[iU]/L"}, 0),
        ("observations", {"CODE": "72166-2", "VALUE": "Fakename", "TYPE": "text"}, 0),
        ("observations", {"CODE": "72166-2", "VALUE": "1"}, 0),
        ("observations", {"CODE": "29303009", "VALUE": "Fake", "TYPE": "text"}, 0),
    ],
)
def test_uncertain_code_needs_a_review(
    connection: duckdb.DuckDBPyConnection,
    source: Path,
    table: str,
    row: dict[str, str],
    needs_review: int,
) -> None:
    """A rejected record is flagged unless its code shows that it is unrelated."""
    write_table(source, table, [row])

    outcome = load_and_validate(connection, source)[table]

    assert (outcome.accepted, outcome.rejected) == (0, 1)
    assert outcome.needs_review == needs_review


def test_unlisted_diagnosis_is_accepted(
    connection: duckdb.DuckDBPyConnection, source: Path
) -> None:
    """There is no list of diagnoses, so a whole code is enough."""
    write_table(source, "conditions", [{"CODE": "999999999999999999"}])

    outcome = load_and_validate(connection, source)["conditions"]

    assert (outcome.accepted, outcome.needs_review) == (1, 0)
