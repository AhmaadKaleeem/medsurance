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
    arguments = parser.parse_args(argv)

    if arguments.command is None:
        parser.print_help()
        return 0

    start = time.perf_counter()
    try:
        summary = ingest(arguments.source, arguments.workspace)
    except IngestionError as error:
        print(f"Error {error.code}: {error}", file=sys.stderr)
        return 1
    except (OSError, duckdb.Error):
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
    loaded = sum(rows.loaded for rows in summary.values())
    failed = sum(rows.failed for rows in summary.values())
    print(f"Total: {loaded} loaded, {failed} failed in {seconds:.2f} seconds")
    print("This is a raw load. No row has been checked or cleaned.")
    return 0
