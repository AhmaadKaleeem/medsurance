"""Command line entry point."""

import argparse
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import NoReturn

import duckdb

from medsurance import __version__
from medsurance.ingestion.source import IngestionError
from medsurance.ingestion.staging import ingest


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
    arguments = parser.parse_args(argv)

    if arguments.command is None:
        parser.print_help()
        return 0

    start = time.perf_counter()
    try:
        summary = ingest(
            arguments.source, arguments.workspace, shift_dates=arguments.date_shift
        )
    except IngestionError as error:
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
            "Error FILE_ACCESS: Check that both folders exist and allow access.",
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
