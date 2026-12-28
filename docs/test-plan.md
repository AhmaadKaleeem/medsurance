# Medsurance Test Plan and Evidence

## In plain words

This page lists the ways Medsurance could give a wrong or unsafe answer, and the test for each one. Examples are a lab test in the wrong unit, an impossible date, and a question that points to one person.

A second, separate method also works out the main answer from the source files. If the two methods find different patients, we investigate before we trust the result.

`ING` tests cover loading, `Q` queries, `P` privacy, `S` date shifting, `A` safe updates and `V` the final comparison.

## Document status

Automated tests exist for ING-01 to ING-17, Q-01 to Q-27, P-01, P-02, P-04 to P-06h, P-08 to P-11, P-07, S-01 to S-04, A-01 to A-05 and V-01 to V-10. P-03 is tested for the published file, the audits and the command output. For the API, only the errors and the list of endpoints are tested. Stage 5 recorded V-02 on the supplied data and repeated the CLI workflow on two smaller same-layout folders. The release run recorded 468 passing tests. See the [verification limits](architecture.md#verification-limits). Use pytest, tmp_path, FastAPI TestClient/httpx, standard-library reference. Generate small local fixtures from organizer data; do not commit source or derived patient data, only fixture generator code and assertions. Never use real patient data.

| ID | Input / condition | Expected assertion |
|---|---|---|
| ING-01 | Valid four CSVs, reordered headers | Load by names; source hashes unchanged |
| ING-02 | Missing file/header, duplicate headers | Fatal safe error, previous active snapshot unchanged |
| ING-03 | Recoverable malformed row, multiple parser errors | One `PARSE_FAILED` row status; private safe locator |
| ING-04 | Unclosed quoting, unknown boundaries | Abort; no invented conservation |
| ING-04a | Broken row after 32,000,000 bytes | One parse failure; every later row loads |
| ING-04b | Large quoted values with lines that look like rows | Each value stays one value; no false row |
| ING-04c | Surplus empty field | Parse failure; no value moves |
| ING-04d | Loaded rows differ from the record check | Abort with `ROWS_NOT_CONSERVED` |
| ING-04e | Blank lines outside and inside quotes | Count only the outside lines; byte offsets stay correct |
| ING-04f | Folder named like `STATE=MA`; extra column names | No column is replaced; extra columns have neutral names |
| ING-04g | Quotes in the header that span lines | Abort with `INVALID_HEADER`; no row hides in a column name |
| ING-05 | Header-only patients / empty clinical table | No usable patient table abort; legitimate empty clinical table may produce suppressed count |
| ING-06 | Exact raw duplicate | One retained, one removal audit |
| ING-07 | Same calendar day distinct timestamps/readings | Preserve both |
| ING-08 | Missing STOP, encounter, indication | Retain eligible record |
| ING-09 | Missing required ID, code, start, DOB | Reject |
| ING-09a | Death date that is not readable | Keep the patient; date unknown; warn |
| ING-10 | Orphan reference | Reject and audit |
| ING-11 | Conflicting patient IDs after exact dedup | Abort candidate |
| ING-12 | Impossible date, event before birth, end before start | Reject |
| ING-12a | Stop before start on another day, and same day at an earlier time | Reject both with `NEGATIVE_DURATION`; check runs before dates are shortened |
| ING-12b | Stop equals start; stop blank | Accept both |
| ING-12c | Timezone offsets with times in order but written dates reversed, and the opposite case | Reject both; no date is changed |
| ING-12d | Audit entry for a rejected row | Only run ID, file, record number, row status, reason code, rule version |
| ING-12e | Rejected metformin row | Run reports it; verification does not pass until reviewed |
| ING-13 | Event after death | Documented warning/investigation |
| ING-14 | Valid numeric/text; NaN, Inf, invalid numeric | Correct types; invalid rejects |
| ING-14a | Values just below, at and just above 5.7 | Exact comparison; a 21st decimal place rejects |
| ING-14b | HbA1c at 0 and 100, total protein at 20, each with the smallest step beside it | Reject impossible values; flag rejected HbA1c |
| ING-15 | Verified convertible / unknown incompatible / missing required units | Verified conversion only; unknown quarantine |
| ING-16 | Known, brand-only, unlisted, combination and conflicting medication | Reviewed code or exact text; reject the rest |
| ING-16a | Rejected drug that could be metformin, such as a brand name | Reject and flag; the text never gives the name |
| ING-17 | Every row status | Input=accepted+rejected+duplicate+parse-failed per source |
| ING-18 | New same-layout derived dataset | Computed correct result, no embedded answer or IDs |
| Q-01 | First metformin 17, repeat at 18, later high lab | Excluded |
| Q-02 | Exactly 18 vs one day before birthday | Eligible vs excluded if other criteria pass |
| Q-03 | Leap birthday Feb 28 vs March 1 in nonleap year | Documented March 1 convention |
| Q-04 | 5.7 exactly, just below, just above | Strict >, no silent precision change |
| Q-05 | Same day later hour, next day, prior day | Excluded / eligible / excluded |
| Q-06 | Diagnosis before or after treatment | Both satisfy diagnosis any date |
| Q-07 | Repeated diagnoses/drug/lab | Distinct patient counts once |
| Q-08 | High lab before, low lab after | Excluded (same observation must match) |
| Q-09 | Timestamp offset crossing UTC date | Written calendar date |
| Q-10 | Diagnosis/drug/lab alone and combined | Expected fixture membership/count |
| Q-11 | Invalid operator, unit, precision, empty/mismatched filters | Safe 422 with no raw input echo |
| Q-12 | No published dataset | Safe 503 |
| Q-13 | API and CLI official preset | Same shared release semantics |
| Q-14 | Lab test between two adult metformin starts | Eligible, because the first start counts |
| Q-15 | JSON number `6.09999999999999999999` against 6.1 | Exact comparison; the API never rounds |
| Q-16 | Preset together with another filter | Safe error, no silent change of the preset |
| Q-17 | Patients who all differ; three patients who have the evidence only together | Exact set of patients, compared privately with a list made by hand |
| Q-18 | 36 diagnosis events of 12 patients | 12 |
| Q-19 | Empty start date or age in a published medication | The schema refuses it |
| Q-20 | Each command line option changed or removed | The count changes as worked out by hand |
| Q-21 | Repeated JSON field, also inside `lab`; age such as `1_8` | Safe error |
| Q-22 | Rejected HbA1c, metformin or diabetes record; unreadable record | `REVIEW_REQUIRED` in every API answer, without a number |
| Q-22b | Rejected record with a damaged or unreviewed code | Flags; the code is not corrected |
| Q-22c | Rejected record of another disease, another reviewed lab test or an electrocardiogram | Does not flag |
| Q-22d | Accepted diagnosis with a whole code that no list has | Accepted, no flag |
| Q-23 | Dataset without a saved quality state | Answers, with `REVIEW_REQUIRED` |
| Q-24 | New dataset goes live directly after the first read | Count, ID and quality all describe the old dataset |
| Q-25 | Four clients during a publication | Each answer fits its question and its dataset; order is checked within one client only |
| Q-26 | Threshold with 40 decimal places that end in zeros | Same answer as without the zeros |
| Q-27 | Drug name that is a part of another ingredient | No match |
| P-01 | Same patient across tables and reruns | Same alias, no orphan, no permanent raw map |
| P-02 | Separate domain/namespace | Different alias; deterministic same context, no collision |
| P-03 | Source identifying test markers | No identifying values in published DB, logs, responses/errors, catalog, certificate; private source locator audit only |
| P-04 | True counts 0,1,9,10,11 | 0 to 9 same suppressed response; 10+ release, no alternate leakage |
| P-05 | Direct HTTP SQL-looking values, malicious operator, extra fields | Safe rejection or bound literal; DB state and query semantics unchanged |
| P-06 | Raw SQL / patient export | Absent |
| P-06a | Reader connection tries to write, read another file, export, attach, install or change a setting | Database refuses each one |
| P-06e | Arguments that `serve` gives to Uvicorn | `127.0.0.1` only, access log off, connection limit 16 |
| P-06f | Settings that DuckDB reports for a reader | No external access, no temporary files, 2 GB memory limit, locked |
| P-06g | Query with a hidden or shown count | Nothing in the output or the log |
| P-06b | Request with another host name, a plain text body or a large body | Refused with 400, 422 and 413 |
| P-06h | Body over 4,096 bytes, with and without a length | 413 |
| P-06c | Database or file failure during a request | Generic 500; no path in the answer or the log |
| P-06d | Port that cannot exist | Safe error, no trace with local paths |
| P-07 | Suppressed or unverified certificate | No count/hash/membership or false verification PASS |
| P-08 | Key missing, damaged or replaced in an existing workspace, also when `active.json` is gone | Fail, no silent key rotation |
| P-09 | Raw stage/temporary mapping | Closed, cleaned, no raw tables in candidate |
| P-10 | A name in a diagnosis or drug code column | Reject with `INVALID_CODE`, because codes are published as written |
| P-11 | Birth date that gives an age above 122 | Keep the row and warn with `IMPLAUSIBLE_AGE`; no date is changed |
| S-01 | Date shift enabled | Same nonzero allowed offset across patient dates |
| S-02 | Same key/namespace rerun | Deterministic offset |
| S-03 | Same/next-day lab, leap birthday | Intervals and original eligibility preserved |
| S-02a | A shifted date outside the years 1 to 9999 | Abort; no date is clipped; old snapshot stays active |
| S-04 | Unshifted vs shifted membership | Exact set match, otherwise disable bonus |
| A-01 | Existing valid snapshot then fatal input | Old snapshot remains active |
| A-02 | Fault before commit / after commit before publication | No partial dataset |
| A-02a | Process killed at five points, up to just after the pointer change | One whole dataset is active; the next run cleans up |
| A-03 | Stale failed run after interruption | Cleanup nonactive stale only, source unchanged |
| A-04 | Read during publish, Windows open handles | One snapshot per read, safe lock and cleanup |
| A-05 | Concurrent ingestion | Serialize publication, no corrupt pointer/live run deletion |
| A-06 | ZIP traversal, duplicate entries, expansion limit if shipped | Reject unsafe archive |
| V-01 | Manual fixture and independent reference | Exact expected membership |
| V-02 | Real organizer source | Fresh profile, conservation, no orphans, reviewed mapping, reference membership equals production |
| V-03 | Changed source fingerprint | New snapshot, stable patient aliases in same namespace; fresh expected count |
| V-04 | Same count, but one different patient | FAIL |
| V-05 | One wrong rule in the production query | FAIL |
| V-06 | A rejected record that could change the answer | REVIEW_REQUIRED, also if only one method sees it |
| V-07 | Other, changed or unknown source files | Refuse; save no result |
| V-08 | The source or dataset changes during the check | Refuse; save no result |
| V-09 | A group of 0, 1, 9, 10 or 11 patients | The same output and the same saved fields; no count |
| V-10 | Random damaged rows, 600 patients, three fixed seeds | Both methods find the same patients |

Demo five priority cases ING-15, ING-12, ING-10, P-04, P-05; official minimum three. Show safe audit summaries, not source rows.

## Independent verifier

It is built. The technical design explains it in "How the second check works now (Stage 5)". The hand-made patients in `tests/test_verification.py` come first. Their expected results were worked out from the rules, not from a program.

`python -m medsurance verify` gives `PASS`, `REVIEW_REQUIRED` or `FAIL`. If nobody ran it, the state is "not checked".

## Benchmark
First correctness. Record laptop OS CPU/RAM, Python/DuckDB versions, private dataset fingerprint, workload and config. Cold fresh process (separately startup/open), warm 3 warmup calls then 30 sequential repeats each of official, lab-only, diagnosis-only, medication-only and a suppressed fixture. perf_counter elapsed, mean/median/nearest-rank p95, sample size/errors; ingestion time, rows/s, DB size, peak process RSS if reliable (otherwise unavailable). SQL vs HTTP separately. Proposed goals mean HTTP <300 ms and p95 <1s, not measured results. EXPLAIN ANALYZE privately if slow, one change at time, repeat same workloads and membership checks. No index or speed claim without evidence.

The results are in [benchmarks.md](benchmarks.md).

Record exact command, actual exit/results, sanitized evidence and date/environment. Track failures and corrections. Fresh install and git tracked-file review before submission. Never claim legal compliance or anonymization; document combined-query risk.
