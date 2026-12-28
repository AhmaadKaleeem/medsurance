"""Command line entry point."""

import argparse
import re
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import NoReturn, get_args

import duckdb

from medsurance import __version__
from medsurance.ingestion.source import IngestionError
from medsurance.ingestion.staging import STEP_COUNT, ingest
from medsurance.queries.models import (
    INGREDIENTS,
    OFFICIAL_PRESET,
    OFFICIAL_QUERY,
    Operator,
    QueryError,
    parse_query,
)
from medsurance.queries.service import count_cohort
from medsurance.validation.catalog import DIABETES_CODE, LAB_TESTS
from medsurance.validation.checks import DataQuality
from medsurance.verification.certificate import certificate_json
from medsurance.verification.compare import verify

OFFICIAL_QUESTION = (
    "How many patients have type 2 diabetes, first took metformin at age 18\n"
    "or older, and on a later day had an HbA1c (blood sugar) result above 5.7%?"
)
QUALITY_MEANING: dict[DataQuality, str] = {
    "NO_REVIEW_FLAGS": "No rejected record was found that could change this answer.",
    "REVIEW_REQUIRED": "A rejected record could change this answer, "
    "or this older dataset did not save the check.",
}
# The load report shows the meaning first and the code after it, for the documents.
REASON_MEANING = {
    "EXACT_DUPLICATE": "repeats an earlier row exactly",
    "MISSING_ID": "the patient ID is blank",
    "MISSING_PATIENT": "the patient ID is blank",
    "UNKNOWN_PATIENT": "the patient is not in the accepted patient list",
    "MISSING_CODE": "the diagnosis, drug or lab test code is blank",
    "INVALID_CODE": "the diagnosis or drug code has the wrong format",
    "MISSING_DATE": "the required date is blank",
    "INVALID_DATE": "a date is impossible or has the wrong format",
    "INVALID_DEATH_DATE": "the death date is impossible or has the wrong format",
    "NEGATIVE_DURATION": "the end is before the start",
    "BEFORE_BIRTH": "the date is before the patient was born",
    "AFTER_DEATH": "the date is after the patient died",
    "DEATH_BEFORE_BIRTH": "the death date is before the birth date",
    "IMPLAUSIBLE_AGE": "the patient would be too old, so the birth date is doubtful",
    "UNMAPPED_DRUG": "the drug is not in the reviewed list",
    "DRUG_CONFLICT": "the drug code and the drug name disagree",
    "DRUG_MATCHED_BY_NAME": "the drug code is unknown, so the drug name was used",
    "INVALID_TYPE": "the result is not marked as a number or as text",
    "MISSING_VALUE": "the result is blank",
    "INVALID_NUMBER": "the result should be a number, but it is not",
    "UNKNOWN_LAB_CODE": "the lab test is not in the reviewed list",
    "MISSING_UNIT": "the unit is blank",
    "UNSUPPORTED_UNIT": "the unit is not the one used for this lab test",
    "SUSPECTED_UNIT_MISMATCH": "the unit label looks wrong for this lab test",
    "IMPLAUSIBLE_VALUE": "the result is outside the expected range",
    "UNREVIEWED_TEXT": "the text result is not in the reviewed list",
}


class SafeParser(argparse.ArgumentParser):
    """A parser that does not repeat the typed text, which can be a path."""

    def error(self, message: str) -> NoReturn:
        """Stop with a message that is safe to show."""
        self.exit(
            2,
            "Error INVALID_COMMAND: Check the command with --help. "
            "Put quotes around a path that contains a space.\n",
        )


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line and return the process exit code."""
    parser = SafeParser(
        prog="medsurance",
        description="Local-first clinical cohort counts with privacy checks.",
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    commands = parser.add_subparsers(dest="command")
    ingest_parser = commands.add_parser("ingest", help="load a source folder")
    ingest_parser.add_argument(
        "--source", type=Path, required=True, help="folder with the four CSV files"
    )
    ingest_parser.add_argument(
        "--workspace", type=Path, required=True, help="private folder for the run"
    )
    ingest_parser.add_argument(
        "--date-shift",
        action="store_true",
        help="move all dates of each patient by one secret number of days",
    )
    commands.add_parser("catalog", help="list the terms that a query can use")
    query_parser = commands.add_parser("query", help="count the patients who match")
    query_parser.add_argument(
        "--workspace", type=Path, required=True, help="private folder of the dataset"
    )
    query_parser.add_argument(
        "--preset", choices=[OFFICIAL_PRESET], help="the official research question"
    )
    query_parser.add_argument(
        "--certificate", action="store_true", help="print a JSON certificate"
    )
    query_parser.add_argument("--diagnosis", help="SNOMED code, such as 44054006")
    query_parser.add_argument("--medication", help="ingredient, such as metformin")
    query_parser.add_argument(
        "--minimum-age",
        type=whole_number,
        help="age at the first start of the medication",
    )
    query_parser.add_argument("--lab-code", help="LOINC code, such as 4548-4")
    query_parser.add_argument("--lab-operator", help="gt, gte, eq, lt or lte")
    query_parser.add_argument("--lab-value", help="decimal number, such as 5.7")
    query_parser.add_argument("--lab-unit", help="unit of the lab test, such as %%")
    query_parser.add_argument("--lab-timing", help="any_date or after_first_medication")
    verify_parser = commands.add_parser(
        "verify", help="check the official answer with a second method"
    )
    verify_parser.add_argument(
        "--source", type=Path, required=True, help="folder that the dataset came from"
    )
    verify_parser.add_argument(
        "--workspace", type=Path, required=True, help="private folder of the dataset"
    )
    serve_parser = commands.add_parser("serve", help="start the API on this computer")
    serve_parser.add_argument(
        "--workspace", type=Path, required=True, help="private folder of the dataset"
    )
    serve_parser.add_argument(
        "--port",
        type=int,
        choices=range(1, 65536),
        default=8000,
        metavar="PORT",
        help="default: 8000",
    )
    arguments = parser.parse_args(argv)

    if arguments.command is None:
        parser.print_help()
        return 0
    if arguments.command == "catalog":
        print_catalog()
        return 0

    start = time.perf_counter()
    try:
        if arguments.command == "query":
            return run_query(arguments)
        if arguments.command == "verify":
            return run_verification(arguments.source, arguments.workspace)
        if arguments.command == "serve":
            return run_server(arguments.workspace, arguments.port)
        summary = ingest(
            arguments.source,
            arguments.workspace,
            shift_dates=arguments.date_shift,
            on_step=show_step,
        )
        show_step(STEP_COUNT, "Done")
    except (IngestionError, QueryError) as error:
        print(f"Error {error.code}: {error}", file=sys.stderr)
        return 1
    except duckdb.Error:
        # The original message can contain a source value, so do not show it.
        print(
            "Error DATABASE: The database step failed. "
            "Check the free disk space and memory, then run again.",
            file=sys.stderr,
        )
        return 1
    except OSError:
        # The original message can contain a path, so do not show it.
        print(
            "Error FILE_ACCESS: Check that each folder exists and allows access.",
            file=sys.stderr,
        )
        return 1

    seconds = time.perf_counter() - start

    print(f"All {len(summary)} files have the required columns.")
    for table, rows in summary.items():
        line = f"{table}.csv: {rows.loaded} loaded, {rows.failed} failed"
        if rows.extra_columns:
            line += f", {rows.extra_columns} extra column(s) not used"
        if rows.blank_lines:
            line += f", {rows.blank_lines} blank line(s)"
        print(line)
        outcome = rows.outcome
        print(
            f"  {outcome.accepted} accepted, {outcome.rejected} rejected, "
            f"{outcome.duplicates} duplicate(s) removed"
        )
        for reason, count in outcome.reasons.items():
            print(f"  {count}: {REASON_MEANING[reason]} ({reason})")
        for warning, count in outcome.warnings.items():
            print(f"  {count} kept: {REASON_MEANING[warning]} ({warning})")
        # A row that did not load could hold anything, so it needs a review too.
        needs_review = outcome.needs_review + rows.failed
        if needs_review:
            print(
                f"  Review {needs_review} record(s) "
                "that could change the research answer."
            )
    outcomes = [rows.outcome for rows in summary.values()]
    print(
        f"Total: {sum(rows.loaded for rows in summary.values())} loaded, "
        f"{sum(rows.failed for rows in summary.values())} failed, "
        f"{sum(outcome.accepted for outcome in outcomes)} accepted, "
        f"{sum(outcome.rejected for outcome in outcomes)} rejected, "
        f"{sum(outcome.duplicates for outcome in outcomes)} duplicate(s) removed "
        f"in {seconds:.2f} seconds"
    )
    print("The new dataset is active. It holds made-up IDs, not real identities.")
    return 0


def show_step(finished: int, name: str) -> None:
    """Print a bar of the finished steps. Steps differ in time, so show no percent."""
    bar = ("###" * finished).ljust(3 * STEP_COUNT, "-")
    # Without a flush, a pipe shows all the steps at the end.
    print(f"[{bar}] {finished}/{STEP_COUNT}  {name}", flush=True)


def print_catalog() -> None:
    """Print the terms that a query can use, one on each line for a text search."""
    print("Diagnosis, for --diagnosis. Any other SNOMED code also works.")
    print(f"  {DIABETES_CODE}  type 2 diabetes")
    print("\nMedication, for --medication")
    for ingredient in sorted(INGREDIENTS):
        print(f"  {ingredient}")
    print("\nLab test, for --lab-code and --lab-unit")
    for code, (unit, name) in sorted(LAB_TESTS.items(), key=lambda test: test[1][1]):
        print(f"  {code:<9} {unit:<16} {name}")
    print(
        f"\nComparison, for --lab-operator: {', '.join(get_args(Operator.__value__))}"
    )


def whole_number(text: str) -> int:
    """Read plain digits only. Python also reads "1_8" and " 18" as 18.

    Raises:
        ValueError: There is another character. The parser shows a safe message.
    """
    if not re.fullmatch("[0-9]+", text):
        raise ValueError
    return int(text)


def run_query(arguments: argparse.Namespace) -> int:
    """Print the question and its count in plain words, or say that it is hidden."""
    lab = {
        "code": arguments.lab_code,
        "operator": arguments.lab_operator,
        "value": arguments.lab_value,
        "unit": arguments.lab_unit,
    }
    filters = {
        "diagnosis_code": arguments.diagnosis,
        "medication": arguments.medication,
        "minimum_age_at_first_medication": arguments.minimum_age,
        "lab": lab if any(value is not None for value in lab.values()) else None,
        "lab_timing": arguments.lab_timing,
    }
    given = {name: value for name, value in filters.items() if value is not None}
    if arguments.preset and given:
        raise QueryError("PRESET_IS_FIXED")
    query = OFFICIAL_QUERY if arguments.preset else parse_query(given)

    if arguments.certificate:
        print(certificate_json(arguments.workspace, query))
        return 0

    result = count_cohort(arguments.workspace, query)
    # The saved data check and the verify command cover only the official question.
    if query == OFFICIAL_QUERY:
        question = OFFICIAL_QUESTION
        problems = QUALITY_MEANING[result.data_quality]
        checked = "Not by this command. Run verify to use a second method."
    else:
        question = "How many patients match your own filters?"
        problems = (
            "Not known. The check covers only the official question.\n"
            "Rejected records could change this answer."
        )
        checked = "No. The verify command checks only the official question."
    print(f"Question: {question}\n")
    if result.status == "released":
        print(f"Answer: {result.count} patients\n")
    else:
        print("Answer: hidden, because fewer than 10 patients match.\n")
    print(f"Problems found: {problems}")
    print(f"Double-checked: {checked}")
    print(f"Dataset: {result.snapshot_id}")
    return 0


def run_verification(source: Path, workspace: Path) -> int:
    """Print if a second method finds the same patients. Never print how many."""
    result = verify(source, workspace)
    print(f"Verification: {result.status}")
    if result.membership == "MATCH":
        print(
            "Patients: MATCH. The second method and the dataset agree on each patient."
        )
    else:
        print("Patients: MISMATCH. The two methods do not agree on each patient.")
    if result.status == "FAIL":
        print("Do not use the official answer of this dataset.")
    if result.status == "REVIEW_REQUIRED":
        print("A rejected record could change the answer. Review the rejected records.")
    print(
        "Checked: the official question, on this dataset and these source files only."
    )
    print(f"Dataset: {result.snapshot_id}")
    print(
        f"Rules: {result.rule_version}. "
        f"Dates shifted: {'yes' if result.dates_shifted else 'no'}."
    )
    return 0 if result.status == "PASS" else 1


def run_server(workspace: Path, port: int) -> int:
    """Serve the API to this computer only, until the user stops it."""
    # These imports are slow, and the other commands do not need them.
    import uvicorn

    from medsurance.api.app import create_app

    # The address is fixed, because there is no login. The access log is off, because
    # an address can hold any text that the user typed.
    uvicorn.run(
        create_app(workspace),
        host="127.0.0.1",
        port=port,
        access_log=False,
        limit_concurrency=16,
    )
    return 0
