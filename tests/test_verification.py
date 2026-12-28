"""Test the second method that checks the official answer, and what it may show.

Every value in these tests is made up. No row comes from the supplied dataset. The
expected patients are worked out by hand from rules H1 to H3.
"""

import ast
import json
import random
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from sources import write_cohort, write_people, write_table

from medsurance.cli import main
from medsurance.ingestion.source import IngestionError
from medsurance.ingestion.staging import ingest
from medsurance.queries import service
from medsurance.queries.models import OFFICIAL_QUERY, CohortQuery
from medsurance.queries.service import read_status
from medsurance.storage.workspace import open_snapshot
from medsurance.verification import compare, reference
from medsurance.verification.compare import verify
from medsurance.verification.reference import find_cohort

type Case = dict[str, list[dict[str, str]]]

BORN_2000 = [{"BIRTHDATE": "2000-05-01"}]
LATE_LAB = [{"DATE": "2030-01-01"}]
OTHER_DRUG = {"CODE": "314076", "DESCRIPTION": "lisinopril 10 MG Oral Tablet"}

IN_COHORT: dict[str, Case] = {
    "all-rules-met": {},
    # The 18th birthday is the first day at the age of 18.
    "18-today": {
        "patients": BORN_2000,
        "medications": [{"START": "2018-05-01"}],
        "observations": LATE_LAB,
    },
    # 2018 has no 29 February, so the birthday is 1 March.
    "leap-day": {
        "patients": [{"BIRTHDATE": "2000-02-29"}],
        "medications": [{"START": "2018-03-01"}],
        "observations": LATE_LAB,
    },
    "next-day": {"observations": [{"DATE": "2010-01-02T00:00:00Z"}]},
    # In UTC this is still 1 January. The date as written is 2 January.
    "written-date": {"observations": [{"DATE": "2010-01-02T01:00:00+05:00"}]},
    "just-above": {"observations": [{"VALUE": "5.70000000000000000001"}]},
    "diagnosis-years-later": {"conditions": [{"START": "2035-01-01"}]},
    # This lab is after the first start and before the second one.
    "between-two-starts": {
        "medications": [{"START": "2020-01-01"}, {"START": "2010-01-01"}]
    },
    "many-events": {
        "conditions": [{}, {"START": "2012-01-01"}],
        "observations": [{}, {"DATE": "2012-01-01"}, {"DATE": "2013-01-01"}],
    },
    "name-only": {"medications": [{"CODE": "9", "DESCRIPTION": "Metformin"}]},
    "stop-equals-start": {"medications": [{"STOP": "2010-01-01T08:00:00Z"}]},
    # Without two full times, only the calendar days are compared.
    "stop-without-time": {"medications": [{"STOP": "2010-01-01"}]},
    "stop-without-offset": {"medications": [{"STOP": "2010-01-01T07:00:00"}]},
    "events-on-birth-day": {
        "patients": [{"DEATHDATE": "1980-05-01"}],
        "conditions": [{"START": "1980-05-01"}],
    },
    "drug-by-text": {
        "medications": [{"CODE": "9", "DESCRIPTION": "Metformin  Hydrochloride"}]
    },
    "spaces-around-code": {"conditions": [{"CODE": "\xa044054006\r\n"}]},
    # The earliest row is not valid, so the next one is the earliest valid start.
    "bad-first-start": {
        "medications": [{"START": "2009-02-30"}, {}],
    },
}

NOT_IN_COHORT: dict[str, Case] = {
    # The first start is at 17. A second one at 18 does not help.
    "17-at-first-start": {
        "patients": BORN_2000,
        "medications": [{"START": "2018-04-30"}, {"START": "2018-06-01"}],
        "observations": LATE_LAB,
    },
    "leap-day-minus-1": {
        "patients": [{"BIRTHDATE": "2000-02-29"}],
        "medications": [{"START": "2018-02-28"}],
        "observations": LATE_LAB,
    },
    "exactly-5.7": {"observations": [{"VALUE": "5.70"}]},
    "same-day": {"observations": [{"DATE": "2010-01-01T23:59:59Z"}]},
    "before-start": {"observations": [{"DATE": "2009-12-31"}]},
    # High before the start and low after it. One result must meet both rules.
    "two-half-results": {
        "observations": [{"DATE": "2009-01-01", "VALUE": "9"}, {"VALUE": "5"}]
    },
    "other-disease": {"conditions": [{"CODE": "73211009"}]},
    "damaged-diagnosis": {"conditions": [{"CODE": "44054006.0"}]},
    "other-drug": {"medications": [OTHER_DRUG]},
    "other-lab": {"observations": [{"CODE": "1742-6", "UNITS": "U/L"}]},
    "other-unit": {"observations": [{"UNITS": "mmol/mol"}]},
    "no-unit": {"observations": [{"UNITS": ""}]},
    "text-value": {"observations": [{"TYPE": "text"}]},
    "impossible-percent": {"observations": [{"VALUE": "100.1"}]},
    "not-a-number": {"observations": [{"VALUE": "NaN"}]},
    "no-diagnosis": {"conditions": []},
    "no-drug": {"medications": []},
    "no-lab": {"observations": []},
    "no-birth-date": {"patients": [{"BIRTHDATE": ""}]},
    "stop-before-start": {
        "medications": [{"STOP": "2010-01-01T07:59:59Z"}],
    },
    # 09:00 at +05:00 is 04:00 in UTC, so the stop is before the start.
    "stop-before-start-by-offset": {
        "medications": [{"STOP": "2010-01-01T09:00:00+05:00"}],
    },
    "too-many-digits": {"observations": [{"VALUE": "0000000000000000006.1"}]},
    "too-many-decimals": {"observations": [{"VALUE": "6.100000000000000000001"}]},
    "damaged-drug-code": {
        "medications": [{"CODE": "9x", "DESCRIPTION": "metformin hydrochloride"}]
    },
    "too-long-drug-code": {
        "medications": [{"CODE": "9" * 19, "DESCRIPTION": "metformin hydrochloride"}]
    },
    # A vertical tab is not a space, so this text is not a reviewed one.
    "vertical-tab": {
        "medications": [{"CODE": "9", "DESCRIPTION": "metformin\vhydrochloride"}]
    },
    "before-birth": {"conditions": [{"START": "1970-01-01"}]},
    "drug-conflict": {"medications": [{"DESCRIPTION": OTHER_DRUG["DESCRIPTION"]}]},
}


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    """Return the path of a workspace that does not exist yet."""
    return tmp_path / "workspace"


def test_reference_finds_the_patients_worked_out_by_hand(tmp_path: Path) -> None:
    """The second method alone gives the expected patients, by name."""
    source = write_people(tmp_path / "source", IN_COHORT | NOT_IN_COHORT)
    assert find_cohort(source).patients == set(IN_COHORT)


@pytest.mark.parametrize("shift_dates", [False, True])
def test_production_has_exactly_the_reference_patients(
    tmp_path: Path, workspace: Path, shift_dates: bool
) -> None:
    """A dataset with moved dates must match the same patients as one without."""
    source = write_people(tmp_path / "source", IN_COHORT | NOT_IN_COHORT)
    ingest(source, workspace, shift_dates=shift_dates)

    result = verify(source, workspace)

    assert (result.membership, result.dates_shifted) == ("MATCH", shift_dates)
    # Rejected records about diabetes, metformin and HbA1c leave a doubt.
    assert result.status == "REVIEW_REQUIRED"


def test_clean_source_passes(tmp_path: Path, workspace: Path) -> None:
    """A match without a doubtful record is the only way to pass."""
    source = write_cohort(tmp_path / "source", 12)
    ingest(source, workspace)
    assert verify(source, workspace).status == "PASS"


@pytest.mark.parametrize(
    ("right", "wrong"),
    [
        ("lab.observed_date > first_start", "lab.observed_date >= first_start"),
        ("min(start_date)", "max(start_date)"),
        ("arg_min(age_at_start", "arg_max(age_at_start"),
        ("diagnosis.code = $diagnosis_code", "diagnosis.code <> $diagnosis_code"),
    ],
)
def test_wrong_production_rule_fails(
    tmp_path: Path,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    right: str,
    wrong: str,
) -> None:
    """The check notices a production query with one wrong rule."""
    source = write_people(tmp_path / "source", IN_COHORT | NOT_IN_COHORT)
    ingest(source, workspace)
    compile_query = service.compile_query

    def compile_wrong(query: CohortQuery) -> tuple[str, dict[str, object]]:
        sql, values = compile_query(query)
        assert right in sql
        return sql.replace(right, wrong), values

    monkeypatch.setattr(service, "compile_query", compile_wrong)

    result = verify(source, workspace)
    assert (result.membership, result.status) == ("MISMATCH", "FAIL")


def test_equal_counts_with_different_patients_fail(
    tmp_path: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Twelve patients are not the right twelve patients."""
    people: dict[str, Case] = {f"p{number}": {} for number in range(12)}
    source = write_people(tmp_path / "source", {**people, "out": {"conditions": []}})
    ingest(source, workspace)
    swapped = """
        SELECT patient_id FROM patients WHERE patient_id <> (
            SELECT min(patient_id) FROM conditions
        )
    """
    monkeypatch.setattr(service, "compile_query", lambda _: (swapped, {}))

    result = verify(source, workspace)
    assert (result.membership, result.status) == ("MISMATCH", "FAIL")


UNCERTAIN: list[tuple[str, dict[str, str]]] = [
    ("patients", {"BIRTHDATE": "never"}),
    ("patients", {"DEATHDATE": "1970-01-01"}),
    ("conditions", {"CODE": ""}),
    ("conditions", {"CODE": "44054006.0"}),
    ("conditions", {"START": "2010-13-01"}),
    ("medications", {"START": ""}),
    ("medications", {"CODE": "9", "DESCRIPTION": "Brand 5 MG"}),
    ("medications", {"CODE": "", "DESCRIPTION": "Metformin"}),
    ("medications", {"DESCRIPTION": "lisinopril 10 MG Oral Tablet"}),
    ("medications", {"CODE": "314076"}),
    # The code says lisinopril and nobody reviewed the text, so the drug is unknown.
    ("medications", {"CODE": "314076", "DESCRIPTION": "Brand 5 MG"}),
    ("observations", {"CODE": "LOINC 4548-4"}),
    ("observations", {"UNITS": "mmol/mol"}),
    ("observations", {"PATIENT": "ghost"}),
]
UNRELATED: list[tuple[str, dict[str, str]]] = [
    ("conditions", {"CODE": "73211009", "START": "never"}),
    ("medications", {**OTHER_DRUG, "START": "never"}),
    ("observations", {"CODE": "1742-6", "UNITS": "[iU]/L"}),
    ("observations", {"CODE": "29303009", "TYPE": "text", "VALUE": "Fake report"}),
]


@pytest.mark.parametrize(
    ("table", "row", "uncertain"),
    [(*case, True) for case in UNCERTAIN] + [(*case, False) for case in UNRELATED],
)
def test_doubtful_record_stops_a_pass(
    tmp_path: Path,
    workspace: Path,
    table: str,
    row: dict[str, str],
    uncertain: bool,
) -> None:
    """Both methods find the doubt on their own. A match alone is then not enough."""
    people: dict[str, Case] = {f"p{number}": {} for number in range(12)}
    people["p0"] = {table: [{}, row]}
    if table == "patients":
        people["p0"] = {}
        people["bad"] = {table: [row], "conditions": []}
        people["bad"] |= {"medications": [], "observations": []}
    source = write_people(tmp_path / "source", people)
    ingest(source, workspace)

    quality = "REVIEW_REQUIRED" if uncertain else "NO_REVIEW_FLAGS"
    assert find_cohort(source).uncertain is uncertain
    assert read_status(workspace).data_quality == quality
    result = verify(source, workspace)
    assert result.membership == "MATCH"
    assert result.status == ("REVIEW_REQUIRED" if uncertain else "PASS")


def test_broken_row_is_a_doubt_and_keeps_its_neighbors(
    tmp_path: Path, workspace: Path
) -> None:
    """A row with a missing value or bad bytes could hold anything."""
    source = write_cohort(tmp_path / "source", 12)
    with (source / "observations.csv").open("ab") as file:
        file.write(b"too,few\n\n2011-01-01,p1,e1,4548-4,\xff,6.1,%,numeric\n")
    ingest(source, workspace)

    assert find_cohort(source).uncertain
    assert verify(source, workspace).membership == "MATCH"


@pytest.mark.parametrize(
    "table", ["patients", "conditions", "medications", "observations"]
)
def test_reference_sees_each_broken_row(tmp_path: Path, table: str) -> None:
    """A blank line is nothing. A row that nobody can read could be anything."""
    path = write_cohort(tmp_path / "source", 1) / f"{table}.csv"
    valid = path.read_bytes()
    row = valid.splitlines()[1]
    for added, uncertain in [
        (b"", False),
        (b"\n", False),
        (b"too,few\n", True),
        (row + b",one more\n", True),
        (row.replace(b"p0", b"p\xff") + b"\n", True),
    ]:
        path.write_bytes(b"\xef\xbb\xbf" + valid + added)
        assert find_cohort(tmp_path / "source") == ({"p0"}, uncertain)


@pytest.mark.parametrize(
    ("table", "row", "uncertain"),
    [
        ("patients", {"Id": ""}, True),
        ("observations", {"VALUE": "0"}, True),
        ("observations", {"VALUE": "-6.1"}, True),
        ("observations", {"VALUE": "\u20036.1"}, True),
        ("observations", {"VALUE": "100"}, False),
        ("conditions", {"STOP": "2009-01-01"}, True),
        # The written days run backwards, but the offsets put the times in order.
        (
            "medications",
            {"START": "2010-01-02T00:30:00+05:00", "STOP": "2010-01-01T23:00:00Z"},
            True,
        ),
        ("medications", {"STOP": "2010-01-01T09:00:00+00:60"}, True),
        ("medications", {"STOP": "2010-01-01 09:00:00.123456Z"}, False),
        ("medications", {"START": "2010-01-01T08:00:00", "STOP": "2010-01-01"}, False),
        # The code is metformin, but the text is of another drug, or of two drugs.
        ("medications", {"DESCRIPTION": "captopril 25 mg oral tablet"}, True),
        ("medications", {"DESCRIPTION": "Metforminol 5 MG"}, True),
        ("medications", {"DESCRIPTION": "Metformin 5 MG / glipizide 5 MG"}, True),
        ("medications", {"DESCRIPTION": ""}, False),
        ("medications", {"CODE": "314076", "DESCRIPTION": "Brand 5 MG"}, True),
        # Both names are of other drugs, so this is not metformin.
        (
            "medications",
            {"CODE": "314076", "DESCRIPTION": "captopril 25 mg oral tablet"},
            False,
        ),
        # These have a name or a code that is reviewed as something else.
        (
            "medications",
            {"CODE": "9", "DESCRIPTION": "captopril 25 mg oral tablet"},
            False,
        ),
        ("observations", {"CODE": "10480-2", "TYPE": "text"}, False),
    ],
)
def test_reference_doubts_only_what_could_matter(
    tmp_path: Path, table: str, row: dict[str, str], uncertain: bool
) -> None:
    """The second method decides this without help from the pipeline."""
    source = write_cohort(tmp_path / "source", 1)
    link = "Id" if table == "patients" else "PATIENT"
    write_table(source, table, [{link: "p0"}, {link: "p0", **row}])
    assert find_cohort(source) == ({"p0"}, uncertain)


def test_two_records_for_one_patient_stop_the_reference(tmp_path: Path) -> None:
    """Two birth dates for one ID have no right answer. An exact repeat is fine."""
    source = write_cohort(tmp_path / "source", 2)
    write_table(source, "patients", [{"Id": "p0"}, {"Id": "p0"}, {"Id": "p1"}])
    assert find_cohort(source).patients == {"p0", "p1"}

    write_table(source, "patients", [{"Id": "p0"}, {"Id": "p0", "FIRST": "Fake"}])
    with pytest.raises(IngestionError) as error:
        find_cohort(source)
    assert error.value.code == "CONFLICTING_PATIENTS"


def test_other_source_is_refused(tmp_path: Path, workspace: Path) -> None:
    """Nobody can change the source to test who is in a hidden group."""
    source = write_cohort(tmp_path / "source", 3)
    ingest(source, workspace)
    write_cohort(tmp_path / "guess", 2)

    with pytest.raises(IngestionError) as error:
        verify(tmp_path / "guess", workspace)
    assert error.value.code == "SOURCE_DIFFERENT"
    assert not list(workspace.glob("audits/*/verification.json"))


@pytest.mark.parametrize(
    "table", ["patients", "conditions", "medications", "observations"]
)
def test_one_changed_file_is_refused(
    tmp_path: Path, workspace: Path, table: str
) -> None:
    """A change in any one file could test who is in a hidden group."""
    source = write_cohort(tmp_path / "source", 3)
    ingest(source, workspace)
    with (source / f"{table}.csv").open("ab") as file:
        file.write(b"\n")

    with pytest.raises(IngestionError) as error:
        verify(source, workspace)
    assert error.value.code == "SOURCE_DIFFERENT"


@pytest.mark.parametrize("damage", [b"", b'{"patients": "ab', b"\xff\xfe"])
def test_damaged_source_record_gives_a_safe_error(
    tmp_path: Path, workspace: Path, damage: bytes
) -> None:
    """A trace would show paths and the content of the file."""
    source = write_cohort(tmp_path / "source", 3)
    ingest(source, workspace)
    [saved] = workspace.glob("audits/*/source.json")
    saved.write_bytes(damage)

    with pytest.raises(IngestionError) as error:
        verify(source, workspace)
    assert error.value.code == "SOURCE_UNKNOWN"


@pytest.mark.parametrize("change", ["source", "dataset", "dataset later"])
def test_change_during_the_check_gives_no_result(
    tmp_path: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    """The result must belong to one source and one dataset."""
    source = write_cohort(tmp_path / "source", 12)
    ingest(source, workspace)
    count_cohort = service.count_cohort

    def change_then_find(folder: Path) -> reference.Cohort:
        cohort = find_cohort(folder)
        with (folder / "observations.csv").open("ab") as file:
            file.write(b"\n")
        return cohort

    def find_then_publish(folder: Path) -> reference.Cohort:
        cohort = find_cohort(folder)
        ingest(source, workspace)
        return cohort

    def publish_then_count(folder: Path, query: CohortQuery) -> object:
        ingest(source, folder)
        return count_cohort(folder, query)

    if change == "source":
        monkeypatch.setattr(compare, "find_cohort", change_then_find)
    elif change == "dataset later":
        monkeypatch.setattr(compare, "find_cohort", find_then_publish)
    else:
        monkeypatch.setattr(service, "count_cohort", publish_then_count)

    with pytest.raises(IngestionError) as error:
        verify(source, workspace)
    assert error.value.code == "CHANGED_DURING_CHECK"
    assert not list(workspace.glob("audits/*/verification.json"))


@pytest.mark.parametrize("content", [b"", b"A,B\n1,2\n", b'START,"open'])
def test_source_that_breaks_during_the_check_gives_a_safe_error(
    tmp_path: Path,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    content: bytes,
) -> None:
    """The first hash was right, and then the file changed before the reading."""
    source = write_cohort(tmp_path / "source", 3)
    ingest(source, workspace)

    def break_then_find(folder: Path) -> reference.Cohort:
        (folder / "conditions.csv").write_bytes(content)
        return find_cohort(folder)

    monkeypatch.setattr(compare, "find_cohort", break_then_find)
    command = ["verify", "--source", str(source), "--workspace", str(workspace)]
    assert main(command) == 1
    output = capsys.readouterr()
    assert output.err.startswith("Error CHANGED_DURING_CHECK: ")
    assert not output.out
    assert not list(workspace.glob("audits/*/verification.json"))


@pytest.mark.parametrize("doubt", [True, False])
def test_doubt_of_one_method_is_enough(
    tmp_path: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch, doubt: bool
) -> None:
    """One method alone sees a doubt: the second method, or the pipeline."""
    lab = {} if doubt else {"UNITS": "mmol/mol"}
    people: dict[str, Case] = {f"p{number}": {} for number in range(12)}
    source = write_people(
        tmp_path / "source", {**people, "p0": {"observations": [{}, lab]}}
    )
    ingest(source, workspace)
    cohort = find_cohort(source)._replace(uncertain=doubt)
    monkeypatch.setattr(compare, "find_cohort", lambda _: cohort)

    result = verify(source, workspace)
    assert (result.membership, result.status) == ("MATCH", "REVIEW_REQUIRED")


def test_wrong_public_answer_fails(
    tmp_path: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The right patients do not help if the shown count is wrong."""
    source = write_cohort(tmp_path / "source", 12)
    ingest(source, workspace)
    wrong = service.count_cohort(workspace, OFFICIAL_QUERY).model_copy(
        update={"count": 13}
    )
    monkeypatch.setattr(service, "count_cohort", lambda *_: wrong)
    result = verify(source, workspace)
    assert (result.membership, result.status) == ("MATCH", "FAIL")


def test_patient_listed_twice_fails(
    tmp_path: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The count is hidden here, so only the list shows that a patient counts twice."""
    source = write_cohort(tmp_path / "source", 3)
    ingest(source, workspace)
    sql, values = service.compile_query(OFFICIAL_QUERY)
    twice = f"{sql} UNION ALL {sql}"
    monkeypatch.setattr(service, "compile_query", lambda _: (twice, values))
    assert verify(source, workspace).status == "FAIL"


def test_old_result_does_not_outlive_a_failed_check(
    tmp_path: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An old PASS must not stay when a new check cannot finish."""
    source = write_cohort(tmp_path / "source", 3)
    ingest(source, workspace)
    verify(source, workspace)
    assert list(workspace.glob("audits/*/verification.json"))

    def stop(_: Path) -> reference.Cohort:
        raise OSError

    monkeypatch.setattr(compare, "find_cohort", stop)
    with pytest.raises(OSError):
        verify(source, workspace)
    assert not list(workspace.glob("audits/*/verification.json"))


def test_checks_at_the_same_time_wait_for_each_other(
    tmp_path: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two checks of one dataset write the same file, so they cannot overlap."""
    source = write_cohort(tmp_path / "source", 12)
    ingest(source, workspace)
    running: list[int] = []
    most_running: list[int] = []

    def find_slowly(folder: Path) -> reference.Cohort:
        running.append(1)
        most_running.append(len(running))
        time.sleep(0.3)
        running.pop()
        return find_cohort(folder)

    monkeypatch.setattr(compare, "find_cohort", find_slowly)
    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(lambda _: verify(source, workspace), range(3)))
    assert [result.status for result in results] == ["PASS"] * 3
    assert max(most_running) == 1


def test_dataset_without_a_saved_source_is_refused(
    tmp_path: Path, workspace: Path
) -> None:
    """An older dataset does not say which files it came from."""
    source = write_cohort(tmp_path / "source", 3)
    ingest(source, workspace)
    [saved] = workspace.glob("audits/*/source.json")
    saved.unlink()

    with pytest.raises(IngestionError) as error:
        verify(source, workspace)
    assert error.value.code == "SOURCE_UNKNOWN"


@pytest.mark.parametrize("patients", [0, 1, 9, 10, 11])
def test_command_never_shows_a_number(
    tmp_path: Path,
    workspace: Path,
    capsys: pytest.CaptureFixture[str],
    patients: int,
) -> None:
    """The output and the saved evidence are the same for every size of the group."""
    people: dict[str, Case] = {
        f"p{number}": {} if number < patients else {"conditions": []}
        for number in range(12)
    }
    source = write_people(tmp_path / "source", people)
    ingest(source, workspace)
    snapshot_id = read_status(workspace).snapshot_id

    command = ["verify", "--source", str(source), "--workspace", str(workspace)]
    assert main(command) == 0

    output = capsys.readouterr()
    assert output.err == ""
    assert output.out.splitlines() == [
        "Verification: PASS",
        "Patients: MATCH. The second method and the dataset agree on each patient.",
        "Checked: the official question, on this dataset and these source files only.",
        f"Dataset: {snapshot_id}",
        "Rules: 3.1. Dates shifted: no.",
    ]
    [evidence_path] = workspace.glob("audits/*/verification.json")
    assert evidence_path.parent.name == snapshot_id
    evidence = json.loads(evidence_path.read_text("utf-8"))
    assert set(evidence) == {
        "status",
        "membership",
        "snapshot_id",
        "rule_version",
        "dates_shifted",
        "query",
        "source_sha256",
        "program_sha256",
        "python_version",
        "duckdb_version",
        "checked_at",
    }
    assert set(evidence["source_sha256"]) == {
        "patients",
        "conditions",
        "medications",
        "observations",
    }
    assert evidence["query"]["lab"]["value"] == "5.7"


def test_failed_check_has_an_error_exit_and_shows_no_patient(
    tmp_path: Path,
    workspace: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A script can see the failure. The output does not say who or how many."""
    source = write_people(tmp_path / "source", {"Zz9Marker": {}, "p2": {}})
    ingest(source, workspace)
    nobody = "SELECT patient_id FROM patients WHERE false"
    monkeypatch.setattr(service, "compile_query", lambda _: (nobody, {}))

    command = ["verify", "--source", str(source), "--workspace", str(workspace)]
    assert main(command) == 1

    output = capsys.readouterr()
    assert output.out.startswith("Verification: FAIL\nPatients: MISMATCH.")
    [evidence_path] = workspace.glob("audits/*/verification.json")
    with open_snapshot(workspace) as connection:
        aliases = connection.execute("SELECT patient_id FROM patients").fetchall()
    shown = output.out + output.err + evidence_path.read_text("utf-8")
    assert "Zz9Marker" not in shown
    assert not any(alias in shown for (alias,) in aliases)


def test_verification_changes_neither_the_source_nor_the_dataset(
    tmp_path: Path, workspace: Path
) -> None:
    """Both are only read."""
    source = write_cohort(tmp_path / "source", 12)
    ingest(source, workspace)
    files = [*source.iterdir(), *(workspace / "snapshots").iterdir()]
    before = [path.read_bytes() for path in files]
    verify(source, workspace)
    assert [path.read_bytes() for path in files] == before


def test_reference_shares_only_the_reviewed_lists(tmp_path: Path) -> None:
    """The second method must not repeat a mistake of the first one."""
    tree = ast.parse(Path(reference.__file__).read_text("utf-8"))
    # A dot at the start of an import would hide the name of the package.
    assert not any(
        isinstance(node, ast.ImportFrom) and node.level for node in ast.walk(tree)
    )
    imported = {
        f"{node.module}.{name.name}"
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module
        for name in node.names
        if node.module.startswith("medsurance")
    }
    assert imported == {
        "medsurance.ingestion.source.IngestionError",
        "medsurance.validation.catalog.CATEGORIES",
        "medsurance.validation.catalog.DRUG_NAMES",
        "medsurance.validation.catalog.DRUG_TEXTS",
        "medsurance.validation.catalog.ECG_CODE",
        "medsurance.validation.catalog.LAB_UNITS",
    }
    modules = {
        name.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for name in node.names
    }
    assert modules <= {"csv", "re"}


PATIENT_VALUES = {
    "BIRTHDATE": [
        "1980-05-01",
        "2000-02-29",
        "2000-05-01",
        "",
        "2000-02-30",
        " 1990-01-01\t",
    ],
    "DEATHDATE": ["", "", "2024-01-01", "1970-01-01", "soon"],
}
EVENT_DATES = [
    "2010-01-01", "2010-01-01T08:00:00Z", "2010-01-01T23:30:00-05:00", "2010-01-02",
    "2010-01-02T01:00:00+05:00", "2018-02-28", "2018-03-01", "2018-04-30",
    "2018-05-01 00:00:00", "2018-05-02T00:00:00.123456Z", "2019-06-01", "1975-01-01",
    "", "2010-1-1", "20100101", "2010-01-01T24:00:00Z", "2010-01-01T08:00:00+05:60",
    "2010-01-01T08:00", "0000-01-01", "2010-W01-1", "２０１０-01-01",
]  # fmt: skip
EVENT_VALUES = {
    "conditions": {
        "CODE": ["44054006", "44054006", "44054006 ", "73211009", "44054006.0", "",
                 "４４054006"],
        "START": EVENT_DATES,
        "STOP": ["", "", *EVENT_DATES],
    },
    "medications": {
        "CODE": ["860975", "860975", "860975", "314076", "9", "", "x9"],
        "DESCRIPTION": [
            "24 HR Metformin hydrochloride 500 MG Oral Tablet", "METFORMIN",
            "metformin  hydrochloride",
            "lisinopril 10 MG Oral Tablet", "Glucophage", "",
            "Metformin / glipizide 5 MG",
            "metforminish 5 MG",
        ],
        "START": EVENT_DATES,
        "STOP": ["", "", *EVENT_DATES],
    },
    "observations": {
        "CODE": ["4548-4", "4548-4", "4548-4", "\u00a04548-4", "1742-6",
                 "17856-6", "", "72166-2"],
        "VALUE": ["6.1", "5.7", "5.70000000000000000001",
                  "5.700000000000000000001", "+6",
                  "100", "100.0001", "0", "-1", "1e1", "", "٦", "6.", ".6", "6_1",
                  " 7 ", "Never smoker"],
        "UNITS": ["%", "%", "%", " %", "", "mmol/mol", "U/L"],
        "TYPE": ["numeric", "numeric", "numeric", "text", "", "Numeric"],
        "DATE": EVENT_DATES,
    },
}  # fmt: skip


@pytest.mark.parametrize("seed", range(3))
def test_both_methods_agree_on_random_dirty_rows(
    tmp_path: Path, workspace: Path, seed: int
) -> None:
    """Two separate programs must agree on every patient, also with damaged values."""
    choose = random.Random(seed)

    def dirty(values: dict[str, list[str]]) -> dict[str, str]:
        # About a third of the values change, so many patients still match.
        return {
            column: choose.choice(options)
            for column, options in values.items()
            if choose.random() < 0.35
        }

    people: dict[str, Case] = {
        f"p{number}": {
            "patients": [dirty(PATIENT_VALUES)],
            **{
                table: [dirty(values) for _ in range(choose.randint(0, 3))]
                for table, values in EVENT_VALUES.items()
            },
        }
        for number in range(600)
    }
    source = write_people(tmp_path / "source", people)
    ingest(source, workspace, shift_dates=seed == 0)

    reference = find_cohort(source)
    assert 30 < len(reference.patients) < 570
    # The pipeline must also see each doubt that the second method sees.
    assert reference.uncertain
    assert read_status(workspace).data_quality == "REVIEW_REQUIRED"
    assert verify(source, workspace).membership == "MATCH"
