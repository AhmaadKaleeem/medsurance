# Benchmarks

## In plain words

This page records how long Medsurance takes and how much memory it uses. Only the loading stage exists today, so only loading has results. The numbers come from one laptop and a few runs. They show the size of the cost, not a guaranteed speed.

## Stage 1 after the loading fixes

RSS (resident set size) is the physical memory that the process holds.

Measured on 28 December 2026. The [ADR-04 refinement](ADR.md) explains the fixes. This is the current result.

| Measure | Result | Runs |
|---|---|---:|
| Time for the full command | 11.08 s, 13.98 s, 10.93 s (median 11.08 s) | 3 |
| Peak process memory (RSS) | 446 MB, 446 MB, 446 MB | 3 |
| Peak size of temporary files | 86 MB, 86 MB, 86 MB | 3 |

All 1,891,032 rows loaded, 0 failed and 0 blank lines were found. The row counts per file did not change. A separate check compared every value with Python's `csv` reader and found 0 different rows. Both sides use that reader's rules for record ends.

**Time is higher than before.** The loader now reads each file one more time to check its records. The runs were not a controlled comparison, so this page gives no ratio. Four other runs on the same day took 10.76 s, 9.36 s, 8.85 s and 8.89 s. The first three ran under the memory sampler.

**Memory is higher than before.** The record check alone used 26 MB on `observations.csv`. DuckDB alone used 202 MB on that file with parallel reading and 419 MB without it. Parallel reading lost rows and added false rows in the review, so it stays off.

A process outside the command read the peak memory. The base is commit `15a2b33` with uncommitted changes, in these files:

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

**Input:** the organizer's synthetic dataset, 340,933,852 bytes in four files.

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
| Mean time for an HTTP query | Below 300 ms | Not yet, the query stage does not exist |
| 95th percentile time for an HTTP query | Below 1 s | Not yet, the query stage does not exist |
| Loading time | No goal set | See Stage 1 |

## Method

The environment, command and limits apply to both Stage 1 sections. The code revision, memory and temporary file details describe the earlier version.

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
