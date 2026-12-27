"""Build the candidate, a new database file that holds only approved data."""

from pathlib import Path
from typing import get_args

import duckdb

from medsurance.ingestion.source import IngestionError
from medsurance.validation.checks import DataQuality

ALIAS = "VARCHAR CHECK (regexp_full_match({column}, '[0-9a-f]{{64}}'))"
# Python and the API cannot hold a date outside these years.
DATE = "DATE CHECK ({column} BETWEEN DATE '0001-01-01' AND DATE '9999-12-31')"

QUALITY_VALUES = get_args(DataQuality.__value__)

# Only these tables and columns can be published. Each has its type and its rule.
PUBLISHED_COLUMNS = {
    "patients": {
        "patient_id": f"{ALIAS} PRIMARY KEY",
        "name_alias": ALIAS,
        "maiden_alias": ALIAS,
        "address_alias": ALIAS,
        "ssn_alias": ALIAS,
        "drivers_alias": ALIAS,
        "passport_alias": ALIAS,
        "birth_date": f"{DATE} NOT NULL",
        "death_date": DATE,
        # True with no death date means that the date is unknown, not a living patient.
        "death_recorded": "BOOLEAN NOT NULL",
    },
    "conditions": {
        "patient_id": f"{ALIAS} NOT NULL",
        "encounter_alias": ALIAS,
        "code": "VARCHAR NOT NULL",
        "start_date": f"{DATE} NOT NULL",
        "stop_date": f"{DATE} CHECK (stop_date >= start_date)",
    },
    "medications": {
        "patient_id": f"{ALIAS} NOT NULL",
        "encounter_alias": ALIAS,
        "payer_alias": ALIAS,
        "code": "VARCHAR NOT NULL",
        "generic_name": "VARCHAR NOT NULL",
        "start_date": f"{DATE} NOT NULL",
        "stop_date": f"{DATE} CHECK (stop_date >= start_date)",
        "age_at_start": "INTEGER NOT NULL CHECK (age_at_start >= 0)",
    },
    "observations": {
        "patient_id": f"{ALIAS} NOT NULL",
        "encounter_alias": ALIAS,
        "code": "VARCHAR NOT NULL",
        "observed_date": f"{DATE} NOT NULL",
        "value_type": "VARCHAR NOT NULL",
        "value_numeric": "DECIMAL(38, 20)",
        "value_text": "VARCHAR",
        "unit_code": """
            VARCHAR CHECK (CASE value_type
                WHEN 'numeric' THEN value_numeric IS NOT NULL AND value_text IS NULL
                    AND unit_code IS NOT NULL
                WHEN 'text' THEN value_text IS NOT NULL AND value_numeric IS NULL
                    AND unit_code IS NULL
                ELSE false
            END)
        """,
    },
    "dataset_meta": {
        "snapshot_id": "VARCHAR NOT NULL",
        "rule_version": "VARCHAR NOT NULL",
        "dates_shifted": "BOOLEAN NOT NULL",
        "created_at": "TIMESTAMPTZ NOT NULL",
        "data_quality": f"VARCHAR NOT NULL CHECK ({{column}} IN {QUALITY_VALUES})",
    },
}

# Each query reads accepted rows and takes identities only from the alias tables.
# The new row order hides the order of the source file. The offset is 0, unless the user
# asks for shifted dates. The age always comes from the real dates.
EVENT_JOINS = """
    JOIN patient_aliases AS patient ON patient.raw_id = event.patient_id
    LEFT JOIN encounter_aliases AS encounter ON encounter.raw_id = event.encounter_id
"""
PUBLISHED_ROWS = {
    "patients": """
        SELECT
            alias, name_alias, maiden_alias, address_alias,
            ssn_alias, drivers_alias, passport_alias,
            birth_date + offset_days, death_date + offset_days, death_text IS NOT NULL
        FROM valid_patients JOIN patient_aliases ON raw_id = patient_id
        ORDER BY alias
    """,
    "conditions": f"""
        SELECT
            patient.alias, encounter.alias, code,
            start_date + offset_days, stop_date + offset_days
        FROM valid_conditions AS event {EVENT_JOINS}
        ORDER BY ALL
    """,
    "medications": f"""
        SELECT
            patient.alias, encounter.alias, payer.alias, code, generic_name,
            start_date + offset_days, stop_date + offset_days,
            age_on(birth_date, start_date)
        FROM valid_medications AS event {EVENT_JOINS}
        LEFT JOIN payer_aliases AS payer ON payer.raw_id = event.payer_id
        ORDER BY ALL
    """,
    "observations": f"""
        SELECT
            patient.alias, encounter.alias, code, start_date + offset_days,
            value_type, value_numeric, value_text, unit_code
        FROM valid_observations AS event {EVENT_JOINS}
        ORDER BY ALL
    """,
}


def build_candidate(
    connection: duckdb.DuckDBPyConnection,
    path: Path,
    accepted: dict[str, int],
    snapshot_id: str,
    rule_version: str,
    *,
    dates_shifted: bool,
    data_quality: DataQuality,
) -> None:
    """Fill a new database file from staging, in one transaction.

    Raises:
        IngestionError: The candidate broke a rule. The transaction is rolled back.
    """
    connection.execute("ATTACH ? AS candidate", [str(path)])
    connection.begin()
    try:
        for table, columns in PUBLISHED_COLUMNS.items():
            definitions = ", ".join(
                f"{column} {rule.format(column=column)}"
                for column, rule in columns.items()
            )
            connection.execute(f"CREATE TABLE candidate.{table} ({definitions})")
        for table, query in PUBLISHED_ROWS.items():
            connection.execute(f"INSERT INTO candidate.{table} {query}")
        connection.execute(
            "INSERT INTO candidate.dataset_meta VALUES (?, ?, ?, now(), ?)",
            [snapshot_id, rule_version, dates_shifted, data_quality],
        )
        check_candidate(connection, accepted)
        connection.commit()
    except duckdb.ConstraintException:
        connection.rollback()
        # The DuckDB message can contain a value, so do not chain it.
        raise IngestionError(
            "CANDIDATE_INVALID",
            "The new dataset has a value that breaks a rule, "
            "such as a date outside the years 1 to 9999.",
        ) from None
    except BaseException:
        connection.rollback()
        raise
    connection.execute("CHECKPOINT candidate")
    connection.execute("DETACH candidate")


def check_candidate(
    connection: duckdb.DuckDBPyConnection, accepted: dict[str, int]
) -> None:
    """Check the whole candidate before the commit.

    Raises:
        IngestionError: A row is lost, or something is not approved for publication.
    """
    found = connection.execute(
        """
        SELECT table_name, column_name FROM duckdb_columns()
        WHERE database_name = 'candidate'
        """
    ).fetchall()
    approved = {
        (table, column)
        for table, columns in PUBLISHED_COLUMNS.items()
        for column in columns
    }
    if set(found) != approved:
        raise IngestionError(
            "CANDIDATE_INVALID", "The new dataset has a column that is not approved."
        )

    for table, expected in accepted.items():
        [(rows, orphans)] = connection.execute(
            f"""
            SELECT count(*), count(*) FILTER (
                patient_id NOT IN (SELECT patient_id FROM candidate.patients)
            )
            FROM candidate.{table}
            """
        ).fetchall()
        if rows != expected or orphans:
            raise IngestionError(
                "CANDIDATE_INVALID",
                f"The new dataset lost a row or a patient in {table}.",
            )

    # An alias column must not hold a raw identity. The other text columns must hold
    # reviewed words only. The rules for a code are in validation/checks.py.
    raw_identities = """
        SELECT unnest([Id, SSN, DRIVERS, PASSPORT, FIRST, LAST, MAIDEN, ADDRESS])
        FROM main.patients
        UNION ALL SELECT raw_id FROM encounter_aliases
        UNION ALL SELECT raw_id FROM payer_aliases
    """
    reviewed_words = {
        "generic_name": """
            SELECT code_name FROM drug_names UNION ALL SELECT text_name FROM drug_texts
        """,
        "value_text": "SELECT category FROM categories",
        "unit_code": "SELECT lab_unit FROM lab_units",
    }
    for table, column in sorted(approved):
        if column in reviewed_words:
            condition = f"{column} NOT IN ({reviewed_words[column]})"
        elif column == "patient_id" or column.endswith("_alias"):
            condition = (
                f"{column} IN (SELECT raw FROM ({raw_identities}) AS all_raw(raw))"
            )
        else:
            continue
        [(leaks,)] = connection.execute(
            f"SELECT count(*) FROM candidate.{table} WHERE {condition}"
        ).fetchall()
        if leaks:
            raise IngestionError(
                "CANDIDATE_INVALID", f"The new dataset has unreviewed text in {table}."
            )
