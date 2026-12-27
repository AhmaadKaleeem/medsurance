"""Describe and check the four source CSV files."""

import csv
import hashlib
from pathlib import Path

SOURCE_COLUMNS = {
    "patients": (
        "Id",
        "BIRTHDATE",
        "DEATHDATE",
        "SSN",
        "DRIVERS",
        "PASSPORT",
        "PREFIX",
        "FIRST",
        "LAST",
        "SUFFIX",
        "MAIDEN",
        "MARITAL",
        "RACE",
        "ETHNICITY",
        "GENDER",
        "BIRTHPLACE",
        "ADDRESS",
        "CITY",
        "STATE",
        "COUNTY",
        "ZIP",
        "LAT",
        "LON",
        "HEALTHCARE_EXPENSES",
        "HEALTHCARE_COVERAGE",
    ),
    "conditions": (
        "START",
        "STOP",
        "PATIENT",
        "ENCOUNTER",
        "CODE",
        "DESCRIPTION",
    ),
    "medications": (
        "START",
        "STOP",
        "PATIENT",
        "PAYER",
        "ENCOUNTER",
        "CODE",
        "DESCRIPTION",
        "BASE_COST",
        "PAYER_COVERAGE",
        "DISPENSES",
        "TOTALCOST",
        "REASONCODE",
        "REASONDESCRIPTION",
    ),
    "observations": (
        "DATE",
        "PATIENT",
        "ENCOUNTER",
        "CODE",
        "DESCRIPTION",
        "VALUE",
        "UNITS",
        "TYPE",
    ),
}


class IngestionError(Exception):
    """A problem that stops the run. The message is safe to show."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def hash_file(path: Path) -> str:
    """Return the SHA-256 digest of a file."""
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def read_header(path: Path, table: str) -> list[str]:
    """Return the column names in file order, after a check of the set.

    Raises:
        IngestionError: A column is missing, repeated or unexpected.
    """
    # A bad byte in a later row must not stop the header check.
    with path.open(encoding="utf-8-sig", errors="replace", newline="") as file:
        try:
            header = next(csv.reader(file), [])
        except csv.Error:
            raise IngestionError(
                "INVALID_HEADER", f"{path.name} has an unreadable header."
            ) from None

    expected = SOURCE_COLUMNS[table]
    missing = [column for column in expected if column not in header]
    if missing:
        raise IngestionError(
            "MISSING_COLUMN", f"{path.name} has no column {', '.join(missing)}."
        )
    if set(header) - set(expected):
        raise IngestionError(
            "UNEXPECTED_COLUMN", f"{path.name} has an unexpected column."
        )
    if len(header) != len(expected):
        raise IngestionError("DUPLICATE_COLUMN", f"{path.name} has a repeated column.")
    return header
