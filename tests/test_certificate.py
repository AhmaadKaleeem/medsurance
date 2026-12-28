"""Check certificate output through the query command."""

import json
from pathlib import Path

import duckdb
import pytest
from sources import write_cohort

from medsurance.cli import main
from medsurance.ingestion.source import IngestionError
from medsurance.ingestion.staging import ingest
from medsurance.queries.models import OFFICIAL_QUERY, CohortQuery
from medsurance.queries.service import count_cohort
from medsurance.verification import certificate
from medsurance.verification.compare import verify


def test_certificate_preserves_suppression(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Independently verified membership still has a suppressed count."""
    source = write_cohort(tmp_path / "source", 1)
    workspace = tmp_path / "workspace"
    ingest(source, workspace)
    verify(source, workspace)
    assert (
        main(
            [
                "query",
                "--workspace",
                str(workspace),
                "--preset",
                "metformin-hba1c",
                "--certificate",
            ]
        )
        == 0
    )
    shown = json.loads(capsys.readouterr().out)
    assert shown["verification_status"] == "PASS"
    assert shown["membership"] == "MATCH"
    assert shown["status"] == "suppressed"
    assert "count" not in shown


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("snapshot_id", "STALE"),
        ("rule_version", "STALE"),
        ("source_sha256", "STALE"),
        ("query", "STALE"),
        ("dates_shifted", "STALE"),
        ("malformed", "STALE"),
        ("failed", "FAIL"),
        ("new_snapshot", "UNVERIFIED"),
        ("other_query", "UNVERIFIED"),
        ("shifted", "PASS"),
        ("other_patients", "FAIL"),
        ("review_flag", "FAIL"),
    ],
)
def test_certificate_evidence_scope(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], case: str, expected: str
) -> None:
    """Only evidence for this exact snapshot and question can certify the result."""
    source = write_cohort(tmp_path / "source", 10)
    workspace = tmp_path / "workspace"
    ingest(source, workspace, shift_dates=case == "shifted")
    verification = verify(source, workspace)
    audit = workspace / "audits" / verification.snapshot_id / "verification.json"
    filters = ["--preset", "metformin-hba1c"]
    if case == "new_snapshot":
        ingest(source, workspace)
    elif case == "other_query":
        filters = ["--diagnosis", "44054006"]
    elif case == "malformed":
        audit.write_text("{", encoding="utf-8")
    elif case != "shifted":
        evidence = verification.model_dump(mode="json")
        changes = {
            "snapshot_id": "old",
            "rule_version": "old",
            "source_sha256": {},
            "query": {"diagnosis_code": "44054006"},
            "dates_shifted": True,
        }
        # A PASS that contradicts itself or the dataset must not certify anything.
        if case == "review_flag":
            [snapshot] = (workspace / "snapshots").iterdir()
            with duckdb.connect(snapshot) as connection:
                connection.execute(
                    "UPDATE dataset_meta SET data_quality = 'REVIEW_REQUIRED'"
                )
        elif case == "other_patients":
            evidence["membership"] = "MISMATCH"
        elif case == "failed":
            evidence.update(status="FAIL", membership="MISMATCH")
        else:
            evidence[case] = changes[case]
        audit.write_text(json.dumps(evidence), encoding="utf-8")

    assert (
        main(["query", "--workspace", str(workspace), "--certificate", *filters]) == 0
    )
    shown = json.loads(capsys.readouterr().out)
    assert shown["verification_status"] == expected
    assert shown["count"] == 10
    if case == "shifted":
        assert shown["membership"] == "MATCH"
        assert shown["date_shift_membership"] == "MATCH"
        assert shown["rule_version"] == verification.rule_version
        assert shown["source_sha256"] == verification.source_sha256
        assert shown["snapshot_id"] == verification.snapshot_id
        assert shown["data_quality"] == "NO_REVIEW_FLAGS"
    else:
        assert "membership" not in shown
        assert "date_shift_membership" not in shown


def test_certificate_never_mixes_two_datasets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The count and its evidence must belong to one dataset."""
    source = write_cohort(tmp_path / "source", 10)
    workspace = tmp_path / "workspace"
    ingest(source, workspace)

    def count_then_publish(folder: Path, query: CohortQuery) -> object:
        result = count_cohort(folder, query)
        ingest(source, folder)
        return result

    monkeypatch.setattr(certificate, "count_cohort", count_then_publish)
    with pytest.raises(IngestionError) as error:
        certificate.certificate_json(workspace, OFFICIAL_QUERY)
    assert error.value.code == "CHANGED_DURING_QUERY"


def test_certificate_leaves_out_a_damaged_source_record(tmp_path: Path) -> None:
    """A private file must not put free text into the certificate."""
    source = write_cohort(tmp_path / "source", 10)
    workspace = tmp_path / "workspace"
    ingest(source, workspace)
    [record] = workspace.glob("audits/*/source.json")
    damaged = dict.fromkeys(json.loads(record.read_text("utf-8")), "private text")
    record.write_text(json.dumps(damaged), encoding="utf-8")
    shown = certificate.certificate_json(workspace, OFFICIAL_QUERY)
    assert "private text" not in shown
    assert json.loads(shown)["verification_status"] == "UNVERIFIED"
