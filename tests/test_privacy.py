"""Check that no identity reaches the published data and that ages are right.

Every value in these tests is made up. No row comes from the supplied dataset.
"""

import re
from datetime import date
from pathlib import Path

import pytest
from sources import write_source, write_table

from medsurance.cli import main
from medsurance.ingestion.source import IngestionError
from medsurance.ingestion.staging import ingest
from medsurance.privacy import aliases
from medsurance.privacy.aliases import date_offset, make_alias
from medsurance.storage.workspace import open_snapshot
from medsurance.validation.catalog import LAB_UNITS

KEY = bytes(range(32))
KNOWN_ALIAS = "f0e4edea665c4f76eb7c2070a080aadad2a90d2c1b8dc5b246ed468f81e8b64a"

# One marker for each identifying column, so a leak names its source.
IDENTITY = {
    "Id": "MARKER-ID",
    "SSN": "MARKER-SSN",
    "DRIVERS": "MARKER-DRIVERS",
    "PASSPORT": "MARKER-PASSPORT",
    "PREFIX": "MARKER-PREFIX",
    "FIRST": "MARKER-FIRST",
    "LAST": "MARKER-LAST",
    "SUFFIX": "MARKER-SUFFIX",
    "MAIDEN": "MARKER-MAIDEN",
    "BIRTHPLACE": "MARKER-BIRTHPLACE",
    "ADDRESS": "MARKER-ADDRESS",
    "CITY": "MARKER-CITY",
    "COUNTY": "MARKER-COUNTY",
    "ZIP": "MARKER-ZIP",
}

PUBLISHED_COLUMNS = {
    "patients": {
        "patient_id",
        "name_alias",
        "maiden_alias",
        "address_alias",
        "ssn_alias",
        "drivers_alias",
        "passport_alias",
        "birth_date",
        "death_date",
        "death_recorded",
    },
    "conditions": {
        "patient_id",
        "encounter_alias",
        "code",
        "start_date",
        "stop_date",
    },
    "medications": {
        "patient_id",
        "encounter_alias",
        "payer_alias",
        "code",
        "generic_name",
        "start_date",
        "stop_date",
        "age_at_start",
    },
    "observations": {
        "patient_id",
        "encounter_alias",
        "code",
        "observed_date",
        "value_type",
        "value_numeric",
        "value_text",
        "unit_code",
    },
    "dataset_meta": {
        "snapshot_id",
        "rule_version",
        "dates_shifted",
        "created_at",
        "data_quality",
    },
}


@pytest.fixture
def source(tmp_path: Path) -> Path:
    """Return a valid source folder."""
    return write_source(tmp_path / "source")


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    """Return a workspace path that does not exist yet."""
    return tmp_path / "workspace"


def read_rows(workspace: Path, query: str) -> list[tuple[object, ...]]:
    """Run a query on the active dataset."""
    with open_snapshot(workspace) as connection:
        return connection.execute(query).fetchall()


def write_identity(source: Path) -> None:
    """Give the one patient a marker in each identifying column."""
    write_table(source, "patients", [IDENTITY])
    for table in ("conditions", "observations"):
        write_table(
            source, table, [{"PATIENT": "MARKER-ID", "ENCOUNTER": "MARKER-ENCOUNTER"}]
        )
    write_table(
        source,
        "medications",
        [
            {
                "PATIENT": "MARKER-ID",
                "ENCOUNTER": "MARKER-ENCOUNTER",
                "PAYER": "MARKER-PAYER",
            }
        ],
    )


def test_alias_matches_a_known_answer() -> None:
    """The alias is HMAC-SHA256 of the JSON list, checked with OpenSSL."""
    assert make_alias(KEY, "demo", "patient", "p1") == KNOWN_ALIAS


@pytest.mark.parametrize(
    "other",
    [
        (bytes(32), "demo", "patient", "p1"),
        (KEY, "other", "patient", "p1"),
        (KEY, "demo", "encounter", "p1"),
        (KEY, "demo", "patient", "p2"),
        (KEY, "demo", "patientp", "1"),
        (KEY, "demo", "patient", "p", "1"),
    ],
)
def test_alias_changes_with_each_part(other: tuple[bytes, str, str, str]) -> None:
    """A new key, namespace, domain or split of the text gives a new alias."""
    assert make_alias(*other) != make_alias(KEY, "demo", "patient", "p1")


def test_alias_is_stable_across_tables_and_runs(source: Path, workspace: Path) -> None:
    """One patient and one encounter keep their aliases, even if the data changes."""
    query = """
        SELECT DISTINCT patient_id, encounter_alias FROM (
            SELECT patient_id, encounter_alias FROM conditions
            UNION ALL SELECT patient_id, encounter_alias FROM medications
            UNION ALL SELECT patient_id, encounter_alias FROM observations
        ) JOIN patients USING (patient_id)
    """
    ingest(source, workspace)
    first = read_rows(workspace, query)
    assert len(first) == 1

    write_table(source, "patients", [{}, {"Id": "p2"}])
    ingest(source, workspace)
    assert read_rows(workspace, query) == first


def test_two_workspaces_do_not_share_aliases(
    source: Path, workspace: Path, tmp_path: Path
) -> None:
    """Each workspace has its own random key."""
    ingest(source, workspace)
    ingest(source, tmp_path / "other")
    query = "SELECT patient_id FROM patients"
    assert read_rows(workspace, query) != read_rows(tmp_path / "other", query)


def test_same_id_number_does_not_link_two_patients(
    source: Path, workspace: Path
) -> None:
    """Two people at one address get two address aliases."""
    write_table(
        source, "patients", [{"ADDRESS": "same"}, {"Id": "p2", "ADDRESS": "same"}]
    )
    ingest(source, workspace)
    assert read_rows(
        workspace, "SELECT count(DISTINCT address_alias) FROM patients"
    ) == [(2,)]


def test_published_tables_hold_only_approved_columns(
    source: Path, workspace: Path
) -> None:
    """No raw column, staging table or identity mapping is published."""
    ingest(source, workspace)
    columns: dict[object, set[object]] = {}
    for table, column in read_rows(
        workspace, "SELECT table_name, column_name FROM duckdb_columns()"
    ):
        columns.setdefault(table, set()).add(column)
    assert {
        table: names for table, names in columns.items() if table in PUBLISHED_COLUMNS
    } == PUBLISHED_COLUMNS
    tables = read_rows(workspace, "SELECT table_name FROM duckdb_tables()")
    assert {table for (table,) in tables} == set(PUBLISHED_COLUMNS)


def test_no_identity_is_left_anywhere(
    source: Path, workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """No marker is in the output, a file name, an audit or the published file."""
    write_identity(source)
    # A bad death date adds an audit entry for this patient.
    write_table(source, "patients", [{**IDENTITY, "DEATHDATE": "MARKER-DEATH"}])
    assert main(["ingest", "--source", str(source), "--workspace", str(workspace)]) == 0

    output = capsys.readouterr()
    assert "MARKER" not in output.out + output.err
    files = [path for path in workspace.rglob("*") if path.is_file()]
    assert any(path.suffix == ".duckdb" for path in files)
    for path in files:
        assert b"MARKER" not in path.read_bytes(), path.name
    [aliased] = read_rows(
        workspace, "SELECT COLUMNS('patient_id|.*_alias') FROM patients"
    )
    assert len(set(aliased)) == 7
    assert all(re.fullmatch("[0-9a-f]{64}", str(alias)) for alias in aliased)


@pytest.mark.parametrize("table", ["conditions", "medications"])
def test_text_in_a_code_column_is_rejected(
    source: Path, workspace: Path, table: str
) -> None:
    """A name in a code column would be published, so the row is rejected."""
    write_table(
        source, table, [{"CODE": "Jane Marker", "DESCRIPTION": "Metformin"}, {}]
    )
    outcome = ingest(source, workspace)[table].outcome
    assert (outcome.accepted, outcome.reasons) == (1, {"INVALID_CODE": 1})


def test_reviewed_lab_code_can_be_a_word(source: Path, workspace: Path) -> None:
    """A lab code must be in the reviewed list, so its form does not matter."""
    write_table(
        source,
        "observations",
        [
            {"CODE": "QALY", "UNITS": LAB_UNITS["QALY"], "VALUE": "30.5"},
            {"CODE": "Jane Marker"},
            {"CODE": "Jane Marker", "TYPE": "text", "VALUE": "Never smoker"},
        ],
    )
    outcome = ingest(source, workspace)["observations"].outcome
    assert (outcome.accepted, outcome.rejected) == (1, 2)
    assert read_rows(workspace, "SELECT code FROM observations") == [("QALY",)]


def test_missing_details_stay_empty(source: Path, workspace: Path) -> None:
    """An empty value gets no alias, so nobody mistakes it for a real one."""
    write_table(source, "medications", [{"ENCOUNTER": " ", "PAYER": ""}])
    ingest(source, workspace)
    assert read_rows(
        workspace, "SELECT encounter_alias, payer_alias FROM medications"
    ) == [(None, None)]
    assert read_rows(workspace, "SELECT name_alias, ssn_alias FROM patients") == [
        (None, None)
    ]


def test_alias_collision_stops_the_run(
    source: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two patients must never become one person."""
    write_table(source, "patients", [{}, {"Id": "p2"}])
    monkeypatch.setattr(aliases, "make_alias", lambda *_: "0" * 64)
    with pytest.raises(IngestionError) as error:
        ingest(source, workspace)
    assert error.value.code == "ALIAS_COLLISION"


@pytest.mark.parametrize(
    ("birth", "start", "age"),
    [
        ("1990-06-15", "2008-06-14", 17),
        ("1990-06-15", "2008-06-15", 18),
        ("1990-06-15", "1990-06-15", 0),
        ("1990-12-31", "2008-01-01", 17),
        ("2000-02-29", "2018-02-28", 17),
        ("2000-02-29", "2018-03-01", 18),
        ("2000-02-29", "2020-02-28", 19),
        ("2000-02-29", "2020-02-29", 20),
        # The written day counts, even if it is another day in UTC.
        ("1990-06-15T00:00:00Z", "2008-06-14T23:30:00-05:00", 17),
    ],
)
def test_age_uses_the_written_birthday(
    source: Path, workspace: Path, birth: str, start: str, age: int
) -> None:
    """Age rises on the birthday. A 29 February birthday counts from 1 March."""
    write_table(source, "patients", [{"BIRTHDATE": birth}])
    write_table(source, "medications", [{"START": start}])
    ingest(source, workspace)
    assert read_rows(workspace, "SELECT age_at_start FROM medications") == [(age,)]


@pytest.mark.parametrize(
    ("birth", "warnings"),
    [("1888-01-02", {}), ("1887-01-01", {"IMPLAUSIBLE_AGE": 1})],
)
def test_impossible_age_is_flagged_and_kept(
    source: Path, workspace: Path, birth: str, warnings: dict[str, int]
) -> None:
    """Nobody is known to have passed 122 years, so the birth date is doubtful."""
    write_table(source, "patients", [{"BIRTHDATE": birth}])
    write_table(source, "medications", [{"START": "2010-01-01"}])
    outcome = ingest(source, workspace)["medications"].outcome
    assert (outcome.accepted, outcome.warnings) == (1, warnings)


def test_unknown_death_date_is_not_alive(source: Path, workspace: Path) -> None:
    """A death without a readable date stays marked as a death."""
    write_table(
        source,
        "patients",
        [
            {},
            {"Id": "p2", "DEATHDATE": "unknown"},
            {"Id": "p3", "DEATHDATE": "2020-01-01"},
        ],
    )
    ingest(source, workspace)
    assert sorted(
        read_rows(workspace, "SELECT death_recorded, death_date IS NULL FROM patients")
    ) == [(False, True), (True, False), (True, True)]


DATES = """
    SELECT patient_id, 'birth' AS name, birth_date AS day FROM patients
    UNION ALL SELECT patient_id, 'death', death_date FROM patients
    UNION ALL SELECT patient_id, 'condition start', start_date FROM conditions
    UNION ALL SELECT patient_id, 'condition stop', stop_date FROM conditions
    UNION ALL SELECT patient_id, 'drug start', start_date FROM medications
    UNION ALL SELECT patient_id, 'drug stop', stop_date FROM medications
    UNION ALL SELECT patient_id, 'test', observed_date FROM observations
    ORDER BY ALL
"""


def test_date_shift_moves_all_dates_of_a_patient_together(
    source: Path, workspace: Path
) -> None:
    """Each patient has one secret offset, so the gaps and the ages stay the same."""
    names = [f"p{number}" for number in range(12)]
    write_table(
        source, "patients", [{"Id": name, "DEATHDATE": "2020-02-29"} for name in names]
    )
    for table in ("conditions", "medications"):
        write_table(
            source, table, [{"PATIENT": name, "STOP": "2012-03-01"} for name in names]
        )
    write_table(source, "observations", [{"PATIENT": name} for name in names])
    ages = "SELECT patient_id, age_at_start FROM medications ORDER BY ALL"

    ingest(source, workspace)
    real_dates, real_ages = read_rows(workspace, DATES), read_rows(workspace, ages)
    ingest(source, workspace, shift_dates=True)
    shifted_dates = read_rows(workspace, DATES)
    assert read_rows(workspace, ages) == real_ages
    assert read_rows(workspace, "SELECT dates_shifted FROM dataset_meta") == [(True,)]

    offsets: dict[object, set[int]] = {}
    for real, shifted in zip(real_dates, shifted_dates, strict=True):
        assert real[:2] == shifted[:2]
        assert isinstance(real[2], date) and isinstance(shifted[2], date)
        offsets.setdefault(real[0], set()).add((shifted[2] - real[2]).days)
    assert len(real_dates) == 12 * 7
    assert all(len(days) == 1 for days in offsets.values())
    days = {offset for patient in offsets.values() for offset in patient}
    assert len(days) > 1
    assert all(1 <= abs(offset) <= 180 for offset in days)

    ingest(source, workspace, shift_dates=True)
    assert read_rows(workspace, DATES) == shifted_dates


def test_offsets_cover_the_whole_range_without_zero() -> None:
    """Each offset from -180 to 180 can occur, except 0."""
    offsets = {date_offset(KEY, f"p{number}") for number in range(10_000)}
    assert offsets == set(range(-180, 181)) - {0}


@pytest.mark.parametrize("birth", ["0001-01-01", "9999-12-31"])
def test_date_shift_out_of_range_stops_the_run(
    source: Path, workspace: Path, birth: str
) -> None:
    """A shifted date outside the years 1 to 9999 is an error, not a clipped date."""
    ingest(source, workspace)
    write_table(
        source, "patients", [{"Id": f"p{n}", "BIRTHDATE": birth} for n in range(20)]
    )
    with pytest.raises(IngestionError) as error:
        ingest(source, workspace, shift_dates=True)
    assert error.value.code == "CANDIDATE_INVALID"
    assert read_rows(workspace, "SELECT count(*) FROM patients") == [(1,)]


def test_date_shift_is_an_option_of_the_command(source: Path, workspace: Path) -> None:
    """The option is off, unless the user asks for it."""
    command = ["ingest", "--source", str(source), "--workspace", str(workspace)]
    query = "SELECT dates_shifted FROM dataset_meta"
    assert main(command) == 0
    assert read_rows(workspace, query) == [(False,)]
    assert main([*command, "--date-shift"]) == 0
    assert read_rows(workspace, query) == [(True,)]


def test_year_zero_is_not_a_date(source: Path, workspace: Path) -> None:
    """The dataset holds the years 1 to 9999. One wrong row must not stop the run."""
    write_table(
        source,
        "patients",
        [
            {},
            {"Id": "p2", "BIRTHDATE": "0000-01-01"},
            {"Id": "p3", "DEATHDATE": "0000-01-01"},
        ],
    )
    outcome = ingest(source, workspace)["patients"].outcome
    assert (outcome.accepted, outcome.rejected) == (2, 1)
    assert outcome.warnings == {"INVALID_DEATH_DATE": 1}
