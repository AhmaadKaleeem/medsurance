# Medsurance · Problem 3

## In plain words

Medsurance lets researchers count patients who meet a study question without displaying individual records. The official question matched **66 patients** in the organizer’s synthetic data. A separate method agreed on exactly which patients matched.

**Design.** A Python command loads four CSV files into temporary DuckDB tables. It normalizes dates, medications, and lab units. It audits rejects and repeats, creates stable made-up identifiers, and publishes a checked snapshot. The CLI and local REST API share the same cohort query and suppress counts below ten. The official query checks age at the earliest valid metformin start, a qualifying diabetes diagnosis, and high HbA1c on a later day.

**Evidence.** Ingestion accepted 1,847,174 rows, rejected 42,609, and removed 1,249 duplicates across 1,891,032 input records. The independent check reported `PASS` on shifted and unshifted snapshots and on two smaller same-layout folders. The release run passed 468 tests.

**Original feature.** The Cohort Correctness Certificate came from needing to show judges which exact answer was independently checked. Local JSON ties saved evidence to one snapshot and the official query. It omits hidden counts and membership lists.

**Limits and omissions.** The certificate trusts the local audit and does not authenticate the executable. The verifier shares catalog facts with ingestion. Three deliberate errors in the second method still pass the tests. Released counts can expose small differences. We kept the application local and left out accounts, query-history controls, and a web interface to focus on the required pipeline.

**AI usage log.** Ahmad used AI assistants to draft code and tests, review edge cases, and edit submission documentation.

| What AI got wrong | What changed |
|---|---|
| Tests missed use of the latest metformin start | Added a lab result between two starts |
| The verifier missed a potentially relevant rejected medication | Added a review flag case and verified the correction |
| A concurrency test passed without the verification lock | Changed the test to measure overlap |
| The verifier could save `PASS` for a dataset that was replaced during the check | It now stops and saves nothing. A test covers it |

[Setup](../README.md) · [Design and limits](architecture.md) · [Demo](demo.md)
