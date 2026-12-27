"""Validate each staged record and normalize its values.

To normalize is to write the same thing in the same way each time.
Each record gets one row status: ACCEPTED, REJECTED or DUPLICATE. A rejected
record also gets the reasons.
"""

from dataclasses import dataclass, field
from typing import Literal

import duckdb

from medsurance.ingestion.source import IngestionError
from medsurance.validation.catalog import (
    CATEGORIES,
    DIABETES_CODE,
    DRUG_NAMES,
    DRUG_TEXTS,
    ECG_CODE,
    GLOBULIN_CODE,
    HBA1C_CODE,
    LAB_UNITS,
    TOTAL_PROTEIN_CODE,
)

# A date, or a date with a time and an optional timezone offset.
DATE_FORMAT = (
    r"\d{4}-\d{2}-\d{2}"
    r"([T ]([01]\d|2[0-3]):[0-5]\d:[0-5]\d(\.\d{1,6})?"
    r"(Z|[+-]([01]\d|2[0-3]):[0-5]\d)?)?"
)

# DECIMAL(38, 20) holds each number of this form without rounding.
NUMBER_FORMAT = r"[+-]?\d{1,18}(\.\d{1,20})?"

# A SNOMED or RxNorm code has digits only.
CODE_FORMAT = r"\d{1,18}"

# Nobody is known to have lived for longer than 122 years.
OLDEST_AGE = 122

# The reviewed codes that are not HbA1c. Any other code could be HbA1c, for example by
# another method.
OTHER_LAB_CODES = tuple(sorted({*LAB_UNITS, *CATEGORIES, ECG_CODE} - {HBA1C_CODE}))

# Each SELECT reads "marked" and names the values that the rules below use.
# DuckDB ignores letter case, so a plain "code" here means the raw CODE column.
# could_affect_cohort is false only if the code shows that the record is unrelated. A
# missing or damaged code could be any code. It is flagged and never corrected.
NORMALIZED_VALUES = {
    "patients": """
        SELECT
            record_number,
            is_duplicate,
            given(Id) AS patient_id,
            given(BIRTHDATE) AS birth_text,
            given(DEATHDATE) AS death_text,
            written_date(birth_text) AS birth_date,
            written_date(death_text) AS death_date,
            true AS could_affect_cohort
        FROM marked
    """,
    "conditions": f"""
        SELECT
            record_number,
            is_duplicate,
            given(PATIENT) AS patient_id,
            given(ENCOUNTER) AS encounter_id,
            given(CODE) AS code,
            given(START) AS start_text,
            given(STOP) AS stop_text,
            coalesce(
                given(marked.CODE) = '{DIABETES_CODE}'
                    OR NOT regexp_full_match(given(marked.CODE), '{CODE_FORMAT}'),
                true
            ) AS could_affect_cohort
        FROM marked
    """,
    "medications": """
        SELECT
            record_number,
            is_duplicate,
            given(PATIENT) AS patient_id,
            given(ENCOUNTER) AS encounter_id,
            given(PAYER) AS payer_id,
            given(CODE) AS code,
            given(START) AS start_text,
            given(STOP) AS stop_text,
            lower(regexp_replace(given(DESCRIPTION), '\\s+', ' ', 'g')) AS drug_text,
            -- Only words, with a space on each side, so a search finds whole words.
            ' ' || regexp_replace(drug_text, '[^a-z0-9]+', ' ', 'g') || ' '
                AS drug_words,
            code_name,
            string_split(code_name, ' / ') AS ingredients,
            -- The text agrees if it names each ingredient of the code. It must not have
            -- more parts between slashes. A drug after "and" is not found.
            coalesce(
                len(string_split(drug_text, ' / ')) <= len(ingredients)
                AND contains(drug_words, ' metformin ')
                    = list_contains(ingredients, 'metformin')
                AND len(list_filter(
                    ingredients,
                    lambda name: NOT contains(drug_words, ' ' || name || ' ')
                )) = 0,
                false
            ) AS text_agrees,
            CASE
                WHEN text_name IS NOT NULL
                THEN CASE WHEN coalesce(code_name, text_name) = text_name
                    THEN text_name END
                WHEN drug_text IS NULL OR text_agrees THEN code_name
            END AS generic_name,
            -- A drug without a sure name could be metformin under a brand name. It is
            -- not, if its whole text is reviewed as another drug.
            coalesce(code_name, generic_name, 'metformin') = 'metformin'
                OR (generic_name IS NULL AND coalesce(text_name, 'metformin')
                    = 'metformin')
                AS could_affect_cohort
        FROM marked
        LEFT JOIN drug_names ON drug_code = given(marked.CODE)
        LEFT JOIN drug_texts ON reviewed_text
            = lower(regexp_replace(given(marked.DESCRIPTION), '\\s+', ' ', 'g'))
    """,
    "observations": f"""
        SELECT
            record_number,
            is_duplicate,
            given(PATIENT) AS patient_id,
            given(ENCOUNTER) AS encounter_id,
            given(CODE) AS code,
            given(DATE) AS start_text,
            NULL::VARCHAR AS stop_text,
            given(TYPE) AS value_type,
            given(VALUE) AS raw_value,
            CASE
                WHEN value_type = 'numeric'
                    AND regexp_full_match(raw_value, '{NUMBER_FORMAT}')
                THEN CAST(raw_value AS DECIMAL(38, 20))
            END AS value_numeric,
            CASE WHEN value_type = 'text' THEN category END AS value_text,
            given(UNITS) AS raw_unit,
            CASE WHEN value_type = 'numeric' THEN lab_unit END AS unit_code,
            given(marked.CODE) IN (SELECT lab_code FROM lab_units) AS is_known_lab,
            coalesce(given(marked.CODE) NOT IN {OTHER_LAB_CODES}, true)
                AS could_affect_cohort
        FROM marked
        LEFT JOIN lab_units
            ON lab_code = given(marked.CODE) AND lab_unit = given(UNITS)
        LEFT JOIN categories
            ON category_code = given(marked.CODE) AND category = given(marked.VALUE)
    """,
}

EVENT_RULES = {
    "MISSING_PATIENT": "patient_id IS NULL",
    "UNKNOWN_PATIENT": "patient_id IS NOT NULL AND birth_date IS NULL",
    "MISSING_CODE": "code IS NULL",
    "MISSING_DATE": "start_text IS NULL",
    "INVALID_DATE": """
        (start_text IS NOT NULL AND start_date IS NULL)
        OR (stop_text IS NOT NULL AND stop_date IS NULL)
    """,
    # Compare the times only if both have an offset or neither has one.
    "NEGATIVE_DURATION": """
        stop_date < start_date
        OR (
            has_offset(start_text) = has_offset(stop_text)
            AND full_timestamp(stop_text) < full_timestamp(start_text)
        )
    """,
    "BEFORE_BIRTH": "start_date < birth_date",
}

# Codes are published as written, and other text could be a name. A lab code does not
# need this rule, because it must be in a reviewed list.
CODE_RULE = {"INVALID_CODE": f"NOT regexp_full_match(code, '{CODE_FORMAT}')"}

# A condition that is NULL does not reject, so each one handles missing values.
REJECT_RULES = {
    "patients": {
        "MISSING_ID": "patient_id IS NULL",
        "MISSING_DATE": "birth_text IS NULL",
        "INVALID_DATE": "birth_text IS NOT NULL AND birth_date IS NULL",
        "DEATH_BEFORE_BIRTH": "death_date < birth_date",
    },
    "conditions": {**EVENT_RULES, **CODE_RULE},
    "medications": {
        **EVENT_RULES,
        **CODE_RULE,
        "UNMAPPED_DRUG": """
            code IS NOT NULL AND code_name IS NULL AND generic_name IS NULL
        """,
        "DRUG_CONFLICT": "code_name IS NOT NULL AND generic_name IS NULL",
    },
    "observations": {
        **EVENT_RULES,
        "INVALID_TYPE": "value_type IS NULL OR value_type NOT IN ('numeric', 'text')",
        "MISSING_VALUE": "raw_value IS NULL",
        "INVALID_NUMBER": """
            value_type = 'numeric' AND raw_value IS NOT NULL AND value_numeric IS NULL
        """,
        "UNKNOWN_LAB_CODE": "value_type = 'numeric' AND NOT is_known_lab",
        "MISSING_UNIT": "value_type = 'numeric' AND is_known_lab AND raw_unit IS NULL",
        "UNSUPPORTED_UNIT": f"""
            value_type = 'numeric' AND is_known_lab
            AND raw_unit IS NOT NULL AND unit_code IS NULL
            AND NOT (code = '{GLOBULIN_CODE}' AND raw_unit = 'g/L')
        """,
        # The g/L values are in the g/dL range, so the label cannot be trusted.
        "SUSPECTED_UNIT_MISMATCH": f"""
            value_type = 'numeric' AND code = '{GLOBULIN_CODE}' AND raw_unit = 'g/L'
        """,
        # HbA1c is a percentage. The 20 g/dL limit is a quality check for this dataset,
        # not a medical limit. A value above it is never divided by ten.
        "IMPLAUSIBLE_VALUE": f"""
            unit_code IS NOT NULL AND (
                (code = '{HBA1C_CODE}' AND (value_numeric <= 0 OR value_numeric > 100))
                OR (code = '{TOTAL_PROTEIN_CODE}' AND value_numeric > 20)
            )
        """,
        "UNREVIEWED_TEXT": """
            value_type = 'text' AND raw_value IS NOT NULL AND value_text IS NULL
        """,
    },
}

# A warning describes an accepted record. It never removes the record.
WARNING_RULES = {
    # The death date is optional. Unknown does not mean that the patient is alive.
    "patients": {"INVALID_DEATH_DATE": "death_text IS NOT NULL AND death_date IS NULL"},
    "conditions": {"AFTER_DEATH": "start_date > death_date"},
    "medications": {
        "AFTER_DEATH": "start_date > death_date",
        "DRUG_MATCHED_BY_NAME": "code_name IS NULL AND generic_name IS NOT NULL",
        # The birth date is doubtful. It is reported and never replaced by a guess.
        "IMPLAUSIBLE_AGE": f"age_on(birth_date, start_date) > {OLDEST_AGE}",
    },
    "observations": {"AFTER_DEATH": "start_date > death_date"},
}


# REVIEW_REQUIRED means that a rejected or unreadable record could change the answer to
# the official question. It never says how many records, or which ones.
type DataQuality = Literal["NO_REVIEW_FLAGS", "REVIEW_REQUIRED"]


@dataclass(frozen=True)
class Outcome:
    """How many records of one file were accepted, rejected or repeated.

    `needs_review` counts the rejected records that could change the cohort. A cohort
    is the group of patients who match the research question. Such a record is about
    a patient, diabetes, metformin, HbA1c or an unknown drug.
    """

    accepted: int
    rejected: int
    duplicates: int
    reasons: dict[str, int] = field(default_factory=dict)
    warnings: dict[str, int] = field(default_factory=dict)
    needs_review: int = 0


def validate(connection: duckdb.DuckDBPyConnection) -> dict[str, Outcome]:
    """Check every loaded record, one table at a time.

    For each table, this creates `<table>_checked` with one row for each staged
    record. The view `valid_<table>` holds the accepted rows only.

    Raises:
        IngestionError: The patients are not usable, or a record is lost.
    """
    # Blank text counts as missing. Only the date as written is kept, so a
    # timezone never moves an event to another day.
    connection.execute(
        rf"""
        -- Remove a space, tab, line end or non-breaking space around the value.
        CREATE TEMP MACRO given(raw) AS nullif(
            trim(raw, ' ' || chr(9) || chr(10) || chr(13) || chr(160)), ''
        );
        CREATE TEMP MACRO written_date(raw) AS CASE
            WHEN regexp_full_match(raw, '{DATE_FORMAT}') AND left(raw, 4) <> '0000'
            THEN try_cast(left(raw, 10) AS DATE)
        END;
        CREATE TEMP MACRO has_offset(raw) AS
            regexp_matches(raw, '(Z|[+-]\d{{2}}:\d{{2}})$');
        CREATE TEMP MACRO full_timestamp(raw) AS CASE
            WHEN length(raw) > 10 AND written_date(raw) IS NOT NULL
            THEN try_cast(raw AS TIMESTAMPTZ)
        END;
        -- Whole years on the calendar. Someone born on 29 February is a year older on
        -- 1 March, if the year has no 29 February.
        CREATE TEMP MACRO age_on(born, event_date) AS
            year(event_date) - year(born) - CAST(
                month(event_date) * 100 + day(event_date)
                < month(born) * 100 + day(born) AS INTEGER
            );
        -- Do not let the clock setting of this computer change a comparison.
        SET TimeZone = 'UTC';
        """
    )
    connection.execute(
        "CREATE TEMP TABLE drug_names AS "
        "SELECT unnest(?) AS drug_code, unnest(?) AS code_name",
        [list(DRUG_NAMES), list(DRUG_NAMES.values())],
    )
    connection.execute(
        "CREATE TEMP TABLE drug_texts AS "
        "SELECT unnest(?) AS reviewed_text, unnest(?) AS text_name",
        [list(DRUG_TEXTS), list(DRUG_TEXTS.values())],
    )
    connection.execute(
        "CREATE TEMP TABLE lab_units AS "
        "SELECT unnest(?) AS lab_code, unnest(?) AS lab_unit",
        [list(LAB_UNITS), list(LAB_UNITS.values())],
    )
    categories = [(code, name) for code, names in CATEGORIES.items() for name in names]
    connection.execute(
        "CREATE TEMP TABLE categories AS "
        "SELECT unnest(?) AS category_code, unnest(?) AS category",
        [list(column) for column in zip(*categories, strict=True)],
    )
    outcomes = {}
    for table in NORMALIZED_VALUES:
        outcomes[table] = check_table(connection, table)
        if table == "patients":
            check_patient_ids(connection)
    return outcomes


def check_table(connection: duckdb.DuckDBPyConnection, table: str) -> Outcome:
    """Check the records of one table and count each row status."""
    # These are all columns of the source file, extra columns included.
    source_columns = ", ".join(connection.table(table).columns[1:])
    rejections, warnings = (
        ", ".join(
            f"CASE WHEN {condition} THEN '{code}' END"
            for code, condition in rules[table].items()
        )
        for rules in (REJECT_RULES, WARNING_RULES)
    )
    # A left join keeps a record without a valid patient, so we can report it.
    dated = """
        SELECT
            normalized.*,
            birth_date,
            death_date,
            written_date(start_text) AS start_date,
            written_date(stop_text) AS stop_date
        FROM normalized
        LEFT JOIN (
            SELECT patient_id, birth_date, death_date FROM valid_patients
        ) USING (patient_id)
    """
    if table == "patients":
        dated = "SELECT * FROM normalized"
    connection.execute(
        f"""
        CREATE TABLE {table}_checked AS
        WITH marked AS (
            SELECT
                *,
                row_number() OVER (
                    PARTITION BY {source_columns} ORDER BY record_number
                ) > 1 AS is_duplicate
            FROM {table}
        ),
        normalized AS ({NORMALIZED_VALUES[table]}),
        dated AS ({dated}),
        checked AS (
            SELECT
                *,
                CASE
                    WHEN is_duplicate THEN ['EXACT_DUPLICATE']
                    ELSE list_filter([{rejections}], lambda code: code IS NOT NULL)
                END AS reason_codes,
                list_filter(
                    [{warnings}]::VARCHAR[], lambda code: code IS NOT NULL
                ) AS warning_codes
            FROM dated
        )
        SELECT
            * EXCLUDE (is_duplicate),
            CASE
                WHEN is_duplicate THEN 'DUPLICATE'
                WHEN len(reason_codes) > 0 THEN 'REJECTED'
                ELSE 'ACCEPTED'
            END AS row_status
        FROM checked;
        CREATE VIEW valid_{table} AS
        SELECT * EXCLUDE (row_status, reason_codes, warning_codes)
        FROM {table}_checked
        WHERE row_status = 'ACCEPTED';
        """
    )
    counts = dict(
        connection.execute(
            f"SELECT row_status, count(*) FROM {table}_checked GROUP BY ALL"
        ).fetchall()
    )
    reasons, warned = (
        connection.execute(
            f"""
            SELECT code, count(*)
            FROM (SELECT unnest({codes}) AS code FROM {table}_checked {where_clause})
            GROUP BY code ORDER BY code
            """
        ).fetchall()
        for codes, where_clause in (
            ("reason_codes", ""),
            ("warning_codes", "WHERE row_status = 'ACCEPTED'"),
        )
    )
    # A join that repeats or drops a record changes one of the first three totals.
    [(staged, checked_rows, distinct, needs_review)] = connection.execute(
        f"""
        SELECT
            (SELECT count(*) FROM {table}),
            count(*),
            count(DISTINCT record_number),
            count(*) FILTER (could_affect_cohort AND row_status = 'REJECTED')
        FROM {table}_checked
        """
    ).fetchall()
    if not staged == checked_rows == distinct:
        raise IngestionError(
            "ROWS_NOT_CONSERVED", f"{table}.csv has rows that are not accounted for."
        )
    return Outcome(
        accepted=counts.get("ACCEPTED", 0),
        rejected=counts.get("REJECTED", 0),
        duplicates=counts.get("DUPLICATE", 0),
        reasons=dict(reasons),
        warnings=dict(warned),
        needs_review=needs_review,
    )


def check_patient_ids(connection: duckdb.DuckDBPyConnection) -> None:
    """Stop if two records claim one patient, or if no patient is valid."""
    [(records, patients, valid)] = connection.execute(
        """
        SELECT
            count(patient_id),
            count(DISTINCT patient_id),
            count(*) FILTER (row_status = 'ACCEPTED')
        FROM patients_checked
        WHERE row_status != 'DUPLICATE'
        """
    ).fetchall()
    if records != patients:
        raise IngestionError(
            "CONFLICTING_PATIENTS",
            "patients.csv has different records with the same patient ID.",
        )
    if valid == 0:
        raise IngestionError("NO_PATIENTS", "patients.csv has no usable row.")
