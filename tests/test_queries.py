"""Test which patients a cohort query counts, and when it hides the count.

Every value in these tests is made up. No row comes from the supplied dataset.
"""

import hashlib
import json
import traceback
from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path

import duckdb
import pytest
from sources import write_cohort, write_people

from medsurance.ingestion.staging import ingest
from medsurance.privacy.aliases import NAMESPACE, make_alias
from medsurance.queries import service
from medsurance.queries.models import (
    OFFICIAL_QUERY,
    QUERY_ERRORS,
    CohortQuery,
    QueryError,
    parse_query,
)
from medsurance.queries.service import compile_query, count_cohort, read_status
from medsurance.storage.workspace import open_snapshot

type Rows = list[dict[str, str]]


type Case = dict[str, Rows]


def members(workspace: Path, query: CohortQuery) -> set[str]:
    """Return the source IDs of the patients who match. Only a test can do this.

    The made-up IDs come from the key of the workspace, so the test makes them again.
    """
    key = (workspace / "secrets" / "key.bin").read_bytes()
    names = {make_alias(key, NAMESPACE, "patient", name): name for name in ALL_PEOPLE}
    sql, values = compile_query(query)
    with open_snapshot(workspace) as connection:
        found = [
            names[alias] for (alias,) in connection.execute(sql, values).fetchall()
        ]
    assert len(found) == len(set(found))
    return set(found)


# Each patient differs from the others, so evidence of a wrong patient changes the
# result. The reason for each expected answer is worked out by hand from rules H1 to H3.
BORN_2000 = [{"BIRTHDATE": "2000-05-01"}]
LATE_LAB = [{"DATE": "2030-01-01"}]
COUNTED: dict[str, Case] = {
    "all-rules-met": {},
    "18th-birthday": {
        "patients": BORN_2000,
        "medications": [{"START": "2018-05-01"}],
        "observations": LATE_LAB,
    },
    "leap-day-birth-on-1-march": {
        "patients": [{"BIRTHDATE": "2000-02-29"}],
        "medications": [{"START": "2018-03-01"}],
        "observations": LATE_LAB,
    },
    "lab-on-the-next-day": {"observations": [{"DATE": "2010-01-02T00:00:00Z"}]},
    # In UTC this is still 1 January. The date as written is 2 January.
    "date-as-written": {"observations": [{"DATE": "2010-01-02T01:00:00+05:00"}]},
    "lab-between-two-starts": {
        "medications": [{"START": "2020-01-01"}, {"START": "2010-01-01"}]
    },
    "just-above": {"observations": [{"VALUE": "5.70000000000000000001"}]},
    "diagnosis-after-treatment": {"conditions": [{"START": "2020-01-01"}]},
    "repeated-evidence": {
        "conditions": [{}, {"START": "2011-01-01"}],
        "medications": [{}, {"START": "2011-01-01"}, {"ENCOUNTER": "e2"}],
        "observations": [{}, {"VALUE": "7"}, {"DATE": "2012-01-01"}],
    },
    "one-good-lab-of-three": {
        "observations": [
            {"DATE": "2009-01-01", "VALUE": "9.0"},
            {"DATE": "2012-01-01", "VALUE": "5.0"},
            {"DATE": "2013-01-01", "VALUE": "5.8"},
        ]
    },
}
NOT_COUNTED: dict[str, Case] = {
    # Together these three have all the evidence. No one of them has it alone.
    "only-a-diagnosis": {"medications": [], "observations": []},
    "only-a-drug": {"conditions": [], "observations": []},
    "only-a-lab-test": {"conditions": [], "medications": []},
    "no-diagnosis": {"conditions": []},
    "no-drug": {"medications": []},
    "no-lab-test": {"observations": []},
    "first-start-at-17-then-again-at-18": {
        "patients": BORN_2000,
        "medications": [{"START": "2019-01-01"}, {"START": "2017-06-01"}],
        "observations": LATE_LAB,
    },
    "day-before-18th-birthday": {
        "patients": BORN_2000,
        "medications": [{"START": "2018-04-30"}],
        "observations": LATE_LAB,
    },
    "leap-day-birth-on-28-february": {
        "patients": [{"BIRTHDATE": "2000-02-29"}],
        "medications": [{"START": "2018-02-28"}],
        "observations": LATE_LAB,
    },
    "lab-on-the-same-day": {"observations": [{"DATE": "2010-01-01T23:59:59Z"}]},
    "lab-on-the-day-before": {"observations": [{"DATE": "2009-12-31T08:00:00Z"}]},
    "exactly-5.7": {"observations": [{"VALUE": "5.7"}]},
    "just-below": {"observations": [{"VALUE": "5.69999999999999999999"}]},
    "value-and-date-from-different-tests": {
        "observations": [
            {"DATE": "2009-01-01", "VALUE": "9.0"},
            {"DATE": "2012-01-01", "VALUE": "5.0"},
        ]
    },
    "other-diagnosis": {"conditions": [{"CODE": "73211009"}]},
    "other-drug": {"medications": [{"CODE": "197361", "DESCRIPTION": ""}]},
    "other-lab-test": {"observations": [{"CODE": "20570-8"}]},
}

# A small group for the general filters. Most have the birthday 1 May 1980.
HUGE = "123456789012345678.12345678901234567890"
CLINIC: dict[str, Case] = {
    "ana": {},  # Type 2 diabetes, metformin at 29, HbA1c 6.1 one year later.
    "ben": {
        "conditions": [{}, {"START": "2012-01-01"}],
        "medications": [],
        "observations": [],
    },
    "cam": {
        "patients": [{"BIRTHDATE": "1990-05-01"}],  # Metformin at 19.
        "conditions": [{"CODE": "73211009"}],
        "observations": [{"DATE": "2009-01-01", "VALUE": "8"}],  # Before metformin.
    },
    "dee": {
        "conditions": [],
        "medications": [{"CODE": "857005", "DESCRIPTION": ""}],  # Two ingredients.
        "observations": [{"VALUE": "5.7"}],
    },
    "eli": {
        "conditions": [{"CODE": "73211009"}],
        "medications": [],
        "observations": [{"CODE": "20570-8", "VALUE": HUGE}],
    },
    "gus": {  # Metformin at 24, then at 39. The lab test is between them.
        "medications": [{"START": "2020-01-01"}, {"START": "2005-01-01"}],
        "observations": [{"DATE": "2006-01-01", "VALUE": "9.4"}],
    },
}
ALL_PEOPLE = [*COUNTED, *NOT_COUNTED, *CLINIC]


def test_official_question(tmp_path: Path) -> None:
    """Each clinical rule decides who is counted, among patients who all differ."""
    ingest(write_people(tmp_path / "source", COUNTED | NOT_COUNTED), tmp_path / "work")
    assert members(tmp_path / "work", OFFICIAL_QUERY) == set(COUNTED)
    assert count_cohort(tmp_path / "work", OFFICIAL_QUERY).count == 10


@pytest.fixture(scope="module")
def workspace(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Publish the small group."""
    folder = tmp_path_factory.mktemp("queries")
    ingest(write_people(folder / "source", CLINIC), folder / "work")
    return folder / "work"


def lab(**changes: object) -> dict[str, object]:
    """Return an HbA1c filter with some changes."""
    return {"code": "4548-4", "operator": "gt", "value": "5.7", "unit": "%", **changes}


def huge(operator: str, value: str) -> dict[str, object]:
    """Return a filter for the lab value with all 38 digits."""
    return lab(code="20570-8", operator=operator, value=value)


def metformin(age: int) -> dict[str, object]:
    """Return a filter for the age at the first metformin start."""
    return {"medication": "metformin", "minimum_age_at_first_medication": age}


AFTER = {"medication": "metformin", "lab_timing": "after_first_medication"}


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ({"diagnosis_code": "44054006"}, "ana ben gus"),
        ({"diagnosis_code": "73211009"}, "cam eli"),
        ({"diagnosis_code": "1"}, ""),
        ({"medication": "metformin"}, "ana cam gus"),
        ({"medication": "hydrocodone"}, "dee"),
        ({"medication": "acetaminophen"}, "dee"),
        ({"medication": "warfarin"}, ""),
        # The ages at the first start are 29, 19 and 24.
        (metformin(19), "ana cam gus"),
        (metformin(20), "ana gus"),
        (metformin(24), "ana gus"),
        (metformin(25), "ana"),
        (metformin(30), ""),
        # The HbA1c values are 6.1, 8, 5.7 and 9.4.
        ({"lab": lab(operator="gt", value="6.1")}, "cam gus"),
        ({"lab": lab(operator="gt", value="6.09999999999999999999")}, "ana cam gus"),
        ({"lab": lab(operator="gte", value="6.1")}, "ana cam gus"),
        ({"lab": lab(operator="gte", value="6.10000000000000000001")}, "cam gus"),
        ({"lab": lab(operator="eq", value="6.1")}, "ana"),
        ({"lab": lab(operator="eq", value="6.10000000000000000001")}, ""),
        ({"lab": lab(operator="lt", value="6.1")}, "dee"),
        ({"lab": lab(operator="lt", value="6.10000000000000000001")}, "ana dee"),
        ({"lab": lab(operator="lte", value="6.1")}, "ana dee"),
        ({"lab": lab(operator="lte", value="6.09999999999999999999")}, "dee"),
        ({"lab": lab(value=-1)}, "ana cam dee gus"),
        ({"lab": lab(value=Decimal("1E-19"))}, "ana cam dee gus"),
        ({"lab": lab(value=Decimal("1E+2"))}, ""),
        ({"lab": huge("eq", HUGE)}, "eli"),
        ({"lab": huge("gt", HUGE)}, ""),
        ({"lab": huge("gt", "123456789012345678.12345678901234567889")}, "eli"),
        ({"lab": huge("lt", "123456789012345678.12345678901234567891")}, "eli"),
        ({"diagnosis_code": "44054006", "medication": "metformin"}, "ana gus"),
        ({"diagnosis_code": "73211009", "medication": "metformin"}, "cam"),
        ({"diagnosis_code": "44054006", "lab": lab(value=9)}, "gus"),
        ({"medication": "metformin", "lab": lab()}, "ana cam gus"),
        ({**AFTER, "lab": lab()}, "ana gus"),
        ({**AFTER, "lab": lab(value=9)}, "gus"),
        ({**AFTER, "medication": "hydrocodone", "lab": lab(operator="eq")}, "dee"),
    ],
)
def test_filters_alone_and_together(
    workspace: Path, query: object, expected: str
) -> None:
    """Each filter works alone, and a patient must match all given filters."""
    assert members(workspace, parse_query(query)) == set(expected.split())


def test_events_are_not_patients(tmp_path: Path) -> None:
    """Twelve patients with three diagnosis events each are 12 patients, not 36."""
    events: Rows = [{}, {"START": "2011-01-01"}, {"ENCOUNTER": "e2"}]
    people: dict[str, Case] = {f"p{n}": {"conditions": events} for n in range(12)}
    ingest(write_people(tmp_path / "source", people), tmp_path / "work")
    with open_snapshot(tmp_path / "work") as connection:
        rows = connection.execute(
            "SELECT count(*) FROM conditions WHERE code = '44054006'"
        ).fetchall()
    assert rows == [(36,)]
    query = parse_query({"diagnosis_code": "44054006"})
    assert count_cohort(tmp_path / "work", query).count == 12


def test_first_medication_cannot_be_empty(workspace: Path) -> None:
    """Refuse an empty start or age. The query would skip it and use a later one."""
    with open_snapshot(workspace) as connection:
        optional = connection.execute(
            """
            SELECT column_name, is_nullable FROM duckdb_columns()
            WHERE table_name = 'medications'
                AND column_name IN ('start_date', 'age_at_start')
            ORDER BY column_name
            """
        ).fetchall()
    assert optional == [("age_at_start", False), ("start_date", False)]


INJECTION = "x' OR 1=1; DROP TABLE patients; --"


@pytest.mark.parametrize(
    ("query", "code"),
    [
        ({}, "NO_FILTER"),
        ({"lab_timing": "any_date"}, "NO_FILTER"),
        ([], "INVALID_QUERY"),
        (None, "INVALID_QUERY"),
        ({"sql": "SELECT * FROM patients"}, "INVALID_QUERY"),
        ({"diagnosis_code": "44054006", "table": "patients"}, "INVALID_QUERY"),
        ({"diagnosis_code": INJECTION}, "INVALID_QUERY"),
        ({"diagnosis_code": "44054006\n"}, "INVALID_QUERY"),
        ({"diagnosis_code": "\u0664\u0664"}, "INVALID_QUERY"),  # Arabic digits.
        ({"diagnosis_code": 44054006}, "INVALID_QUERY"),
        ({"medication": INJECTION}, "UNKNOWN_MEDICATION"),
        ({"medication": "Metformin"}, "UNKNOWN_MEDICATION"),
        ({"minimum_age_at_first_medication": 18}, "AGE_NEEDS_MEDICATION"),
        (
            {"medication": "metformin", "minimum_age_at_first_medication": "18"},
            "INVALID_QUERY",
        ),
        (
            {"medication": "metformin", "minimum_age_at_first_medication": -1},
            "INVALID_QUERY",
        ),
        (
            {"medication": "metformin", "minimum_age_at_first_medication": 123},
            "INVALID_QUERY",
        ),
        (
            {"medication": "metformin", "lab_timing": "after_first_medication"},
            "TIMING_NEEDS_MEDICATION_AND_LAB",
        ),
        (
            {"lab": lab(), "lab_timing": "after_first_medication"},
            "TIMING_NEEDS_MEDICATION_AND_LAB",
        ),
        ({"lab": lab(operator=">")}, "INVALID_QUERY"),
        ({"lab": lab(operator="> 0 OR 1=1 --")}, "INVALID_QUERY"),
        ({"lab": lab(code="0000-0")}, "UNKNOWN_LAB_CODE"),
        ({"lab": lab(unit="mmol/mol")}, "UNSUPPORTED_UNIT"),
        ({"lab": lab(table="patients")}, "INVALID_QUERY"),
        ({"lab": {"code": "4548-4"}}, "INVALID_QUERY"),
        ({"lab": lab(value=5.7)}, "INVALID_NUMBER"),
        ({"lab": lab(value="5_7")}, "INVALID_NUMBER"),
        ({"lab": lab(value=" 5.7")}, "INVALID_NUMBER"),
        ({"lab": lab(value="NaN")}, "INVALID_NUMBER"),
        ({"lab": lab(value=INJECTION)}, "INVALID_NUMBER"),
        ({"lab": lab(value=Decimal("Infinity"))}, "INVALID_QUERY"),
        ({"lab": lab(value=True)}, "INVALID_QUERY"),
        ({"lab": lab(value="5.700000000000000000001")}, "UNSUPPORTED_PRECISION"),
        ({"lab": lab(value="1" + "0" * 18)}, "UNSUPPORTED_PRECISION"),
    ],
)
def test_bad_query_is_refused(query: object, code: str) -> None:
    """A bad query gets a fixed message that never repeats the input."""
    with pytest.raises(QueryError) as caught:
        parse_query(query)
    assert caught.value.code == code
    assert str(caught.value) == QUERY_ERRORS[code]
    assert caught.value.__cause__ is None
    assert INJECTION not in "".join(traceback.format_exception(caught.value))


def active_id(workspace: Path) -> str:
    """Return the ID of the published dataset, from the file that names it."""
    text = (workspace / "active.json").read_text(encoding="utf-8")
    return str(json.loads(text)["snapshot_id"])


def test_small_counts_all_look_the_same(
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The answer for 0, 1 and 9 is the same. From 10, the real count is shown.

    A query writes nothing to the output or the log, so a hidden count cannot be there.
    """
    caplog.set_level("DEBUG")
    nobody = parse_query({"diagnosis_code": "1"})
    for patients in (1, 9, 10, 11):
        work = tmp_path / f"{patients}" / "work"
        ingest(write_cohort(tmp_path / f"{patients}" / "source", patients), work)
        dataset = {"snapshot_id": active_id(work), "data_quality": "NO_REVIEW_FLAGS"}
        hidden = {
            "status": "suppressed",
            "count": None,
            "reason": "minimum_cohort_size",
            **dataset,
        }
        shown = {"status": "released", "count": patients, **dataset}
        capfd.readouterr()
        caplog.clear()
        answer = count_cohort(work, OFFICIAL_QUERY).model_dump()
        assert answer == (shown if patients >= 10 else hidden)
        assert count_cohort(work, nobody).model_dump() == hidden
        assert (caplog.text, *capfd.readouterr()) == ("", "", "")


def test_part_of_an_ingredient_name_is_not_a_match(tmp_path: Path) -> None:
    """Ethinyl estradiol is another ingredient than estradiol."""
    drug = {"CODE": "1534809", "DESCRIPTION": ""}
    people: dict[str, Case] = {f"p{n}": {"medications": [drug]} for n in range(10)}
    ingest(write_people(tmp_path / "source", people), tmp_path / "work")
    for name, status in (
        ("ethinyl estradiol", "released"),
        ("estradiol", "suppressed"),
    ):
        query = parse_query({"medication": name})
        assert count_cohort(tmp_path / "work", query).status == status


@pytest.mark.parametrize(
    ("table", "row", "expected"),
    [
        pytest.param("observations", {}, "NO_REVIEW_FLAGS", id="clean"),
        pytest.param(
            "observations", {"UNITS": "mmol/mol"}, "REVIEW_REQUIRED", id="hba1c-unit"
        ),
        pytest.param(
            "medications", {"START": "never"}, "REVIEW_REQUIRED", id="metformin-date"
        ),
        pytest.param(
            "conditions", {"PATIENT": "ghost"}, "REVIEW_REQUIRED", id="diabetes-orphan"
        ),
        pytest.param(
            "conditions", {"CODE": "44054006.0"}, "REVIEW_REQUIRED", id="damaged-code"
        ),
        pytest.param(
            "observations", {"CODE": "45484"}, "REVIEW_REQUIRED", id="unknown-lab-code"
        ),
        pytest.param(
            "observations",
            {"CODE": "29303009", "VALUE": "Fake report", "TYPE": "text"},
            "NO_REVIEW_FLAGS",
            id="ecg-report",
        ),
        pytest.param(
            "patients", {"BIRTHDATE": "never"}, "REVIEW_REQUIRED", id="patient-date"
        ),
        pytest.param(
            "medications",
            {"CODE": "197361", "DESCRIPTION": "", "START": "never"},
            "NO_REVIEW_FLAGS",
            id="other-drug-cannot-change-the-official-answer",
        ),
    ],
)
def test_data_quality_is_the_same_for_every_query(
    tmp_path: Path, table: str, row: dict[str, str], expected: str
) -> None:
    """One rejected record can flag the whole dataset. No answer gives a number."""
    people: dict[str, Case] = {f"p{number}": {} for number in range(12)}
    if table == "patients":
        # Rows of a rejected patient also flag the dataset, so this one has no others.
        people["p0"] = dict.fromkeys(("conditions", "medications", "observations"), [])
        people["p0"]["patients"] = [row]
    else:
        people["p0"] = {table: [{}, {"ENCOUNTER": "e2", **row}]}
    ingest(write_people(tmp_path / "source", people), tmp_path / "work")
    for query in (OFFICIAL_QUERY, parse_query({"medication": "warfarin"})):
        answer = count_cohort(tmp_path / "work", query)
        assert answer.data_quality == expected
        assert set(answer.model_dump()) <= {
            "status",
            "count",
            "reason",
            "snapshot_id",
            "data_quality",
        }
    assert read_status(tmp_path / "work").data_quality == expected


def test_unreadable_record_needs_a_review(tmp_path: Path) -> None:
    """A record that did not load could hold anything."""
    source = write_cohort(tmp_path / "source", 10)
    with (source / "conditions.csv").open("a", encoding="utf-8") as file:
        file.write("one,value,too,few\n")
    ingest(source, tmp_path / "work")
    answer = count_cohort(tmp_path / "work", OFFICIAL_QUERY)
    assert (answer.count, answer.data_quality) == (10, "REVIEW_REQUIRED")


def test_older_dataset_needs_a_review(tmp_path: Path) -> None:
    """A dataset from before this status still answers, but nobody saved its state."""
    work = tmp_path / "work"
    ingest(write_cohort(tmp_path / "source", 10), work)
    name = active_id(work)
    with duckdb.connect(work / "snapshots" / f"{name}.duckdb") as connection:
        connection.execute("ALTER TABLE dataset_meta DROP COLUMN data_quality")
    answer = count_cohort(work, OFFICIAL_QUERY)
    assert answer.model_dump() == {
        "status": "released",
        "count": 10,
        "snapshot_id": name,
        "data_quality": "REVIEW_REQUIRED",
    }


def test_answer_never_mixes_two_datasets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A new dataset goes live directly after the first read of the old one.

    The count, the ID and the quality must still all describe the old one.
    """
    work = tmp_path / "work"
    ingest(write_cohort(tmp_path / "old", 10), work)
    old = active_id(work)
    people: dict[str, Case] = {f"p{number}": {} for number in range(11)}
    people["p0"] = {"observations": [{}, {"UNITS": "mmol/mol"}]}
    new_source = write_people(tmp_path / "new", people)

    @contextmanager
    def publish_after_reading(path: Path) -> Iterator[duckdb.DuckDBPyConnection]:
        with open_snapshot(path) as connection:
            yield connection
        if active_id(work) == old:
            ingest(new_source, work)

    monkeypatch.setattr(service, "open_snapshot", publish_after_reading)
    first = count_cohort(work, OFFICIAL_QUERY)
    second = count_cohort(work, OFFICIAL_QUERY)
    assert (first.count, first.snapshot_id, first.data_quality) == (
        10,
        old,
        "NO_REVIEW_FLAGS",
    )
    assert active_id(work) != old
    assert (second.count, second.snapshot_id, second.data_quality) == (
        11,
        active_id(work),
        "REVIEW_REQUIRED",
    )


def test_reader_cannot_leave_its_database(workspace: Path, tmp_path: Path) -> None:
    """The connection cannot write, reach other files or loosen its settings.

    The typed filters are the first barrier. This one stays if they ever fail.
    """
    secret = tmp_path / "secret.csv"
    secret.write_text("a\n1\n", encoding="utf-8")
    copy = tmp_path / "copy.csv"
    statements = [
        "DELETE FROM patients",
        "CREATE TABLE extra (a INTEGER)",
        f"FROM read_csv('{secret.as_posix()}')",
        f"FROM read_text('{secret.as_posix()}')",
        f"COPY patients TO '{copy.as_posix()}'",
        f"ATTACH '{(tmp_path / 'other.duckdb').as_posix()}'",
        "INSTALL httpfs",
        "SET enable_external_access = true",
        "SET memory_limit = '90GB'",
    ]
    with open_snapshot(workspace) as connection:
        for statement in statements:
            with pytest.raises(duckdb.Error):
                connection.execute(statement)
    assert not copy.exists()


def test_reader_settings(workspace: Path) -> None:
    """The database itself reports the limits of each reader.

    "0 bytes" means that patient data can never go to a temporary file.
    """
    expected = {
        "enable_external_access": False,
        "autoinstall_known_extensions": False,
        "autoload_known_extensions": False,
        "allow_community_extensions": False,
        "python_enable_replacements": False,
        "memory_limit": "1.8 GiB",
        "max_temp_directory_size": "0 bytes",
        "lock_configuration": True,
    }
    with open_snapshot(workspace) as connection:
        for name, value in expected.items():
            found = connection.execute("SELECT current_setting(?)", [name]).fetchall()
            assert (name, found) == (name, [(value,)])


def test_queries_do_not_change_the_dataset(workspace: Path) -> None:
    """The bytes of the database stay the same, and no file is added."""

    def fingerprint() -> dict[str, str]:
        return {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in (workspace / "snapshots").iterdir()
        }

    before = fingerprint()
    count_cohort(workspace, OFFICIAL_QUERY)
    assert fingerprint() == before
