"""Count a cohort in the published dataset. The CLI and the API both use this."""

from datetime import datetime
from decimal import Context, Decimal
from pathlib import Path

import duckdb
from pydantic import BaseModel

from medsurance.privacy.release import ReleasedCount, SuppressedCount, release
from medsurance.queries.models import CohortQuery, Operator
from medsurance.storage.workspace import open_snapshot
from medsurance.validation.checks import DataQuality

SQL_OPERATORS: dict[Operator, str] = {
    "gt": ">",
    "gte": ">=",
    "eq": "=",
    "lt": "<",
    "lte": "<=",
}


class DatasetStatus(BaseModel):
    """The active dataset. A row total could reveal a small count, so it has none."""

    snapshot_id: str
    rule_version: str
    dates_shifted: bool
    created_at: datetime
    # An older dataset did not save this, so nobody knows that it is clean.
    data_quality: DataQuality = "REVIEW_REQUIRED"


def read_status(workspace: Path) -> DatasetStatus:
    """Describe the active dataset.

    Raises:
        IngestionError: There is no dataset, or a publication takes too long.
    """
    with open_snapshot(workspace) as connection:
        return read_meta(connection)


def read_meta(connection: duckdb.DuckDBPyConnection) -> DatasetStatus:
    """Read the description that was published inside the open dataset."""
    result = connection.execute(
        "SELECT * REPLACE (epoch(created_at) AS created_at) FROM dataset_meta"
    )
    names = [name for name, *_ in result.description]
    [row] = result.fetchall()
    return DatasetStatus.model_validate(dict(zip(names, row, strict=True)))


def count_cohort(
    workspace: Path, query: CohortQuery
) -> ReleasedCount | SuppressedCount:
    """Count the patients who match all filters, and apply the privacy rule.

    The count and the description come from one connection, so a publication cannot
    mix two datasets in one answer.

    Raises:
        IngestionError: There is no dataset, or a publication takes too long.
    """
    sql, values = compile_query(query)
    with open_snapshot(workspace) as connection:
        [(count,)] = connection.execute(
            f"SELECT count(*) FROM ({sql})", values
        ).fetchall()
        meta = read_meta(connection)
    return release(count, meta.snapshot_id, meta.data_quality)


def compile_query(query: CohortQuery) -> tuple[str, dict[str, object]]:
    """Return the SQL that finds the matching patients, and its values.

    The SQL is made only of the fixed texts below. Each value of the user goes to
    DuckDB apart from the SQL, as a parameter.
    """
    values: dict[str, object] = {}
    first_medication = ""
    conditions = ["true"]

    if query.diagnosis_code is not None:
        values["diagnosis_code"] = query.diagnosis_code
        conditions.append(
            """
            EXISTS (
                FROM conditions AS diagnosis
                WHERE diagnosis.patient_id = patient.patient_id
                    AND diagnosis.code = $diagnosis_code
            )
            """
        )

    if query.medication is not None:
        values["medication"] = query.medication
        # Find the earliest start before the age is checked. A patient who started at
        # 17 stays out, also with a second prescription at 18.
        first_medication = """
            JOIN (
                SELECT
                    patient_id,
                    min(start_date) AS first_start,
                    arg_min(age_at_start, start_date) AS first_age
                FROM medications
                WHERE list_contains(string_split(generic_name, ' / '), $medication)
                GROUP BY patient_id
            ) AS first_medication USING (patient_id)
        """

    if query.minimum_age_at_first_medication is not None:
        values["minimum_age"] = query.minimum_age_at_first_medication
        conditions.append("first_age >= $minimum_age")

    if query.lab is not None:
        values["lab_code"] = query.lab.code
        values["lab_unit"] = query.lab.unit
        # DuckDB turns a Decimal of more than 38 digits into a rounded DOUBLE. The model
        # allows only zeros after the 20th decimal place, so this removes nothing else.
        values["lab_value"] = query.lab.value.quantize(
            Decimal("1e-20"), context=Context(prec=38)
        )
        after_start = (
            "AND lab.observed_date > first_start"
            if query.lab_timing == "after_first_medication"
            else ""
        )
        # One row must match every rule. A high value on one day and a later day with a
        # low value are not enough.
        conditions.append(
            f"""
            EXISTS (
                FROM observations AS lab
                WHERE lab.patient_id = patient.patient_id
                    AND lab.code = $lab_code
                    AND lab.unit_code = $lab_unit
                    AND lab.value_numeric {SQL_OPERATORS[query.lab.operator]}
                        CAST($lab_value AS DECIMAL(38, 20))
                    {after_start}
            )
            """
        )

    sql = f"""
        SELECT DISTINCT patient.patient_id
        FROM patients AS patient {first_medication}
        WHERE {" AND ".join(conditions)}
    """
    return sql, values
