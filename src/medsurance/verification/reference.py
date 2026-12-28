"""Answer the official question again, from the source files, with plain Python.

This is the second method. It has no SQL and shares no rule with the pipeline, so one
mistake cannot make both methods wrong in the same way. The clinical codes, the limits
and the date rules are written here again on purpose.

It shares only the reviewed lists of drugs and lab tests, as data. If a list is wrong,
both methods can be wrong.
"""

import csv
import re
from collections.abc import Iterator
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import NamedTuple

from medsurance.ingestion.source import IngestionError
from medsurance.validation.catalog import (
    CATEGORIES,
    DRUG_NAMES,
    DRUG_TEXTS,
    ECG_CODE,
    LAB_UNITS,
)

DIABETES = "44054006"
METFORMIN = "860975"
HBA1C = "4548-4"
HBA1C_LIMIT = Decimal("5.7")
ADULT_AGE = 18

DATE_FORM = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
    r"([T ][0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?(Z|[+-][0-9]{2}:[0-5][0-9])?)?"
)
NUMBER_FORM = re.compile(r"[+-]?[0-9]{1,18}(\.[0-9]{1,20})?")
DIGITS = re.compile(r"[0-9]{1,18}")


class Cohort(NamedTuple):
    """The source IDs of the patients who match. Never show or save them.

    `uncertain` is true if a record that is not usable could change the answer.
    """

    patients: set[str]
    uncertain: bool


def find_cohort(source: Path) -> Cohort:
    """Find the patients who match the official question.

    An exact repeat of a row needs no rule, because it cannot change a set of patients
    or an earliest date.

    Raises:
        IngestionError: Two different records have the same patient ID.
    """
    uncertain = False

    born: dict[str, date] = {}
    patient_rows: dict[str, tuple[str, ...]] = {}
    for row, whole_row in read_rows(source, "patients", "Id", "BIRTHDATE", "DEATHDATE"):
        if not row:
            uncertain = True
            continue
        patient, birth_text, death_text = row
        if patient and patient_rows.setdefault(patient, whole_row) != whole_row:
            raise IngestionError(
                "CONFLICTING_PATIENTS",
                "patients.csv has different records with the same patient ID.",
            )
        birth, death = read_time(birth_text), read_time(death_text)
        if not patient or not birth or (death and death.date() < birth.date()):
            uncertain = True
            continue
        born[patient] = birth.date()

    # A diagnosis counts from any date, also after the first metformin.
    diabetic = set()
    for row, _ in read_rows(source, "conditions", "PATIENT", "CODE", "START", "STOP"):
        if not row:
            uncertain = True
            continue
        patient, code, start, stop = row
        if code == DIABETES and event_day(born.get(patient), start, stop):
            diabetic.add(patient)
        elif code == DIABETES or not DIGITS.fullmatch(code):
            uncertain = True

    first_metformin: dict[str, date] = {}
    for row, _ in read_rows(
        source, "medications", "PATIENT", "CODE", "DESCRIPTION", "START", "STOP"
    ):
        if not row:
            uncertain = True
            continue
        patient, code, text, start, stop = row
        is_metformin = names_metformin(code, text)
        if is_metformin is False:
            continue
        day = event_day(born.get(patient), start, stop)
        if is_metformin is None or day is None:
            uncertain = True
            continue
        first_metformin[patient] = min(day, first_metformin.get(patient, day))

    # Find the first start before the age. A patient who started at 17 stays out, also
    # with another start at 18.
    adults = {
        patient
        for patient, day in first_metformin.items()
        if age_on(born[patient], day) >= ADULT_AGE
    }

    other_tests = ({*LAB_UNITS, *CATEGORIES, ECG_CODE}) - {HBA1C}
    high_later = set()
    for row, _ in read_rows(
        source, "observations", "PATIENT", "CODE", "DATE", "VALUE", "UNITS", "TYPE"
    ):
        if not row:
            uncertain = True
            continue
        patient, code, taken, value, unit, kind = row
        if code in other_tests:
            continue
        day = event_day(born.get(patient), taken, "")
        percent = read_percent(value) if (unit, kind) == ("%", "numeric") else None
        if code != HBA1C or day is None or percent is None:
            uncertain = True
            continue
        # One result must be high and also be on a later day.
        if (
            patient in adults
            and day > first_metformin[patient]
            and percent > HBA1C_LIMIT
        ):
            high_later.add(patient)

    return Cohort(diabetic & adults & high_later, uncertain)


def read_rows(
    source: Path, table: str, *columns: str
) -> Iterator[tuple[list[str], tuple[str, ...]]]:
    """Give the wanted values of each row, and the whole row.

    A row with the wrong number of values or with bad bytes gives an empty list.
    """
    csv.field_size_limit(2_000_000)
    # A bad byte becomes a character that UTF-8 cannot write, so it is found below.
    with (source / f"{table}.csv").open(
        encoding="utf-8-sig", errors="surrogateescape", newline=""
    ) as file:
        rows = csv.reader(file, strict=True)
        header = next(rows, [])
        positions = [header.index(column) for column in columns]
        for row in rows:
            if not row:
                continue
            if len(row) != len(header) or re.search("[\ud800-\udfff]", "".join(row)):
                yield [], ()
                continue
            yield (
                [row[position].strip(" \t\n\r\xa0") for position in positions],
                (*row,),
            )


def read_time(text: str) -> datetime | None:
    """Read a date with an optional time, as written. Give None if it is not real."""
    if not DATE_FORM.fullmatch(text):
        return None
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def event_day(birth: date | None, start: str, stop: str) -> date | None:
    """Return the calendar day of an event, or None if the event is not valid.

    The patient must be known, and the event cannot be before the birth or end before
    it starts. The time counts only if both texts have one, with an offset in both or
    in neither.
    """
    started, stopped = read_time(start), read_time(stop)
    if birth is None or started is None or started.date() < birth:
        return None
    if not stop:
        return started.date()
    if stopped is None or stopped.date() < started.date():
        return None
    both_have_a_time = len(start) > len("2010-01-01") < len(stop)
    same_kind = (started.tzinfo is None) == (stopped.tzinfo is None)
    if both_have_a_time and same_kind and stopped < started:
        return None
    return started.date()


def names_metformin(code: str, text: str) -> bool | None:
    """Say if a medication row is metformin. None means that nobody can be sure.

    The code and the text must not name different drugs. An unlisted code needs a text
    that is reviewed in full.
    """
    text = re.sub(r"[ \t\n\r\f]+", " ", text.lower())
    words = f" {' '.join(re.findall('[a-z0-9]+', text))} "
    text_drug = DRUG_TEXTS.get(text)
    code_drug = "metformin" if code == METFORMIN else DRUG_NAMES.get(code)

    if text_drug:
        agrees = code_drug in (None, text_drug)
    elif code_drug and text:
        parts = code_drug.split(" / ")
        agrees = (
            all(f" {part} " in words for part in parts)
            and (" metformin " in words) == ("metformin" in parts)
            and text.count(" / ") < len(parts)
        )
    else:
        agrees = code_drug is not None

    drug = code_drug or text_drug
    if agrees and drug != "metformin":
        return False
    if agrees and (code_drug or DIGITS.fullmatch(code)):
        return True
    # The row is not usable. It does not matter if both names are of other drugs.
    if code_drug != "metformin" and text_drug not in (None, "metformin"):
        return False
    return None


def read_percent(text: str) -> Decimal | None:
    """Read an exact HbA1c percentage. Give None if it is not one."""
    if not NUMBER_FORM.fullmatch(text):
        return None
    value = Decimal(text)
    return value if 0 < value <= 100 else None


def age_on(birth: date, day: date) -> int:
    """Count the birthdays from the birth to a day.

    A person born on 29 February has the birthday on 1 March in other years.
    """
    had_birthday = (day.month, day.day) >= (birth.month, birth.day)
    return day.year - birth.year - (not had_birthday)
