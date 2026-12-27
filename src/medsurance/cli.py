"""Command line entry point."""

import argparse
import re
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import NoReturn

import duckdb

from medsurance import __version__
from medsurance.ingestion.source import IngestionError
from medsurance.ingestion.staging import ingest
from medsurance.queries.models import (
    OFFICIAL_PRESET,
    OFFICIAL_QUERY,
    QueryError,
    parse_query,
)
from medsurance.queries.service import count_cohort
from medsurance.validation.checks import DataQuality

QUALITY_MEANING: dict[DataQuality, str] = {
    "NO_REVIEW_FLAGS": "No rejected record was flagged for review.",
    "REVIEW_REQUIRED": "A rejected record could change the official answer, "
    "or this older dataset did not save the check.",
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
    query_parser = commands.add_parser("query", help="count the patients who match")
    query_parser.add_argument(
        "--workspace", type=Path, required=True, help="private folder of the dataset"
    )
    query_parser.add_argument(
        "--preset", choices=[OFFICIAL_PRESET], help="the official research question"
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

    start = time.perf_counter()
    try:
        if arguments.command == "query":
            return run_query(arguments)
        if arguments.command == "serve":
            return run_server(arguments.workspace, arguments.port)
        summary = ingest(
            arguments.source, arguments.workspace, shift_dates=arguments.date_shift
        )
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
            print(f"  {reason}: {count}")
        for warning, count in outcome.warnings.items():
            print(f"  {warning}: {count} (kept)")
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


def whole_number(text: str) -> int:
    """Read plain digits only. Python also reads "1_8" and " 18" as 18.

    Raises:
        ValueError: There is another character. The parser shows a safe message.
    """
    if not re.fullmatch("[0-9]+", text):
        raise ValueError
    return int(text)


def run_query(arguments: argparse.Namespace) -> int:
    """Print the count of a cohort, or say that it is hidden."""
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

    result = count_cohort(arguments.workspace, query)
    if result.status == "released":
        print(f"Patients who match: {result.count}")
        print("This count has not been checked by a second method.")
    else:
        print("Fewer than 10 patients match, so the count is hidden.")
    print(f"Dataset: {result.snapshot_id}")
    print(
        f"Data quality: {result.data_quality}. {QUALITY_MEANING[result.data_quality]}"
    )
    return 0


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
