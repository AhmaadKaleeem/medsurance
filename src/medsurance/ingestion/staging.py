"""Run one ingestion, from the source files to the published dataset."""

import glob
import json
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import duckdb

from medsurance.ingestion.source import (
    SOURCE_COLUMNS,
    IngestionError,
    RecordCheck,
    check_records,
    copy_without,
    hash_file,
    read_header,
)
from medsurance.privacy.aliases import create_alias_tables
from medsurance.storage.candidate import build_candidate
from medsurance.storage.workspace import (
    delete_old,
    file_lock,
    load_key,
    publish,
    remove_stale_runs,
)
from medsurance.validation.checks import Outcome, validate

RULE_VERSION = "3.1"
# One step for each source file, then check, replace and save.
STEP_COUNT = len(SOURCE_COLUMNS) + 3


@dataclass(frozen=True)
class TableSummary:
    """The records, blank lines and extra columns in one source file."""

    loaded: int
    failed: int
    outcome: Outcome
    blank_lines: int = 0
    extra_columns: int = 0


def ingest(
    source: Path,
    workspace: Path,
    *,
    shift_dates: bool = False,
    on_step: Callable[[int, str], object] = lambda *_: None,
) -> dict[str, TableSummary]:
    """Load, check and publish a source folder, and write the audit.

    If any step fails, the dataset that was active before stays active.

    Args:
        source: The folder with the four CSV files. It is only read.
        workspace: The private folder for the key, the dataset and the audits.
        shift_dates: Move all dates of a patient by one secret number of days.
        on_step: Receives the number of finished steps and the name of the next
            step. The name has no path and no source value.

    Raises:
        IngestionError: The source or the workspace is not usable, or a check failed.
    """
    source = source.resolve()
    workspace = workspace.resolve()
    if workspace.is_relative_to(source) or source.is_relative_to(workspace):
        raise IngestionError(
            "FOLDERS_OVERLAP", "The source and the workspace must be separate folders."
        )
    paths = {table: source / f"{table}.csv" for table in SOURCE_COLUMNS}
    for path in paths.values():
        if not path.is_file():
            raise IngestionError("MISSING_FILE", f"{path.name} is missing.")

    digests = {table: hash_file(path) for table, path in paths.items()}
    headers = {table: read_header(path, table) for table, path in paths.items()}

    runs = workspace / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    remove_stale_runs(workspace)
    key = load_key(workspace)
    checks = {}
    audit = []
    run_folder = Path(tempfile.mkdtemp(prefix="run-", dir=runs))
    run_id = run_folder.name
    candidate = run_folder / "candidate.duckdb"
    try:
        # The lock shows other runs that this folder is in use.
        with file_lock(run_folder / "run.lock"):
            # The connection closes first, so Windows can delete the folder. All raw
            # data is gone before the new dataset is published.
            with (
                tempfile.TemporaryDirectory(
                    prefix="raw-", dir=run_folder
                ) as raw_folder,
                duckdb.connect(Path(raw_folder) / "staging.duckdb") as connection,
            ):
                connection.execute("SET temp_directory = ?", [raw_folder])
                for finished, (table, path) in enumerate(paths.items()):
                    on_step(finished, f"Reading {table}")
                    checks[table] = load_table(
                        connection, path, table, headers[table], Path(raw_folder)
                    )
                    audit += [
                        {
                            "run_id": run_id,
                            "source": path.name,
                            "locator_type": "byte_offset",
                            "locator": failure.start,
                            "row_status": "PARSE_FAILED",
                            "reason_codes": failure.reasons,
                            "rule_version": RULE_VERSION,
                        }
                        for failure in checks[table].failures
                    ]

                on_step(STEP_COUNT - 3, "Checking each row for errors (longest step)")
                outcomes = validate(connection)
                for table, path in paths.items():
                    audit += [
                        {
                            "run_id": run_id,
                            "source": path.name,
                            "locator_type": "record_number",
                            "locator": number,
                            "row_status": row_status,
                            "reason_codes": reasons,
                            "rule_version": RULE_VERSION,
                        }
                        for number, row_status, reasons in connection.execute(
                            f"""
                            SELECT
                                record_number,
                                row_status,
                                CASE
                                    WHEN row_status = 'ACCEPTED' THEN warning_codes
                                    ELSE reason_codes
                                END AS codes
                            FROM {table}_checked
                            WHERE len(codes) > 0
                            ORDER BY record_number
                            """
                        ).fetchall()
                    ]
                # A record that did not load could hold anything.
                needs_review = any(
                    outcomes[table].needs_review or checks[table].failures
                    for table in paths
                )
                on_step(
                    STEP_COUNT - 2, "Replacing names and ID numbers with made-up IDs"
                )
                create_alias_tables(connection, key, shift_dates=shift_dates)
                on_step(STEP_COUNT - 1, "Saving the new dataset")
                build_candidate(
                    connection,
                    candidate,
                    {table: outcome.accepted for table, outcome in outcomes.items()},
                    run_id,
                    RULE_VERSION,
                    dates_shifted=shift_dates,
                    data_quality=(
                        "REVIEW_REQUIRED" if needs_review else "NO_REVIEW_FLAGS"
                    ),
                )
                # Check all files at the end, so a change to an early file is found too.
                for table, path in paths.items():
                    if hash_file(path) != digests[table]:
                        raise IngestionError(
                            "SOURCE_CHANGED", f"{path.name} changed during the run."
                        )

            # Mode 0o700 lets only the owner and administrators open the folder.
            (workspace / "audits").mkdir(exist_ok=True)
            audit_folder = workspace / "audits" / run_id
            audit_folder.mkdir(mode=0o700)
            (audit_folder / "ingestion.jsonl").write_text(
                "".join(f"{json.dumps(entry)}\n" for entry in audit), encoding="utf-8"
            )
            # The verification needs to know which files this dataset came from.
            (audit_folder / "source.json").write_text(
                json.dumps(digests), encoding="utf-8"
            )
            publish(workspace, candidate, run_id)
    finally:
        delete_old(run_folder)

    return {
        table: TableSummary(
            loaded=check.records - len(check.failures),
            failed=len(check.failures),
            outcome=outcomes[table],
            blank_lines=check.blank_lines,
            extra_columns=len(headers[table]) - len(SOURCE_COLUMNS[table]),
        )
        for table, check in checks.items()
    }


def load_table(
    connection: duckdb.DuckDBPyConnection,
    path: Path,
    table: str,
    header: list[str],
    run_folder: Path,
) -> RecordCheck:
    """Load one CSV file as text, without the records that failed the check.

    Raises:
        IngestionError: The file is unreadable or a row is not accounted for.
    """
    check = check_records(path, len(header))
    csv_path = path
    if check.failures:
        # DuckDB then sees valid records only, so any DuckDB error stops the run.
        csv_path = run_folder / f"{table}-valid.csv"
        copy_without(path, check.failures, csv_path)

    # DuckDB reads by position, so an extra column needs a place in the list.
    # Its own name is untrusted text and must not reach the SQL.
    names = [
        column if column in SOURCE_COLUMNS[table] else f"extra_{position}"
        for position, column in enumerate(header)
    ]
    extra_names = [name for name in names if name not in SOURCE_COLUMNS[table]]
    file_columns = ", ".join(f"'{name}': 'VARCHAR'" for name in names)
    try:
        # The parallel reader can load a line inside a quoted value as a row.
        # Partitioning would replace a column when a folder is named STATE=MA.
        # DuckDB treats [ and * in a path as wildcards, so escape them.
        connection.execute(
            f"""
            CREATE TABLE {table} AS
            SELECT
                row_number() OVER () AS record_number,
                {", ".join([*SOURCE_COLUMNS[table], *extra_names])}
            FROM read_csv(
                ?,
                columns = {{{file_columns}}},
                auto_detect = false,
                header = true,
                delim = ',',
                quote = '"',
                escape = '"',
                allow_quoted_nulls = false,
                hive_partitioning = false,
                parallel = false
            )
            """,
            [glob.escape(str(csv_path))],
        )
        if check.failures:
            # Loaded rows are numbered 1, 2, 3. Give each its source position.
            connection.execute(
                f"""
                UPDATE {table}
                SET record_number = kept.source_number
                FROM (
                    SELECT
                        source_number,
                        row_number() OVER (ORDER BY source_number) AS loaded_number
                    FROM range(1, ?) AS numbers(source_number)
                    WHERE source_number NOT IN (SELECT unnest(?))
                ) AS kept
                WHERE {table}.record_number = kept.loaded_number
                """,
                [check.records + 1, [failure.number for failure in check.failures]],
            )
    except duckdb.Error:
        # The DuckDB message can contain source values, so do not chain it.
        raise IngestionError(
            "LOAD_FAILED",
            f"{path.name} could not be loaded. Check its line endings and disk space.",
        ) from None

    loaded = connection.table(table).count("*").fetchall()[0][0]
    if check.records != loaded + len(check.failures):
        raise IngestionError(
            "ROWS_NOT_CONSERVED", f"{path.name} has rows that are not accounted for."
        )
    return check
