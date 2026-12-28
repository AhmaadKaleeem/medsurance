# Benchmarks

## In plain words

This page records how long Medsurance takes and how much memory it uses. Loading, checking, protecting, publishing and answering have results. The numbers come from one laptop and a few runs. They show the size of the cost, not a guaranteed speed.

## Stage 5, the controlled benchmark

Measured on 28 December 2026. These are the current results for loading, checking and answering. No test ran at the same time, and one measurement ran after the other. The processor load was 25% before the start and 15% after the end, from other programs.

| Item | Value |
|---|---|
| Laptop | Lenovo 20XXS1RV00, Intel Core i7-1165G7 with 4 cores, 16 GB, on mains power, "Balanced" power plan |
| Software | Windows 11 build 26300, Python 3.12.10, DuckDB 2.0.1 |
| Data | The supplied source, 341 MB. The dataset file has 45 MB |

**Whole commands, 3 runs each**

| Command | Fastest | Mean | Median | Slowest | Peak memory |
|---|---:|---:|---:|---:|---:|
| `ingest` | 32.5 s | 37.0 s | 37.7 s | 40.9 s | 958 MB |
| `verify` | 13.8 s | 14.9 s | 15.4 s | 15.7 s | 96 MB |

**One question over HTTP, one after the other**

| Question | Requests | Fastest | Mean | Median | p95 | Slowest |
|---|---:|---:|---:|---:|---:|---:|
| Official, first request of a new server | 10 | 101 ms | 135 ms | 116 ms | 308 ms | 308 ms |
| Official | 50 | 60 ms | 72 ms | 71 ms | 91 ms | 92 ms |
| Lab only | 50 | 54 ms | 68 ms | 65 ms | 83 ms | 88 ms |
| Diagnosis only | 50 | 32 ms | 44 ms | 47 ms | 55 ms | 61 ms |
| Medication only | 50 | 35 ms | 48 ms | 48 ms | 60 ms | 62 ms |
| Unknown diagnosis, hidden count | 50 | 31 ms | 43 ms | 46 ms | 55 ms | 64 ms |

**The same questions without HTTP**

| Question | Requests | Fastest | Mean | Median | p95 | Slowest |
|---|---:|---:|---:|---:|---:|---:|
| Official | 50 | 55 ms | 66 ms | 63 ms | 85 ms | 90 ms |
| Lab only | 50 | 56 ms | 74 ms | 69 ms | 88 ms | 297 ms |
| Diagnosis only | 50 | 33 ms | 47 ms | 41 ms | 69 ms | 72 ms |
| Medication only | 50 | 37 ms | 52 ms | 52 ms | 65 ms | 69 ms |
| Unknown diagnosis, hidden count | 50 | 35 ms | 49 ms | 48 ms | 57 ms | 57 ms |

- A new server needed 1.0 s to start. This time is not in the first-request row. Its peak memory was 186 MB.
- Three requests came before each row of 50 and are not in it. With 10 requests, the p95 is the slowest one.
- "New server" means a new process. Windows could still have the file in memory, so this is not a start after a reboot.
- "Without HTTP" includes the lock, opening the file and the query. The difference to HTTP is smaller than the normal change between runs.
- The goals were a mean below 300 ms and a p95 below 1 s. Every question met both, so no index was added.
- The drug rule of the second method changed after these `verify` runs. The change adds a few text checks for each medication row. A later change reads the active dataset once more before it saves the result.
- Do not read a speed gain from a comparison with the older tables below. Their conditions were different.

## Stage 4, answer a question

Measured on 28 December 2026 on the published dataset. This was a first look. The Stage 5 table is the current one. One client sent one request at a time to the real `serve` command.

| Query | First request | Median of the next 20 | Slowest of the next 20 |
|---|---:|---:|---:|
| Official preset | 87 ms | 120 ms | 137 ms |
| The same question as a general query | 121 ms | 113 ms | 129 ms |
| Diagnosis only | 68 ms | 64 ms | 84 ms |
| Medication only | 66 ms | 65 ms | 84 ms |
| Lab only, HbA1c above 5.7% | 94 ms | 107 ms | 179 ms |
| Unknown diagnosis, hidden count | 74 ms | 75 ms | 278 ms |

- The time includes HTTP, the lock, opening the database and the query. The SQL alone was not measured.
- The query command took 0.95 s once, with the start of Python.
- The highest memory use of the server process was 178 MB.
- The dataset files had the same SHA-256 before and after all queries.
- No index was added.

### After the dataset ID and data quality were added

Measured on 28 December 2026 with the same data in a new dataset. Three requests came first and are not in the table. The laptop did other work at times, so the two tables do not show a small change in speed.

| Query | Requests | Mean | Median | p95 | Slowest |
|---|---:|---:|---:|---:|---:|
| Official preset | 30 | 114 ms | 94 ms | 170 ms | 210 ms |
| Diagnosis only | 30 | 70 ms | 64 ms | 115 ms | 116 ms |
| Medication only | 30 | 56 ms | 55 ms | 72 ms | 73 ms |
| Lab only, HbA1c above 5.7% | 30 | 126 ms | 119 ms | 190 ms | 214 ms |

### The wider review rule changed no result on this data

Rule version 3.1 also flags damaged and unreviewed codes. The supplied data was loaded again on 28 December 2026 and compared with version 3.0.

| Result | Version 3.0 | Version 3.1 |
|---|---:|---:|
| Accepted rows | 1,847,174 | 1,847,174 |
| Rejected rows | 42,609 | 42,609 |
| Records to review | 0 | 0 |
| Data quality | `NO_REVIEW_FLAGS` | `NO_REVIEW_FLAGS` |

The four cohort counts of the comparison were also equal. One load took 52.7 seconds, with tests running at the same time, so this is not a speed result.

A body of 200 MB was sent to the server with and without a length. Both got 413. The peak memory of the server went from 76 MB to 78 MB.

### Busy readers and publication

A small made-up dataset was published while other programs asked questions without a pause. Each line is one run.

| Readers | Time to publish |
|---:|---:|
| 0 | 0.7 s |
| 4 | 1.3 s |
| 12 | 9.8 s |
| 14, on a larger made-up dataset | 11.1 s |

- All requests got status 200. No publication failed.
- A publisher waits for up to 30 seconds. With more or slower readers it could fail, and the old dataset would stay active. This was not seen and not ruled out.
- The connection limit is set to 16. With Uvicorn 0.58.0, 14 idle connections and one request gave 200. 15 idle connections and one request gave 503.

## Stage 3, protect and publish

Measured on 28 December 2026. This is the current result for loading. It covers the full command, from the source files to the active dataset. Date shift was off.

| Measure | Run 1 | Run 2 | Run 3 | Median |
|---|---:|---:|---:|---:|
| Time for the full command | 30.97 s | 35.85 s | 48.08 s | 35.85 s |
| Check the rows | 13.98 s | 13.31 s | 19.38 s | 13.98 s |
| Make the aliases | 2.91 s | 4.40 s | 7.21 s | 4.40 s |
| Build and check the new dataset | 3.01 s | 3.62 s | 5.68 s | 3.62 s |
| Publish | 0.01 s or less | 0.01 s | 0.01 s | 0.01 s |
| Peak process memory (RSS) | 901 MB | 907 MB | 900 MB | 901 MB |
| Peak size of temporary files | 355 MB | 329 MB | 369 MB | 355 MB |

The published file was 45,101,056 bytes, about 43 MB, after the last run.

**The laptop was busy.** Other programs ran, and the times rose from run to run. Stage 2 code took 22.55 s and 774 MB between runs 1 and 2. Its earlier times were 17.96 s to 18.68 s. Do not compare the Stage 3 times with those earlier times.

The row counts are the same as in Stage 2, with 1,847,174 accepted, 42,609 rejected, 1,249 repeated and 0 failed. The two new rules, `INVALID_CODE` and `IMPLAUSIBLE_AGE`, found no row in this source.

These checks ran on the published file. A separate program compared it with the raw source.

| Check | Result |
|---|---|
| Raw IDs, names, addresses, places or ID numbers among 342,176 different text values | 0 found |
| Patient ID shapes, SSN shapes, addresses or the key in the bytes of the file | 0 found |
| Patient ID shapes in the audits | 0 found |
| Events without a patient | 0 |
| Patients with the expected alias | 3,539 of 3,539 |
| Age at the start of a medication | 0 to 109 years |
| Rule check from Stage 2, run again on the new audit | 0 differences in 1,891,032 rows |

A search of the bytes can miss text that DuckDB compressed. The first check reads the values themselves, so it does not have this limit.

**Date shift.** One more run used `--date-shift` with the same key. All 3,539 patients moved by 1 to 180 days, forward or back. After the shift was undone, 0 rows differed in the four tables, ages included. This alone does not prove that the group stays the same. Stage 5 compared the patients, and they are the same.

The base is commit `6bf0c53` with uncommitted changes, in these files.

| File | Blob |
|---|---|
| `src/medsurance/cli.py` | `e244459` |
| `src/medsurance/ingestion/staging.py` | `a2a1bc9` |
| `src/medsurance/validation/checks.py` | `3d74e37` |
| `src/medsurance/privacy/aliases.py` | `10ed368` |
| `src/medsurance/storage/candidate.py` | `ffed489` |
| `src/medsurance/storage/workspace.py` | `8a17dd8` |

## Stage 2, load and check

Measured on 28 December 2026. Stage 3 now includes this work. It covers the full command, which loads, removes repeated rows, checks the rules and normalizes the values.

| Measure | Result | Runs |
|---|---|---:|
| Time for the full command | 17.96 s, 18.29 s, 18.68 s (median 18.29 s) | 3 |
| Peak process memory (RSS) | 768 MB, 769 MB, 767 MB | 3 |
| Peak size of temporary files | 297 MB, 272 MB, 296 MB | 3 |

RSS (resident set size) is the physical memory that the process holds. Time and memory come from the same runs. The time is the one that the command prints, so it leaves out Python startup. Other programs were open.

In one separate run, checking the four tables took about 7 of 28 seconds. That run came before the review changes.

| File | Loaded | Accepted | Rejected | Repeated rows removed | Failed to load |
|---|---:|---:|---:|---:|---:|
| `patients.csv` | 3,539 | 3,539 | 0 | 0 | 0 |
| `conditions.csv` | 35,874 | 35,874 | 0 | 0 | 0 |
| `medications.csv` | 371,210 | 370,965 | 245 | 0 | 0 |
| `observations.csv` | 1,480,409 | 1,436,796 | 42,364 | 1,249 | 0 |
| Total | 1,891,032 | 1,847,174 | 42,609 | 1,249 | 0 |

Accepted, rejected, repeated and failed rows add up to the input for each file.

| Rule | Rows | Effect |
|---|---:|---|
| `NEGATIVE_DURATION`, a medication stops before it starts | 70 | Rejected |
| `DRUG_CONFLICT`, the code and the text name different drugs | 175 | Rejected |
| `SUSPECTED_UNIT_MISMATCH`, globulin in `g/L` | 12,773 | Rejected |
| `IMPLAUSIBLE_VALUE`, total protein above 20 `g/dL` | 12,773 | Rejected |
| `UNSUPPORTED_UNIT`, no safe conversion | 14,670 | Rejected |
| `UNREVIEWED_TEXT`, ECG reports and unlisted text | 2,148 | Rejected |
| `AFTER_DEATH`, event after the death date | 2,178 | Kept |

A second program in plain Python applied the same rules again. It found 0 differences in 1,891,032 rows. It uses the same drug, unit and category lists, so it does not prove that the lists are right.

The base is commit `ba8f70c` with uncommitted changes, in these files.

| File | Blob |
|---|---|
| `src/medsurance/cli.py` | `00755de` |
| `src/medsurance/ingestion/staging.py` | `13f83cb` |
| `src/medsurance/validation/checks.py` | `ab925e5` |
| `src/medsurance/validation/catalog.py` | `53aa7e3` |

The first version of these rules rejected 16,868 rows. The review rejected 25,741 more. They are 12,773 globulin, 12,773 total protein, 175 drug conflicts and 30 enzyme results, less 10 globulin rows that are now accepted.

## Stage 1 after the loading fixes

Measured on 28 December 2026. The [ADR-04 refinement](ADR.md) explains the fixes. Stage 2 now includes this work.

| Measure | Result | Runs |
|---|---|---:|
| Time for the full command | 11.08 s, 13.98 s, 10.93 s (median 11.08 s) | 3 |
| Peak process memory (RSS) | 446 MB, 446 MB, 446 MB | 3 |
| Peak size of temporary files | 86 MB, 86 MB, 86 MB | 3 |

All 1,891,032 rows loaded, 0 failed and 0 blank lines were found. The row counts per file did not change. A separate check compared every value with Python's `csv` reader and found 0 different rows. Both sides use that reader's rules for record ends.

**Time is higher than before.** The loader now reads each file one more time to check its records. The runs were not a controlled comparison, so this page gives no ratio. Four other runs on the same day took 10.76 s, 9.36 s, 8.85 s and 8.89 s. The first three ran under the memory sampler.

**Memory is higher than before.** The record check alone used 26 MB on `observations.csv`. DuckDB alone used 202 MB on that file with parallel reading and 419 MB without it. Parallel reading lost rows and added false rows in the review, so it stays off.

A process outside the command read the peak memory. The base is commit `15a2b33` with uncommitted changes, in these files.

| File | Blob |
|---|---|
| `src/medsurance/cli.py` | `0c5fed5` |
| `src/medsurance/ingestion/source.py` | `b008d09` |
| `src/medsurance/ingestion/staging.py` | `5eb8902` |

A later review added a check for line breaks in column names and changed one error message. It also removed unneeded code for a mark at the file start. The load itself did not change.

## Stage 1 before the loading fixes

Kept as a record. This version had the loading errors that ADR-04 describes.

Measured on 28 December 2026.

| Measure | Result | Runs |
|---|---|---:|
| Time for the full command | 5.29 s, 5.99 s, 5.67 s (median 5.67 s) | 3 |
| Peak process memory (RSS) | 229 MB, 230 MB, 229 MB | 3 |
| Peak size of temporary files | 87 MB, 87 MB | 2 |

Here, 1 MB of memory or disk is 1,048,576 bytes.

**Input.** The organizer's synthetic dataset, 340,933,852 bytes in four files.

| File | Rows loaded | Rows failed |
|---|---:|---:|
| `patients.csv` | 3,539 | 0 |
| `conditions.csv` | 35,874 | 0 |
| `medications.csv` | 371,210 | 0 |
| `observations.csv` | 1,480,409 | 0 |
| Total | 1,891,032 | 0 |

A separate check compared every loaded row with Python's `csv` reader. It found 0 different rows.

### Earlier version

Commit `05d9b66` took 6.23 s, 5.29 s and 5.32 s in one set. A later single run took 6.65 s. These sets are too small to show that one version is faster.

## Targets

These are proposed goals from the [product requirements](PRD.md). They are not results.

| Target | Goal | Measured |
|---|---|---|
| Mean time for an HTTP query | Below 300 ms | Met. The official question took 72 ms |
| 95th percentile time for an HTTP query | Below 1 s | Met. The official question took 91 ms |
| Time from source files to active dataset | No goal set | 37.0 s mean, see Stage 5 |

## Method

The environment, command and limits apply to all sections, except where a section says otherwise. The code revision, memory and temporary file details describe the earlier version.

### Environment

| Item | Value |
|---|---|
| Processor | Intel Core i7-1165G7, 4 cores, 8 threads |
| Memory | 16 GB installed |
| Disk | NVMe SSD |
| System | Windows 11 Pro, 10.0.26300, Balanced power plan |
| Python | 3.12.10, 64-bit |
| DuckDB | 2.0.1, default settings (8 threads, 12.5 GiB memory limit) |

### Code revision

The base is commit `15a2b33` with uncommitted Stage 1 changes. These Git blob IDs identify the files.

| File | Blob |
|---|---|
| `src/medsurance/cli.py` | `62e939c` |
| `src/medsurance/ingestion/source.py` | `ecc5f8c` |
| `src/medsurance/ingestion/staging.py` | `2fdf161` |

The three timed runs and the first memory run came before a change to the text of two error messages. The loading code was the same.

### Command

```powershell
.\.venv\Scripts\python.exe -m medsurance ingest --source "<data folder>" --workspace "<private folder>"
```

### Time

A script started the command as a new process and read `time.perf_counter()` before and after it. The time includes Python startup, two SHA-256 passes over each file, the load and the cleanup. In the current version, it also includes the record check.

### Memory

The figure is peak resident memory of the whole process. Windows calls it `PeakWorkingSetSize`, and it covers both Python and DuckDB. It is not DuckDB's own memory counter.

- Run 1 read the value inside the process, after the command finished.
- Runs 2 and 3 read it from a second process. That process also sampled memory about every 20 ms, and the highest samples were 230 MB and 229 MB.
- Peak committed memory in runs 2 and 3 was 221 MB.

### Temporary files

The second process added the file sizes in the run folder at each sample. A short peak between two samples can be missed.

## Limits

- Three runs are too few for a reliable average, spread or percentile.
- The timing script read all the files first, so Windows could serve them from memory. No run after a restart was measured.
- Time and memory came from separate runs. For the earlier version, other work ran during the memory runs, so their times are not reported.
- The results cover one laptop, one dataset and one system. They do not predict larger files or other computers.

## Updates

Add a section after each stage. Give the date, code revision, command, number of runs and every result. Keep old results, and keep raw profiling files out of the repository.
