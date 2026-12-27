"""Write made-up source folders for the tests."""

import csv
from pathlib import Path

from medsurance.ingestion.source import SOURCE_COLUMNS

VALID_VALUES = {
    "patients": {"Id": "p1", "BIRTHDATE": "1980-05-01"},
    "conditions": {
        "START": "2010-01-01",
        "PATIENT": "p1",
        "ENCOUNTER": "e1",
        "CODE": "44054006",
        "DESCRIPTION": "Diabetes",
    },
    "medications": {
        "START": "2010-01-01T08:00:00Z",
        "PATIENT": "p1",
        "ENCOUNTER": "e1",
        "CODE": "860975",
        "DESCRIPTION": "24 HR Metformin hydrochloride 500 MG Oral Tablet",
    },
    "observations": {
        "DATE": "2011-01-01T08:00:00Z",
        "PATIENT": "p1",
        "ENCOUNTER": "e1",
        "CODE": "4548-4",
        "DESCRIPTION": "Hemoglobin A1c",
        "VALUE": "6.1",
        "UNITS": "%",
        "TYPE": "numeric",
    },
}


def write_table(
    folder: Path, table: str, rows: list[dict[str, str]], extra: tuple[str, ...] = ()
) -> None:
    """Write one file. Each row changes some values of the valid row."""
    with (folder / f"{table}.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(
            file, [*SOURCE_COLUMNS[table], *extra], lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows({**VALID_VALUES[table], **row} for row in rows)


def write_source(folder: Path) -> Path:
    """Write a valid folder with one row in each file."""
    folder.mkdir(parents=True)
    for table in SOURCE_COLUMNS:
        write_table(folder, table, [{}])
    return folder


def write_people(
    folder: Path, people: dict[str, dict[str, list[dict[str, str]]]]
) -> Path:
    """Write different patients. By default each one matches the official question.

    Args:
        folder: The new folder.
        people: The rows of each patient, by patient ID and table. A table that is not
            here gets one valid row. An empty list gives the patient no row in it.
    """
    folder.mkdir(parents=True)
    for table in SOURCE_COLUMNS:
        link = "Id" if table == "patients" else "PATIENT"
        rows = [
            {link: person, **row}
            for person, case in people.items()
            for row in case.get(table, [{}])
        ]
        write_table(folder, table, rows)
    return folder


def write_cohort(folder: Path, patients: int) -> Path:
    """Write identical patients who match the official question."""
    return write_people(folder, {f"p{number}": {} for number in range(patients)})
