# Medsurance architecture

## In plain words

Medsurance builds a checked dataset from four synthetic files. Analysts see aggregate answers through a command or a local web service. A separate check replays the official question and saves evidence for the certificate.

## System boundary

The operator supplies the data and controls the private workspace. The workspace holds the key, staging files, snapshots, and audits. The local REST API exposes aggregate answers and safe dataset metadata. [System overview](../README.md#how-it-works)

## Ingestion and validation

```mermaid
flowchart LR
    accTitle: Ingestion and validation
    csv["Four source CSVs"] --> scan["Check files, headers, and records"]
    scan --> stage["Load temporary DuckDB tables as text"]
    scan --> audit["Audit parse failures"]
    stage --> rules["Validate, normalize, deduplicate"]
    catalog["Reviewed drug and lab catalogs"] --> rules
    rules --> audit2["Audit rejects, duplicates, and warnings"]
    rules --> accepted["Accepted patients and linked events"]
```

`ingestion/source.py` and `ingestion/staging.py` check CSVs and reconcile source records. The validator checks blanks, dates, patient links, drug mappings, and lab units. It keeps the first occurrence of an exact duplicate and records every removal. Unsupported units are rejected. Medication mapping uses reviewed codes and descriptions under the documented conflict rules.

## Privacy and publication

```mermaid
flowchart LR
    accTitle: Privacy transformation and publication
    accepted["Accepted rows"] --> transform["Stable aliases and optional patient date shift"]
    key["Private workspace key"] --> transform
    transform --> candidate["Candidate DuckDB, approved columns"]
    candidate --> gate["Check schema, row totals, and patient links"]
    gate --> clean["Close and remove raw staging"]
    clean --> audits["Write local audit and source fingerprints"]
    audits --> publish["Publish lock and atomic active pointer"]
    publish --> snapshot["Active snapshot"]
```

`privacy/aliases.py` derives stable aliases with a workspace key. With date shifting enabled, it applies the same offset across a patient’s dates and preserves age at medication start. `storage/candidate.py` checks the candidate in a transaction. `storage/workspace.py` coordinates publication and readers. A failed load leaves the previous active snapshot available.

## Queries and result release

```mermaid
flowchart LR
    accTitle: Cohort query and count suppression
    cli["CLI preset or filters"] --> typed["Typed cohort query"]
    http["Local REST preset or JSON"] --> typed
    typed --> sql["Compile parameterized DuckDB query"]
    snapshot["Active snapshot opened read-only"] --> count["Count distinct patients"]
    sql --> count
    count --> policy{"At least 10?"}
    policy -->|Yes| release["Release count"]
    policy -->|No| hide["Return suppressed result"]
```

`queries/service.py` finds the first metformin start before applying the age rule. The value, unit, and timing checks apply to the same lab row. `privacy/release.py` applies one threshold to all counts. Comparing released counts can still disclose a small difference. [Differencing and possible controls](technical-design.md#how-two-counts-can-show-one-patient)

## Independent verification

```mermaid
flowchart LR
    accTitle: Independent cohort comparison
    csv["Original source CSVs"] --> reference["Python reference evaluator"]
    fingerprint["Saved source fingerprints"] --> check["Confirm source before and after scan"]
    csv --> check
    reference --> aliases["Convert reference membership in memory"]
    key["Private key"] --> aliases
    snapshot["Snapshot membership and released result"] --> compare["Compare sets and release outcome"]
    aliases --> compare
    check --> compare
    compare --> evidence["Local verification record"]
```

The verifier uses a separate CSV and date evaluator and shares reviewed catalog facts with ingestion. It keeps membership sets in memory and records status, scope, and program provenance locally. `FAIL` indicates a difference in membership or the released result. If the source or the active snapshot changes during a check, the check stops and saves no result. A new snapshot does not inherit the earlier evidence.

## Certificate assembly

```mermaid
flowchart LR
    accTitle: Certificate scope and release checks
    query["Canonical query and released or suppressed answer"] --> scope{"Official query and matching audit scope?"}
    meta["Snapshot ID, rule version, quality, shift, and source hashes"] --> scope
    evidence["Saved local verification record"] --> scope
    scope -->|Evidence matches| status["Saved outcome and applicable PASS fields"]
    scope -->|Missing, different, or stale| unverified["UNVERIFIED or STALE"]
    status --> json["CLI JSON with suppression preserved"]
    unverified --> json
```

The certificate compares snapshot identity, canonical query, rule version, shift setting, and source fingerprints. It reads quality from the active snapshot. It does not rerun verification or authenticate the running executable. Its JSON may contain source file fingerprints. The API serves neither the audit nor the certificate. Shifted `MATCH` means that the verified shifted snapshot agreed with the source cohort.

## Verification limits

The archived Stage 5 mutation run identified these three changes that both selected test groups missed.

| Surviving mutation | Behavior affected |
|---|---|
| Empty ID conflict guard removed | Conflicting blank patient IDs would enter duplicate-ID conflict handling |
| Non-strict CSV parser | The reference reader may accept malformed quoting that strict mode rejects |
| Substring metformin check | A drug description may match the letters in “metformin” inside another word |

These are test coverage gaps. No wrong `PASS` was observed for them in the archived run. Unlisted combinations with metformin and dotted capital I in drug text are separate known discrepancies. Do not edit the source during a check. A change that is undone between the two fingerprint checks is not seen.

[Detailed rules and decisions](technical-design.md) · [Release benchmarks](benchmarks.md)
