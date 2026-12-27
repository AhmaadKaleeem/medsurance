"""Replace each identity with a stable alias, a made-up ID.

An alias is an HMAC-SHA256 value. HMAC mixes a secret key into a one-way hash. The
same identity always gives the same alias. Without the key, nobody can guess an
identity and check it.
"""

import hmac
import json

import duckdb

from medsurance.ingestion.source import IngestionError

# A change to this name gives every patient a new alias.
NAMESPACE = "medsurance-1"

# The source columns behind each alias of a patient.
PATIENT_DETAILS = {
    "name": ("FIRST", "LAST"),
    "maiden": ("MAIDEN",),
    "address": ("ADDRESS",),
    "ssn": ("SSN",),
    "drivers": ("DRIVERS",),
    "passport": ("PASSPORT",),
}


def make_alias(key: bytes, namespace: str, domain: str, *values: str | None) -> str:
    """Return the alias of one identity in one domain, such as "patient"."""
    # A JSON list keeps the parts apart, so ("ab", "c") and ("a", "bc") differ.
    message = json.dumps([namespace, domain, *values])
    return hmac.digest(key, message.encode(), "sha256").hex()


def date_offset(key: bytes, patient_id: str) -> int:
    """Return the secret number of days for one patient, -180 to 180 but never 0."""
    number = int(make_alias(key, NAMESPACE, "date-shift", patient_id), 16) % 360
    return number - 180 if number < 180 else number - 179


def create_alias_tables(
    connection: duckdb.DuckDBPyConnection, key: bytes, *, shift_dates: bool
) -> None:
    """Create the private tables that link each raw identity to its alias.

    Python makes one alias for each different identity. SQL joins then replace the
    identities in all rows. These tables stay in staging and are deleted with it.

    Raises:
        IngestionError: Two identities have the same alias.
    """
    details = ", ".join(
        f"[{', '.join(f'given({column})' for column in columns)}]"
        for columns in PATIENT_DETAILS.values()
    )
    rows = connection.execute(
        f"""
        SELECT patient_id, {details}
        FROM valid_patients JOIN patients USING (record_number)
        """
    ).fetchall()
    patients = [
        (
            patient_id,
            make_alias(key, NAMESPACE, "patient", patient_id),
            # The patient ID is part of the value. Two people at one address then get
            # two aliases, so an alias does not show who lives together.
            *(
                make_alias(key, NAMESPACE, domain, patient_id, *values)
                if any(values)
                else None
                for domain, values in zip(PATIENT_DETAILS, raw_details, strict=True)
            ),
        )
        for patient_id, *raw_details in rows
    ]
    offsets = [
        date_offset(key, patient_id) if shift_dates else 0 for patient_id, *_ in rows
    ]
    names = ["raw_id", "alias", *(f"{domain}_alias" for domain in PATIENT_DETAILS)]
    connection.execute(
        f"""
        CREATE TABLE patient_aliases AS
        SELECT
            {", ".join(f"unnest(?::VARCHAR[]) AS {name}" for name in names)},
            unnest(?::INTEGER[]) AS offset_days
        """,
        [*(list(column) for column in zip(*patients, strict=True)), offsets],
    )

    raw_ids = {
        "encounter": """
            SELECT encounter_id FROM valid_conditions
            UNION SELECT encounter_id FROM valid_medications
            UNION SELECT encounter_id FROM valid_observations
        """,
        "payer": "SELECT DISTINCT payer_id FROM valid_medications",
    }
    for domain, query in raw_ids.items():
        values = [value for (value,) in connection.execute(query).fetchall() if value]
        connection.execute(
            f"""
            CREATE TABLE {domain}_aliases AS
            SELECT unnest(?::VARCHAR[]) AS raw_id, unnest(?::VARCHAR[]) AS alias
            """,
            [values, [make_alias(key, NAMESPACE, domain, value) for value in values]],
        )

    for domain in ("patient", *raw_ids):
        [(identities, different_aliases)] = connection.execute(
            f"""
            SELECT count(DISTINCT raw_id), count(DISTINCT alias) FROM {domain}_aliases
            """
        ).fetchall()
        if identities != different_aliases:
            raise IngestionError(
                "ALIAS_COLLISION", "Two different identities got the same alias."
            )
