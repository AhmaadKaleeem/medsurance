"""Build a cohort certificate from the published dataset and its audit."""

import json
import re
from pathlib import Path

from pydantic import ValidationError

from medsurance.ingestion.source import SOURCE_COLUMNS, IngestionError
from medsurance.queries.models import OFFICIAL_QUERY, CohortQuery
from medsurance.queries.service import count_cohort, read_status
from medsurance.verification.compare import Verification


def certificate_json(workspace: Path, query: CohortQuery) -> str:
    """Bind the public count and independent evidence to one snapshot."""
    result = count_cohort(workspace, query)
    dataset = read_status(workspace)
    if result.snapshot_id != dataset.snapshot_id:
        raise IngestionError("CHANGED_DURING_QUERY", "The dataset changed. Run again.")

    certificate = result.model_dump(mode="json", exclude_none=True)
    certificate.update(
        query=query.model_dump(mode="json", exclude_none=True),
        rule_version=dataset.rule_version,
        verification_status="UNVERIFIED",
    )
    audit = workspace / "audits" / dataset.snapshot_id
    try:
        source = json.loads((audit / "source.json").read_text("utf-8"))
    except (FileNotFoundError, ValueError):
        source = None
    if (
        isinstance(source, dict)
        and source.keys() == SOURCE_COLUMNS.keys()
        and all(
            isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)
            for value in source.values()
        )
    ):
        certificate["source_sha256"] = source

    if query != OFFICIAL_QUERY:
        return json.dumps(certificate)

    try:
        evidence = Verification.model_validate_json(
            (audit / "verification.json").read_bytes()
        )
    except FileNotFoundError:
        return json.dumps(certificate)
    except ValidationError:
        certificate["verification_status"] = "STALE"
        return json.dumps(certificate)

    if (
        evidence.snapshot_id != dataset.snapshot_id
        or evidence.query != query
        or evidence.rule_version != dataset.rule_version
        or evidence.dates_shifted != dataset.dates_shifted
        or evidence.source_sha256 != certificate.get("source_sha256")
    ):
        certificate["verification_status"] = "STALE"
    elif evidence.status == "PASS" and (
        evidence.membership != "MATCH" or dataset.data_quality == "REVIEW_REQUIRED"
    ):
        certificate["verification_status"] = "FAIL"
    else:
        certificate["verification_status"] = evidence.status
        if evidence.status == "PASS":
            certificate["membership"] = "MATCH"
            if evidence.dates_shifted:
                certificate["date_shift_membership"] = "MATCH"
    return json.dumps(certificate)
