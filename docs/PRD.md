# Medsurance Product Requirements Document

## In plain words

Medsurance helps a researcher count the patients who match a study question. It takes four messy data files, cleans them, and returns only a count. It hides the count when fewer than 10 patients match.

This page lists what we must build, what is optional, and how we decide that each part is finished. Nothing on this page is a claim that the code exists. The [README](../README.md) says what works.

## Document status

**Version.** 1.0, frozen core scope | **Owner.** Ahmad Kaleem Bhatti | **Status.** Approved plan, built. The README gives the current state

## 1. Product
Medsurance is a local-first clinical cohort research engine. A data operator imports four messy synthetic clinical CSVs; a researcher submits controlled eligibility filters and receives a distinct patient count only if disclosure policy permits it. The hard part is to prove that a cohort was calculated correctly without disclosing identities or silently losing clinical evidence.

**Vertical.** Retrospective clinical research infrastructure, demonstrated with type 2 diabetes, metformin and HbA1c. **Primary user.** A research data analyst; **secondary user.** A data operator who imports and troubleshoots clinical datasets. These are design personas, not validated customer interviews.

## 2. Official constraints
Dumroo Hackathon 2026 Problem 3, Mini Clinical Data Platform. Deadline 28 December 2026, 7 PM IST, which is 18.30 PKT. Use only the organizer's synthetic dataset and test data derived from it. No data, patient records, secret keys or credentials in the submission. Submit working code, setup instructions, one-command reusable folder ingestion, short demo of the question and bad inputs, one page covering design/limits/deferred work/actual AI log. Finalists explain code, answer a new query and make a small change in 15 minutes. The score is correctness 25, privacy/safety 25, code 20, originality 15, demo/explanation 15. Date shifting and original feature are optional tie-breakers, not automatic extra points.

## 3. Required research question (authoritative)
Count distinct patients aged at least 18 at their earliest metformin start, with SNOMED 44054006 (diagnosis on any date), and at least one LOINC 4548-4 HbA1c strictly greater than 5.7% on a later calendar day than first metformin start. Use the calendar date as written, without converting timezones. Find earliest medication before applying age or lab filters. Do not infer diabetes from drug or text. Compare actual patient membership independently; no hardcoded result.

## 4. Dataset evidence and uncertainties
**Earlier exploration.** Patients 3,539, conditions 35,874, medications 371,210, observations 1,480,409; total 1,891,032. 1,249 exact observation duplicates; 22,007 condition STOP blanks, 11,819 medication STOP blanks, 83,270 blank medication reason codes, 69,531 blank observation encounters, 51,831 blank observation units; 108,308 text observations. Five observation codes have multiple nonblank units; exact pairs need fresh inspection. 161 medication codes; metformin code 860975 matched 28,065 medication rows, 215 patients. 382 diabetes patients; 31,234 HbA1c rows with % units. No exploratory cohort count is an acceptance constant. Archive currently absent from this working session; profile locally before locking mapping dictionaries. Do not invent mappings or claim measured performance.

## 5. Functional requirements, priorities, acceptance
| ID | Requirement | Gate |
|---|---|---|
| FR-01 | CLI accepts folder containing four named CSVs, same layout different patients | One command loads fresh derived fixture and actual source; no embedded patient IDs or counts |
| FR-02 | All four tables in one private DuckDB store | Schema checks, no orphan retained clinical rows, immutable source folder |
| FR-03 | Deterministic validation and row status | Each recoverable input record accounted for; safe reason/locator per rejected/removed row; fatal ambiguity aborts |
| FR-04 | Date, medication and observation unit normalization | Real source mappings reviewed; no unsupported conversions assumed; date and repeated-event boundary tests pass |
| FR-05 | Stable aliases for retained names, addresses and ID numbers; no identifying outputs | Consistent patient cross-table joins, key outside repo, direct identifier and text leakage tests pass |
| FR-06 | Controlled aggregate API | Diagnosis-only, drug-only, lab-only and combined official question work; typed request and bound SQL; same service for CLI |
| FR-07 | Suppression | Every count 0 to 9 suppressed, ≥10 released, no hidden count/membership via logs/errors/certificates |
| FR-08 | Official query correct | Independent raw reference and production membership agree on eligible validated inputs; discrepancies resolved/explained, no forced result |
| FR-09 | Atomic publication | Failed candidate never active; previous snapshot remains available; source untouched; recovery tested |
| FR-10 | Bad inputs | At least three demonstrated; planned incorrect unit, impossible date, orphan, isolating query, malicious API input |
| FR-11 | Documentation and submission | Fresh install/run verified, design/limits/AI log and demo ready, no data or credentials committed |
| B-01 | Correctness certificate | Reports actually executed checks, safe dataset/rule/query versions and release decision; no count on suppression |
| B-02 | Per-patient deterministic date shift | Exactly one nonzero offset per patient across all retained dates, age and membership unchanged |
| B-03 | Safe ZIP convenience | Same result as folder, reject archive hazards; only after FRs |
| B-04 | Lightweight browser interface | Optional after submission-ready core, use existing API; no privacy decisions in UI |

FRs are mandatory in MVP (FR-09 is our engineering reliability commitment). B items are contingent; cut UI and ZIP first, then defer bonus functionality if deadline at risk. React, Parquet, external databases, Redis, Elasticsearch, distributed workers, full clinical terminology engines, real-world compliance, authentication/multi-tenancy, arbitrary SQL, patient exports, differential privacy and LLM-to-SQL are out of scope.

## 6. User journey
Operator runs ingest on extracted folder → safe structural checks and normalization → sees counts/reasons, no raw identifiers → candidate passes gates and publishes → researcher runs official preset or typed filters → permitted count or generic suppressed response → operator runs verification and bad-input tests → evidence and submission docs.

**Failure.** Bad archive/schema/identity conflict/ambiguous parser boundaries → abort candidate, safe message, previous active dataset unaffected. Row-level recoverable mistakes → audit and retain remaining valid evidence, including explicit unsupported-code/unit limitations. If a query-critical input was rejected, flag uncertainty and investigate; do not describe normalized result as recovery of unknowable source truth.

## 7. Quality & success measures
**Correctness.** Zero unexplained record loss, no orphan rows, independently matching membership for supported official source, no hardcoded answer. **Privacy.** Aggregate only, all suppression boundaries tested, no identifying output, no raw staged data in published DB. **Performance proposal.** Mean HTTP query <300 ms, p95 <1s, record actual cold/warm query and ingestion metrics on Lenovo X1 Carbon 16 GB; these are goals not promises. Benchmark, then optimize only if needed. Local single-worker API (trusted OS user); neither real PHI nor regulatory compliance certification.

## 8. Release gates
G0 source access and mapping review; G1 ingestion conservation and validation; G2 privacy, snapshot and cleanup; G3 query + independent verification + HTTP; G4 attack and rollback tests; G5 fresh setup and submission artifact review. Bonuses only after core passes; date shifting must be disabled if membership invariance fails. Record evidence, measured values, limitations and unresolved failures honestly. No claim that code has yet been built or tests passed.
