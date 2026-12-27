"""Describe and check the four source CSV files.

The supported CSV form is UTF-8 text with comma separators. Each file uses one
kind of line end, line feed or Windows. A quoted value starts and ends next to
its separator, and two quotes inside it mean one quote. A quote inside a plain
value is text. A column name has no line break.
"""

import csv
import hashlib
import re
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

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


# Characters in one value. DuckDB also refuses a line of about this size.
MAX_VALUE_LENGTH = 2_000_000

QUOTED_VALUE = re.compile(rb'(^|,)"(?:[^"]|"")*"(?=,|\r?\n?$)')
SPACE_BEFORE_QUOTE = re.compile(rb'(?:^|,) +"')


class FailedRecord(NamedTuple):
    """A record that cannot load, with its number, byte range and reasons."""

    number: int
    start: int
    end: int
    reasons: list[str]


class RecordCheck(NamedTuple):
    """The records, blank lines and failed records in one source file."""

    records: int
    blank_lines: int
    failures: list[FailedRecord]


class IngestionError(Exception):
    """A problem that stops the run. The message is safe to show."""

    def __init__(self, code: str, message: str) -> None:
        """Keep the message and its stable code."""
        super().__init__(message)
        self.code = code


def hash_file(path: Path) -> str:
    """Return the SHA-256 digest of a file."""
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def read_header(path: Path, table: str) -> list[str]:
    """Return the column names in file order, after a check of the names.

    Raises:
        IngestionError: The header is unreadable, or a column is missing or repeated.
    """
    # A bad byte in a later row must not stop the header check.
    with path.open(encoding="utf-8-sig", errors="replace", newline="") as file:
        try:
            header = next(csv.reader(file, strict=True), [])
            # A stray quote can pair with a later one and hide the rows between.
            if any("\n" in name or "\r" in name for name in header):
                raise csv.Error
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
    if len(set(header)) != len(header):
        raise IngestionError("DUPLICATE_COLUMN", f"{path.name} has a repeated column.")
    return header


def check_records(path: Path, width: int) -> RecordCheck:
    """Find each record after the header, and the records that cannot load.

    This count does not depend on DuckDB, which can lose a row without an error.

    Raises:
        IngestionError: The end of a record is not certain.
    """
    csv.field_size_limit(MAX_VALUE_LENGTH)
    record_lines: list[bytes] = []
    records = blank_lines = 0
    failures = []

    with path.open("rb") as file:
        end = 0

        def read_lines() -> Iterator[str]:
            for line in file:
                record_lines.append(line)
                yield line.decode("utf-8", errors="replace")

        reader = csv.reader(read_lines(), strict=True)
        try:
            for position, values in enumerate(reader):
                # The reader takes only the lines that belong to this record.
                raw = b"".join(record_lines)
                record_lines.clear()
                start, end = end, end + len(raw)
                if position == 0:
                    continue
                if not values:
                    blank_lines += 1
                    continue
                records += 1

                # Readers disagree about a space before a quote, so the record
                # end is not certain.
                if b' "' in raw and SPACE_BEFORE_QUOTE.search(
                    QUOTED_VALUE.sub(rb"\1", raw)
                ):
                    raise csv.Error
                reasons = []
                if not is_utf8(raw):
                    reasons.append("INVALID_ENCODING")
                if len(values) < width:
                    reasons.append("MISSING_COLUMNS")
                if len(values) > width:
                    reasons.append("TOO_MANY_COLUMNS")
                if reasons:
                    failures.append(FailedRecord(records, start, end, reasons))
        except csv.Error:
            raise IngestionError(
                "AMBIGUOUS_ROWS",
                f"{path.name} has a row with no clear end, such as an open quote "
                "or a very long value.",
            ) from None
    return RecordCheck(records, blank_lines, failures)


def is_utf8(data: bytes) -> bool:
    """Return whether the bytes are valid UTF-8 text."""
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def copy_without(path: Path, failures: list[FailedRecord], target: Path) -> None:
    """Copy a source file, but leave out the failed records."""
    with path.open("rb") as file, target.open("wb") as copy:
        for failure in failures:
            while file.tell() < failure.start:
                copy.write(file.read(min(1 << 20, failure.start - file.tell())))
            file.seek(failure.end)
        shutil.copyfileobj(file, copy)
