"""Compare the patients of the second method with the patients of the pipeline.

Both sets exist only in memory. Only the result leaves this module.
"""

import csv
import hashlib
import json
import platform
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import duckdb
from pydantic import BaseModel

import medsurance
from medsurance.ingestion.source import SOURCE_COLUMNS, IngestionError, hash_file
from medsurance.privacy.aliases import NAMESPACE, make_alias
from medsurance.privacy.release import release
from medsurance.queries import service
from medsurance.queries.models import OFFICIAL_QUERY, CohortQuery
from medsurance.storage.workspace import (
    file_lock,
    load_key,
    open_snapshot,
    write_whole,
)
from medsurance.verification.reference import find_cohort

type Status = Literal["PASS", "FAIL", "REVIEW_REQUIRED"]


class Verification(BaseModel):
    """The result of one check, and what exactly was checked.

    It never holds a count, a patient or a hash of the patients.
    """

    # REVIEW_REQUIRED means that both methods agree, but a rejected record could change
    # the answer. Two methods cannot know what a damaged record said.
    status: Status
    membership: Literal["MATCH", "MISMATCH"]
    snapshot_id: str
    rule_version: str
    dates_shifted: bool
    query: CohortQuery
    source_sha256: dict[str, str]
    program_sha256: str
    python_version: str
    duckdb_version: str
    checked_at: datetime


def verify(source: Path, workspace: Path) -> Verification:
    """Check the official answer of the active dataset, patient by patient.

    The result is also saved in the private audit folder of the dataset.

    Raises:
        IngestionError: The dataset does not come from these source files, or
            something changed during the check.
    """
    with open_snapshot(workspace) as connection:
        dataset = service.read_meta(connection)
        sql, values = service.compile_query(OFFICIAL_QUERY)
        production = [alias for (alias,) in connection.execute(sql, values).fetchall()]
    answer = service.count_cohort(workspace, OFFICIAL_QUERY)

    audit_folder = workspace / "audits" / dataset.snapshot_id
    evidence_path = audit_folder / "verification.json"
    try:
        saved = json.loads((audit_folder / "source.json").read_text("utf-8"))
    except (FileNotFoundError, ValueError):
        raise IngestionError(
            "SOURCE_UNKNOWN",
            "The record of the source files is missing or damaged. "
            "Load the source again.",
        ) from None

    # Two checks at the same time would write the same file.
    with file_lock(audit_folder / "verification.lock"):
        # An old PASS must not stay if this check cannot finish.
        evidence_path.unlink(missing_ok=True)

        # Without this check, someone could change the source and use the result to
        # test who is in a hidden group.
        if saved != hash_source(source):
            raise IngestionError(
                "SOURCE_DIFFERENT", "The dataset was made from other source files."
            )
        changed = IngestionError(
            "CHANGED_DURING_CHECK", "The dataset or the source changed. Run again."
        )
        try:
            reference = find_cohort(source)
        except (csv.Error, ValueError):
            # The load could read these files, so they changed after the first hash.
            raise changed from None
        if saved != hash_source(source):
            raise changed

        key = load_key(workspace)
        expected = {
            make_alias(key, NAMESPACE, "patient", patient)
            for patient in reference.patients
        }
        same_patients = set(production) == expected and len(production) == len(expected)
        right_answer = release(len(expected), dataset.snapshot_id, dataset.data_quality)
        status: Status
        if not same_patients or answer != right_answer:
            status = "FAIL"
        elif reference.uncertain or dataset.data_quality == "REVIEW_REQUIRED":
            status = "REVIEW_REQUIRED"
        else:
            status = "PASS"

        # The hash of the program files shows which version of the rules was checked.
        program = hashlib.sha256()
        package = Path(medsurance.__file__).parent
        for path in sorted(package.rglob("*.py")):
            name = path.relative_to(package).as_posix()
            program.update(f"{name} {hash_file(path)}\n".encode())

        result = Verification(
            status=status,
            membership="MATCH" if same_patients else "MISMATCH",
            snapshot_id=dataset.snapshot_id,
            rule_version=dataset.rule_version,
            dates_shifted=dataset.dates_shifted,
            query=OFFICIAL_QUERY,
            source_sha256=saved,
            program_sha256=program.hexdigest(),
            python_version=platform.python_version(),
            duckdb_version=duckdb.__version__,
            checked_at=datetime.now(UTC),
        )
        # No run can publish a new dataset while this one is open.
        with open_snapshot(workspace) as connection:
            if service.read_meta(connection).snapshot_id != dataset.snapshot_id:
                raise changed
            write_whole(evidence_path, result.model_dump_json(indent=2).encode())
    return result


def hash_source(source: Path) -> dict[str, str]:
    """Return the SHA-256 of each source file."""
    return {table: hash_file(source / f"{table}.csv") for table in SOURCE_COLUMNS}
