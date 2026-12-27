"""Load the source files into private DuckDB staging."""

import glob
import json
import tempfile
from dataclasses import dataclass
from pathlib import Path

import duckdb

from medsurance.ingestion.source import (
    SOURCE_COLUMNS,
    IngestionError,
    hash_file,
    read_header,
)

RULE_VERSION = "1.0"

# DuckDB finds the end of the row after these errors. After any other error,
# such as an unclosed quote, it can skip later rows and not report them.
RECOVERABLE_ERRORS = {
    "TOO MANY COLUMNS",
    "MISSING COLUMNS",
    "INVALID ENCODING",
}


@dataclass(frozen=True)
class TableSummary:
    """The number of rows that loaded and failed in one source file."""

    loaded: int
    failed: int


def ingest(source: Path, workspace: Path) -> dict[str, TableSummary]:
    """Load a source folder into staging, write the audit and delete staging.

    Raises:
        IngestionError: The source or the workspace is not usable.
    """
    source = source.resolve()
    workspace = workspace.resolve()
    if workspace.is_relative_to(source):
        raise IngestionError(
            "WORKSPACE_IN_SOURCE", "The workspace is inside the source folder."
        )
    paths = {table: source / f"{table}.csv" for table in SOURCE_COLUMNS}
    for path in paths.values():
        if not path.is_file():
            raise IngestionError("MISSING_FILE", f"{path.name} is missing.")

    runs = workspace / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    summary = {}
    audit = []
    # The connection closes first, so Windows can delete the folder.
    with (
        tempfile.TemporaryDirectory(prefix="run-", dir=runs) as run_folder,
        duckdb.connect(Path(run_folder) / "staging.duckdb") as connection,
    ):
        run_id = Path(run_folder).name
        connection.execute("SET temp_directory = ?", [run_folder])
        for table, path in paths.items():
            digest = hash_file(path)
            failures = load_table(connection, path, table)
            if hash_file(path) != digest:
                raise IngestionError(
                    "SOURCE_CHANGED", f"{path.name} changed during the run."
                )

            loaded = connection.table(table).count("*").fetchall()[0][0]
            summary[table] = TableSummary(loaded, len(failures))
            audit += [
                {
                    "run_id": run_id,
                    "source": path.name,
                    "locator_type": "byte_offset",
                    "locator": offset,
                    "disposition": "PARSE_FAILED",
                    "reason_codes": reasons,
                    "rule_version": RULE_VERSION,
                }
                for offset, reasons in failures.items()
            ]

        if summary["patients"].loaded == 0:
            raise IngestionError("NO_PATIENTS", "patients.csv has no usable row.")

    audits = workspace / "audits"
    audits.mkdir(exist_ok=True)
    (audits / f"{run_id}.jsonl").write_text(
        "".join(f"{json.dumps(entry)}\n" for entry in audit), encoding="utf-8"
    )
    return summary


def load_table(
    connection: duckdb.DuckDBPyConnection, path: Path, table: str
) -> dict[int, list[str]]:
    """Load one CSV file as text and return the rows that failed.

    Returns:
        The reason codes of each failed row, by its byte offset in the file.

    Raises:
        IngestionError: The header is wrong or the row limits are unknown.
    """
    # The names below come from SOURCE_COLUMNS, so they are safe in the SQL.
    file_columns = ", ".join(
        f"'{column}': 'VARCHAR'" for column in read_header(path, table)
    )
    try:
        # DuckDB reads by position and treats [ and * in a path as wildcards.
        connection.execute(
            f"""
            CREATE TABLE {table} AS
            SELECT
                row_number() OVER () AS record_number,
                {", ".join(SOURCE_COLUMNS[table])}
            FROM read_csv(
                ?,
                columns = {{{file_columns}}},
                auto_detect = false,
                header = true,
                delim = ',',
                quote = '"',
                escape = '"',
                store_rejects = true
            )
            """,
            [glob.escape(str(path))],
        )
        # The reject tables hold raw rows, so return only positions and types.
        # With Windows line endings, DuckDB points at the line feed before the row.
        rejects = connection.execute(
            """
            SELECT
                line_byte_position - 1
                    + coalesce(starts_with(csv_line, chr(10)), false)::INTEGER,
                list_sort(list_distinct(list(error_type::VARCHAR)))
            FROM reject_errors
            GROUP BY ALL
            ORDER BY ALL
            """
        ).fetchall()
        connection.execute("DROP TABLE reject_errors")
        connection.execute("DROP TABLE reject_scans")
    except duckdb.Error:
        # The DuckDB message can contain source values, so do not chain it.
        raise IngestionError(
            "LOAD_FAILED", f"{path.name} could not be loaded into staging."
        ) from None

    if any(set(errors) - RECOVERABLE_ERRORS for _, errors in rejects):
        raise IngestionError(
            "AMBIGUOUS_ROWS",
            f"{path.name} has a row with no clear end, such as an open quote.",
        )
    return {
        offset: [error.replace(" ", "_") for error in errors]
        for offset, errors in rejects
    }
