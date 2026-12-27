"""Command line entry point."""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

import duckdb

from medsurance import __version__
from medsurance.ingestion.source import IngestionError
from medsurance.ingestion.staging import ingest


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line and return the process exit code."""
    parser = argparse.ArgumentParser(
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

    try:
        summary = ingest(arguments.source, arguments.workspace)
    except IngestionError as error:
        print(f"Error {error.code}: {error}", file=sys.stderr)
        return 1
    except (OSError, duckdb.Error):
        # The original message can contain a path, so do not show it.
        print("Error FILE_ACCESS: A file or folder is not usable.", file=sys.stderr)
        return 1

    for table, rows in summary.items():
        print(f"{table}: {rows.loaded} loaded, {rows.failed} failed")
    return 0
