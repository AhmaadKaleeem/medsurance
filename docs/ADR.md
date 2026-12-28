# Medsurance Architecture Decision Log

## In plain words

This page records the main design choices and the reason for each one. "ADR" means architecture decision record.

1. **One program.** One program is easier to build, test and explain in the time we have.
2. **A database in one local file.** DuckDB handles large tables without a separate server.
3. **Safe updates.** New data goes live only after it passes every check. The last good version stays until then.
4. **Fixed rules for bad data.** The same input always gives the same decision, and each removed row has a reason.
5. **Hidden identities.** Made-up IDs replace real ones. Groups under 10 stay hidden.
6. **A fixed set of questions.** Users choose filters. They cannot send their own database commands.
7. **Two ways to check the answer.** A second program works out the main answer on its own.

These choices are approved. This summary explains them and does not change them.

## Document status

**Owner.** Ahmad Kaleem Bhatti  
**Project.** Dumroo Hackathon 2026, Problem 3, Mini Clinical Data Platform  
**Status.** Core architecture frozen and approved (ADR-01 through ADR-07); implementation and measurements pending.  
**Last updated.** 27 December 2026 (PKT)

## Problem and scope

Build a local-first clinical research cohort engine for the four organizer-provided synthetic CSVs. Preserve research correctness while preventing identifying information from being exposed. The 24-hour MVP is CLI-first; a web interface is optional only after the core works. Do not commit or upload the supplied dataset, generated patient records, or credentials. The official brief is the authority for acceptance criteria.

## ADR-01, Modular monolith and delivery (approved)

One Python codebase with ingestion, validation, privacy, cohort query, release guardrails, and audit/certificate modules. One-command ingestion accepts the extracted folder; ZIP support is a convenience with archive safety checks. Provide a query API and CLI; optional web UI after core acceptance. No microservices, queues, or separate frontend dependency for the critical path.

**Why.** Fits the 24-hour deadline, is easy to test and defend, and separates domain logic from infrastructure. A modular boundary permits later extension without premature distributed architecture.

## ADR-02, DuckDB storage and computation (approved)

Use DuckDB as the embedded analytical store and SQL execution engine. Keep Parquet as future storage/interchange scope rather than adding a second persistence layer to the MVP. Python orchestrates file handling, transactions, privacy mapping over unique identities, and evaluation; DuckDB performs bulk joins, validation, deduplication, normalization and aggregation. Use parameterized SQL and explicit schema/type rules; avoid Python loops over nearly 1.9 million raw rows.

**Why.** Analytical scans and joins across four CSVs without deploying a database server. The tradeoff is a local single-writer architecture; a future concurrent multi-user deployment requires additional design. No patient-level CSV exports.

## ADR-03, Atomic publication and retention (approved)

Stage in a private per-run workspace. Never modify or delete the user's source files. Build a separate candidate DuckDB database in a transaction; run validation and internal correctness gates, commit the candidate, close/checkpoint it, then publish an active snapshot reference atomically under a local lock. Coordinate open handles on Windows; keep the previous snapshot usable until publication succeeds. A failed candidate is never queryable. Rollback covers database state, not external filesystem effects; clean temporary files separately.

Delete transient raw staging/candidate artifacts immediately when finished or failed, with startup/run cleanup for stale workspaces and an intended 24-hour TTL. A strict deletion deadline while the app is stopped requires a scheduled OS task; ordinary deletion is not forensic secure erasure. Any raw staging, parser rejects or spill files must remain in the private workspace. Do not delete the user's originals.

## ADR-04, Hybrid deterministic validation (approved, including owner audit)

Reject scientifically invalid critical fields; preserve legitimate optional missing values; normalize only with verified deterministic rules. Conflicting patient identities or unrecoverable schema/parse errors abort the candidate. Recoverable row failures are logged and excluded. Exact raw duplicates are removed before date truncation; separate real events remain distinct. Maintain a mutually exclusive row status (`row_status`) for every recoverable source record.
Input = Accepted + Rejected + ExactDuplicates + ParseFailures.
Deduplicate parser errors by recoverable logical record/location; count reasons separately. If malformed quoting makes boundaries ambiguous, fail the file/run rather than fabricate a conservation total.

Implementation refinements from owner review.
- Push bulk rules into DuckDB SQL. Specify expected headers and read raw fields as strings with controlled CSV options; do not trust type guessing.
- DuckDB parser reject tables may contain original lines and error values. Use only transient private tables and project sanitized source locator + reason codes.
- Classify once per source row with stable provenance; avoid SQL EXCEPT as the primary audit mechanism because set semantics can lose duplicates, and nullable inverse predicates can omit rows.
- Validate complete raw date/timestamp syntax, then parse the literal YYYY-MM-DD prefix; no timezone conversion. Date ordering and age use calendar dates.
- Map known medication ingredients and retain clinical codes. Limit unit conversions to verified observed code/unit pairs; five mixed-unit codes were found previously, exact pairs still need retrieval/verification. Unknown unit combinations quarantine; never guess.
- Log each rejected/removed record without raw patient values. Report impacted counts (not individual identifying detail). Distinguish optional metadata warnings from invalid rows.

### ADR-04 refinement, check time order before dates are shortened (27 December 2026)

This refinement replaces "Date ordering ... use calendar dates" above for start and stop times only. Age and the research question still use the calendar date as written.

**Order of work.** Raw staging, exact duplicate removal, full timestamp check, time order check, calendar dates, privacy, candidate database.

| Case | Action |
|---|---|
| Stop is before start, on the same day or another day | Reject with `NEGATIVE_DURATION` |
| Stop equals start | Accept |
| Stop is blank | Accept |
| Start is blank | Reject |
| A timestamp is not valid | Reject |
| An event is before the patient's birth date | Reject |
| An observation is after the patient's death date | Keep and flag |

- Compare full timestamps, with their timezone offsets. If either value has no time, compare calendar dates.
- Also reject the row if its written calendar dates run backwards, even when the offsets put the times in order.
- Never swap, repair or invent a date.
- An audit entry holds only the run ID, source file, record number, row status (`row_status`), reason code and rule version. It holds no patient ID, date or source value.
- Rejected raw rows exist only in private temporary staging. There is no dead letter queue and no permanent store of raw rejects.
- There is no percentage limit for rejected rows. One rejected row can change the answer.
- If a rejected row could affect the research question, such as a metformin row, the run reports it and verification cannot pass until it is reviewed.

**Profile of the supplied files, before any cleaning.** 70 of 371,210 medication rows stop before they start. All 70 are on different days, and none are metformin. Another 42,422 rows stop exactly when they start, and 11,819 have no stop. These numbers must not appear in code or tests.

**Dataset previously profiled.** 3,539 patients; 35,874 conditions; 371,210 medications; 1,480,409 observations; 1,249 exact observation duplicates. These are reference observations only, not finished product measurements, and must never be hardcoded.

### ADR-04 refinement, record check and row conservation (28 December 2026)

A review found five loading errors. With DuckDB 2.0.1, a large file could lose rows or gain false rows, and the run still reported success. DuckDB is no longer the only reader that decides where a record ends.

**Order of work.** A strict streaming check, the DuckDB load, then the conservation gate.

- **Supported CSV form.** UTF-8 and comma separators. Each file uses LF or CRLF line ends, not both. A column name has no line break. A quoted value starts and ends next to its separator. Two quotes inside it mean one quote. A quote inside a plain value is text.
- **Record check.** Python's strict `csv` reader finds each record, its byte range and its field count. It does not count quote characters.
- **Failed record.** A record with too few fields, too many fields or bad UTF-8 is a parse failure. This includes a surplus empty field. No value moves, and no value is cut.
- **Stop.** The run stops when a record end is not certain. Examples are an open quote, text after a closing quote, and a space before an opening quote in a record. Mixed line ends and a value over 2,000,000 characters also stop the run. DuckDB can also stop at a line of about that size.
- **Known limit.** Two stray quotes can form one valid quoted value that holds several lines. The CSV form cannot show that this is an error, and both readers agree. The rows inside that value do not load as records. Stage 2 validation can reject such a value only if it breaks a rule.
- **Load.** DuckDB reads only records that passed. If a file has failed records, DuckDB reads a private temporary copy without them. The source file does not change.
- **Settings.** `parallel = false` and `hive_partitioning = false`, on the pinned version `2.0.1`. Check the loader again before a version change.
- **Gate.** `Logical input records = Loaded records + Parse failures`, for each file. If the totals differ, the run stops with `ROWS_NOT_CONSERVED`.
- **Blank line.** A blank line outside quotes is not a record. The run counts it separately. A line of commas only is a record.
- **Record number.** The position of a record among all records in its file, from 1. Failed records also use a number. The header and blank lines do not. A parse failure is located by its byte offset.
- **Extra columns.** Private staging keeps them as `extra_<position>`, so Stage 2 can find exact duplicates on all source columns. The published store never holds them.
- **Folders.** The source and the workspace must not contain each other. The run checks all four fingerprints again at the end.

**Cost.** One more pass over each file, and more memory because DuckDB reads without parallel work. See [benchmarks](benchmarks.md).

## Original feature, Cohort Correctness Certificate (selected scope)

**Machine-readable evidence.** Dataset fingerprint (internal/public only if appropriate), schema and rule/query versions, conservation, integrity checks, independent reference membership comparison and privacy decision. Report verification only if it actually ran and passed. A suppressed result must never leak via certificate, logs, hashes of memberships, diagnostics or exports. Date shifting is an official optional bonus, subject to time and invariance tests.

### ADR-04 refinement, drugs, units and death dates (28 December 2026)

Ahmad approved these rules after a review of the first version. The tables and counts are in `docs/technical-design.md`, section 5.

- **Drug name.** A reviewed RxNorm code gives the generic name. An unlisted code needs a text that matches a reviewed text in full. A word inside a text never gives a drug name.
- **Conflict.** If the code and the text name different drugs, reject the row with `DRUG_CONFLICT`.
- **No name.** If a drug has no reviewed name, reject the row with `UNMAPPED_DRUG`. Every accepted medication has a generic name.
- **Unit.** Each test has one reviewed unit. A row in another unit is rejected until a verified conversion exists. `[iU]/L` is not equal to `U/L`.
- **Death date.** It is optional. If it is not readable, keep the patient, set the date to unknown and warn with `INVALID_DEATH_DATE`. Never treat that patient as alive. Reject a death before birth.
- **Number.** Keep every digit, up to 20 decimal places. Reject a longer number. Never round.
- **Suspected label.** Reject globulin (`10834-0`) in `g/L` with `SUSPECTED_UNIT_MISMATCH`. The two units convert, but the source label cannot be verified.
- **Impossible value.** Reject HbA1c (`4548-4`) at or below 0 or above 100 with `IMPLAUSIBLE_VALUE`. Reject total protein (`2885-2`) above 20 g/dL with the same reason. The 20 is a quality limit for this dataset, not a medical limit. Never divide such a value by ten.
- **Review.** The run counts each rejected row that could change the cohort. A rejected drug without a sure name counts, because it could be metformin. It does not count if its whole text is reviewed as another drug.
- **Uncertain codes (rule version 3.1).** Unknown must not look clean. A rejected diagnosis counts if its code is the diabetes code, is missing, or is not 1 to 18 digits. A rejected lab record counts if its code is HbA1c, is missing, or is in no reviewed list. A damaged code is never corrected.
- **Known unrelated records do not count.** A whole code of another disease, another reviewed lab test, or an electrocardiogram report (`29303009`). A diagnosis is never rejected only because no list has its code.
- **Years.** There is no earliest birth year and no limit at today's date. Both need a reason and Ahmad's approval first.

## ADR-05, Privacy architecture (approved, Option B, balanced privacy)

Use secret-key HMAC-SHA256, stable within a defined local dataset namespace, with separate identifier domains (patient, encounter, payer, name/address/ID aliases as applicable). Generate local random key on first run, store separately under restricted OS permissions, never in repo or output. Compute mapping on distinct identifiers then SQL join, not Python per raw row. Use full digest or verified collision-free 128-bit truncated output, no raw mapping in published store. The allowlist is explicit. Replace retained direct identifiers with stable opaque aliases, drop unnecessary attributes, no original names, addresses, identifying number, geography or unreviewed free text. Preserve clinical taxonomy codes because they are not person identifiers. Keep only pseudonymized clinical data in the private query store; output aggregates only.

Selected official bonus, gated on completing mandatory requirements. Use the same secret-derived nonzero offset between -180 and +180 days for every date of a patient across all four tables; stable across reruns with same key and namespace. Derive age at each medication start before shifting; for the required question select earliest metformin event and use its original-calendar eligibility, not age recomputed from shifted birthdays. Keep shifted internal dates if bonus implemented; never expose exact patient dates. Verify unshifted vs shifted cohort membership internally with no patient-level export. If date shifting is skipped, restrict original dates to the private store; no raw dates in output.

**Mandatory release policy.** Typed allowlisted diagnosis/drug/lab filters; parameterized SQL; count distinct pseudonyms; return generic SUPPRESSED for every count 0 to 9, including certificates and errors. No public arbitrary SQL, patient lookup, raw database downloading or individual export. Document differencing/repeated-query risk; future authenticated query history, overlap controls, budgets and formally evaluated privacy protections. Pseudonymization, shifting and suppression do not establish HIPAA/GDPR compliance or anonymity. Scope is synthetic-data demonstration only.

## ADR-06, Query engine and API (approved, controlled query engine + FastAPI)

Use hybrid controlled cohort query specification. It has one typed filter contract with optional diagnosis code, medication ingredient, lab code/comparison/value/unit, optional minimum age at first selected medication, and an explicit lab-after-first-medication relation. Require at least one clinical criterion; reject invalid combinations such as age-at-start with no medication. AND across criteria; each lab predicate must match the same observation. Provide a named preset for the official question through the same engine, not a hardcoded answer. Use calendar-day order, any diagnosis date, earliest selected medication across all qualifying events before applying age/lab criteria, and distinct patient membership. Do not use shifted calendar dates for cross-patient absolute-date filtering; future support requires explicit date semantics.

Use small reviewed parameterized DuckDB SQL templates/CTEs with EXISTS or distinct patient sets, no arbitrary raw SQL, no LLM-to-SQL, no unbounded nested DSL, no exposed patient membership. Query core returns internal count; one shared release policy gates all CLI/API/result/certificate outputs, with generic suppression for 0 to 9 and no patient-level output. Independent reference membership comparison for official preset in private validation only; dynamic queries are not automatically independently verified. FastAPI + Pydantic + Uvicorn, synchronous local read-only snapshot access, loopback binding, strict request models; CLI uses the same application service. Validate input domain and sanitize errors without echoing values, no direct query table access or raw SQL errors. Preserve one active snapshot per request. No arbitrary SQL interface, patient exports, public deployment, unrestricted query combinations, or LLM dependency. Document residual repeated-query disclosure risks.

**Owner-approved performance principle.** Build and measure first. Benchmark end-to-end HTTP latency (mean, median, p95, cold/warm runs) and SQL execution separately on representative cohorts; record ingestion time and database size. Use EXPLAIN ANALYZE to identify the actual bottleneck. DuckDB has automatic zonemaps; add discretionary ART indexes only for proven selective lookup benefits, test data ordering or query improvements for scans/aggregations, and compare before/after on the same dataset. Preserve required integrity constraints regardless of performance. No performance claim before measurement.

**Owner raised browser-originated SQL injection risk.** Treat browser/CLI/HTTP client inputs as untrusted. Bind values with parameters, select operators/SQL structure solely from fixed server-side allowlists, reject unexpected fields and empty/invalid filters, do not echo raw input or database errors. Read-only access is defense in depth, not protection against unauthorized reads; expose only aggregate service results. Test direct HTTP requests that bypass browser validation and ensure query semantics and snapshot remain unchanged. No public SQL endpoint.

### ADR-06 refinement, each answer names its dataset (28 December 2026)

Ahmad approved this after a review of Stage 4. The architecture does not change.

- **Dataset ID.** Each answer has the `snapshot_id` of its dataset. This is the random name that publication already uses.
- **Data quality.** Each API answer has `REVIEW_REQUIRED` or `NO_REVIEW_FLAGS`. The `query` command shows the state as a sentence, and only for the official question. The state is one value for the whole dataset, never a number of records. It uses the review rule of ADR-04, so it is about the official question.
- **One read.** The ID, the state and the count come from one locked connection.
- **Older datasets.** A dataset without the state gives `REVIEW_REQUIRED`. Unknown must not look clean. It is not migrated.
- **Strict input.** A repeated JSON field is refused.
- **Repeated queries.** The risk stays. `docs/technical-design.md`, section 6, shows it with an example. No login, query limit or added noise is built.

## ADR-07, Testing, benchmarking and correctness verification (approved)

Use pytest and standard-library fixtures/reference implementation, FastAPI test client for HTTP contract, local temporary directories and a small repeatable benchmark runner. No separate test database service, universal data quality framework, load-testing cluster or AI judge. Write tests alongside each vertical slice. Use only organizer files and small test fixtures derived from them; no real patient data, no supplied or derived patient data in submission.

Acceptance levels.
1. Small deterministic fixtures, manually determined expected membership. Age at first metformin including under-18 first event followed by adult prescription, birthday boundary and explicit leap-day convention; diagnosis any date; exact 5.7 excluded; later calendar day strictly required; multiple qualifying observations counted once; value/time on separate observations must not satisfy one combined predicate. Literal timestamp dates preserved; unknown/missing data handled by documented rules.
2. **Pipeline validation.** Expected file/schema checks, recoverable parser rejects and fatal unrecoverable records, raw exact duplicates vs legitimate repeated events, legitimate optional blanks, invalid dates including event before birth, orphan references, identity conflicts, unknown/incompatible units, known unit mapping and drug ingredient coverage. Reconcile accepted/rejected/duplicate/parse-failed records per source and check referential integrity. Verify input files untouched and reruns reproducible with same key and namespace; fixture counts derived from known changes.
3. **Privacy/API.** HMAC stable across tables/reruns, no collision, domain separation, no raw IDs/names/addresses or identifying fixture markers in released data, error responses, logs, certificates or published schema. Suppress counts 0 to 9, release exactly 10 and above; no private count/membership/hash via alternate CLI/API/certificate paths. Invalid filter combinations, malformed input, untrusted operator or SQL-looking data cannot change SQL structure or database state. No arbitrary SQL or patient export. Document residual repeated-query disclosure and local trust boundary.
4. **Atomicity/recovery.** Candidate failure before commit/publish retains prior snapshot, injected interruption leaves no active partial data, cleanup of stale workspaces, no original file deletion, read uses one snapshot. Verify Windows handle behavior on target hardware. ZIP safety tests if ZIP support ships.
5. **Independent reference.** Simple Python CSV/date/set-based evaluator, separate from production SQL, on trusted raw source for official question with explicitly documented accepted-data assumptions and independent rules. Compare internal patient membership, not merely count, using temporary identity linkage; explain any legitimate corrections/rejections rather than forcing a result. Compare against manually constructed fixture expectations too. Any earlier exploratory result is a diagnostic reference only, not a production assertion/hardcoded answer. If date shift ships, verify unshifted vs shifted membership, per-patient single offset across all retained date columns, event intervals, birthday eligibility, and no raw-date exposure. Do not claim verification if checks did not execute/pass; no membership values/hashes in public certificate.
6. **Benchmark after correctness.** Fixed hardware, version, dataset fingerprint, workload and repetitions; record ingestion wall time, peak memory and DB size, cold/warm SQL and HTTP latency (mean, median, p95); proposed targets mean under 300ms and p95 under 1s, not measurements or promised SLA. EXPLAIN ANALYZE if slow, compare before/after one change at a time. Preserve correctness and integrity. Report actual results, including failures.

**Demo priority.** Wrong lab unit, impossible date, orphan record, isolating query, direct malicious API request; show sanitized rejection evidence and unchanged correct result. Mandatory gates before bonuses are one-command reusable folder ingestion, all four tables, complete audit, generic drug/unit normalization, private stable aliases, aggregate query endpoint, at least three bad-input tests, <10 suppression, submission docs and AI log. Optional date shift and certificate only if time allows; certificate evidence must not leak suppressed counts or membership. UI optional after core acceptance. Use a fresh same-layout derived fixture to prove no dataset-specific answer or patient IDs are embedded. Target 25 correctness + 25 privacy first; retain evidence for code, originality, demo scoring. 

### ADR-07 refinement, what a verification means (28 December 2026)

Level 5 is now the `verify` command. It fixes these points.

- The result is `PASS`, `REVIEW_REQUIRED` or `FAIL`. Equal patients are not enough for `PASS`, because a rejected record could still change the answer.
- The result belongs to one source, one dataset, one rule version and the official question. It says nothing about other filters.
- Each load saves the SHA-256 of its source files in the private audit folder. `verify` refuses other files. Otherwise a person could edit the source to test who is in a hidden group.
- `verify` is a command for the person who loads the data. The API does not offer it.
- Loading does not run `verify`. A dataset can be active without this check, and `verify` must then run by hand.

Core architecture frozen by owner. Implementation details and documented test conventions may be refined only when necessary, with evidence; major scope or architecture changes require owner approval. Mandatory correctness, privacy, API, audit and submission gates take precedence over date shifting, certificate, ZIP convenience and UI. Build from the companion implementation documents.
