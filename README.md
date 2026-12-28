# Medsurance

**Count the patients who match a study question, without showing who they are.**

Medsurance is a local clinical cohort counter in Python and DuckDB. It loads four CSV files of patient records, checks every row, and replaces real IDs with made-up ones. Researchers then ask questions from the command line or a REST API and get a count. A count below 10 is hidden.

A wrong count looks the same as a right one. One bad unit, one repeated row or one mixed-up date can change it, and nobody sees an error. Medsurance works out its main answer twice, with two separate methods, and compares the patients one by one.

| Measured on the organizer's synthetic data | Result |
|---|---|
| Patients who match the official question | **66** |
| Second method | `PASS`, the same 66 patients |
| Rows read | 1,891,032 in 4 files, 341 MB |
| Rows with a recorded outcome | All of them. 1,847,174 accepted, 42,609 rejected, 1,249 repeated rows removed |
| Load, check, protect and publish | 37.0 s mean of 3 runs |
| Official question over HTTP | 72 ms mean, 91 ms at the 95th percentile, 50 requests |
| Automated tests | 469 passed |

One laptop produced the times. See [benchmarks](#benchmarks).

**What a plain SQL pipeline does not give you**

- A reason for every rejected or removed row.
- A second program that reads the source files itself and compares patients, not totals.
- One rule that hides small counts, used by the command line, the API and the certificate.
- A certificate that says if this exact dataset was checked. A new load starts again as `UNVERIFIED`.

All patients in the data are synthetic, which means computer-made. The data is the Coherent Data Set from MITRE (CC BY 4.0), supplied for Dumroo Hackathon 2026, Problem 3.

## The question and the answer

> How many patients aged 18 or over when they started metformin, with type 2 diabetes, had at least one HbA1c above 5.7% after their first metformin date?

HbA1c is a blood test that shows average blood sugar over about three months. **66 patients match** under these rules.

| Part | Rule |
|---|---|
| Diabetes | SNOMED code `44054006`, on any date |
| Start | The earliest metformin `START` of the patient. A later start never replaces it |
| Age | 18 or over on that day |
| HbA1c | LOINC code `4548-4`, above 5.7%, so 5.7% itself does not count |
| Time | The test is on a later calendar day than the start. Dates are used as written |

The count describes this data only. It does not show that a drug caused a change.

## Quick start on Windows

You need Git, PowerShell, and Python 3.12.4 or a later 3.12 version. I tested it on Windows 11 only.

**1. Install**

```powershell
git clone https://github.com/AhmaadKaleeem/medsurance.git
Set-Location medsurance
py -3.12 -m venv .venv
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install -e .
```

**2. Point to the data**

Use the folder that holds the four CSV files. It can be anywhere outside the `medsurance` folder.

```powershell
$source = '..\coherent-clinical-data-csv'
$workspace = '..\medsurance-workspace'
```

If you have the organizer's zip file, unzip it first. Change the path to your download.

```powershell
Expand-Archive -Path "$HOME\Downloads\coherent-clinical-data-csv.zip" -DestinationPath ..
```

This makes `..\coherent-clinical-data-csv` with the four files inside. If your files are in another folder, set `$source` to that folder. The workspace is a private folder that Medsurance creates.

**3. Load, ask and check**

```powershell
& $python -m medsurance ingest --source $source --workspace $workspace --date-shift
& $python -m medsurance query --workspace $workspace --preset metformin-hba1c
& $python -m medsurance verify --source $source --workspace $workspace
```

The first command runs the whole pipeline on any folder with the same layout. The last two print this output.

```text
Question: How many patients have type 2 diabetes, first took metformin at age 18
or older, and on a later day had an HbA1c (blood sugar) result above 5.7%?

Answer: 66 patients
...
Verification: PASS
Patients: MATCH. The second method and the dataset agree on each patient.
```

`--date-shift` is optional. The answer is the same without it.

### Dataset requirements

The source folder must hold these four files, with their original column names. The column order does not matter.

| File | Rows supplied | Holds |
|---|---:|---|
| `patients.csv` | 3,539 | One row for each patient |
| `conditions.csv` | 35,874 | Diagnoses with SNOMED codes |
| `medications.csv` | 371,210 | Prescriptions with RxNorm codes |
| `observations.csv` | 1,480,409 | Lab results with LOINC codes, values and units |

`PATIENT` in the last three files matches `Id` in `patients.csv`. Medsurance only reads the source files. Keep the source and the workspace outside the repository, and never commit them.

## Ask other questions

The official question is only one example. Build your own from a diagnosis, a medicine, an age and a lab result. Use one filter or several. A patient must match all of them.

**Command line**

First list the medicines, lab codes and units that you can use.

```powershell
& $python -m medsurance catalog
```

Then ask. Change the values to ask something else.

```powershell
# Patients with type 2 diabetes
& $python -m medsurance query --workspace $workspace --diagnosis 44054006

# Patients who were 65 or older at their first lisinopril prescription
& $python -m medsurance query --workspace $workspace --medication lisinopril --minimum-age 65

# Patients with an HbA1c of 6.5% or more
& $python -m medsurance query --workspace $workspace --lab-code 4548-4 --lab-operator gte --lab-value 6.5 --lab-unit "%"

# Patients with type 2 diabetes and a warfarin prescription
& $python -m medsurance query --workspace $workspace --diagnosis 44054006 --medication warfarin

# A small group, so you do not see a number
& $python -m medsurance query --workspace $workspace --diagnosis 44054006 --medication colchicine
```

If fewer than 10 patients match, you see that the count is hidden. The `verify` command checks only the official question.

**REST API.** Start the server, then use a second PowerShell window for the requests.

```powershell
& $python -m medsurance serve --workspace $workspace --port 8000
```

```powershell
$base = 'http://127.0.0.1:8000'
Invoke-RestMethod "$base/api/v1/cohorts/presets/metformin-hba1c"
Invoke-RestMethod "$base/api/v1/cohorts/query" -Method Post -ContentType 'application/json' -Body '{"lab":{"code":"4548-4","operator":"gt","value":"5.7","unit":"%"}}'
```

A small group gets this answer. It is the same for every count from 0 to 9.

```json
{"snapshot_id": "run-a1b2c3d4", "data_quality": "NO_REVIEW_FLAGS", "status": "suppressed", "count": null, "reason": "minimum_cohort_size"}
```

[API and query commands](docs/api.md) lists every filter, address and error.

## How it works

```mermaid
flowchart LR
    accTitle: Medsurance data and evidence flow
    accDescr: Four files feed one published dataset. The query service releases counts, while a separate verifier records evidence for the local certificate.
    source["Four CSV files"] --> ingest["Load, check, protect"]
    ingest --> audit["Private audit of removed rows"]
    ingest --> snapshot["Published DuckDB dataset"]
    source --> verifier["Second method, plain Python"]
    snapshot --> verifier
    snapshot --> query["Cohort query"]
    query --> gate{"10 or more?"}
    gate -->|yes| count["Count"]
    gate -->|no| hidden["Hidden"]
    verifier --> evidence["Private check result"]
    evidence --> certificate["Certificate"]
    gate --> certificate
```

1. **Load.** Read each file as text and check where each record ends. An unclear end stops the load.
2. **Check and normalize.** Use one date format, generic drug names and one unit for each lab test. Record each rejected row with a reason code.
3. **Protect.** Replace patient and visit IDs with made-up ones. Copy only the approved columns.
4. **Publish.** Build the new dataset next to the old one, test it, then switch in one step. If a load fails, the old dataset stays active.
5. **Answer.** Count different patients with fixed queries, then apply the rule for small counts.

[Architecture](docs/architecture.md) shows each part in its own diagram.

## Privacy and security design

- **No answer shows an identity.** Names, addresses and ID numbers, including patient IDs, become made-up IDs. Each one is an HMAC-SHA256 value, made with a random 32-byte key on your computer. Birth dates stay in the private dataset only, and no answer shows them.
- **Dates can move.** `--date-shift` moves all dates of one patient by the same secret number of days, 1 to 180. The second method found the same patients after the shift.
- **There is no SQL field.** The API accepts a fixed set of typed filters and refuses unknown fields. An error never repeats the input.
- **Readers cannot write.** The query connection is read-only and cannot open other files.
- **The API stays local.** It listens on `127.0.0.1` only and has no login.

Hiding small counts does not stop every attack. Two allowed counts can differ by one patient and so reveal that patient. [The design](docs/technical-design.md#how-two-counts-can-show-one-patient) shows an example and the controls that a shared service would need.

## Independent check and certificate

`verify` reads the source files again with a separate program in plain Python. It works out the group for the official question and compares it with the published dataset, patient by patient.

| Result | Meaning |
|---|---|
| `PASS` | Both methods found the same patients |
| `REVIEW_REQUIRED` | The same patients, but a rejected record could change the answer |
| `FAIL` | The patients or the shown answer differ |

It refuses source files that did not make the dataset. It saves no result if the source or the dataset changes during the check.

The **Cohort Correctness Certificate** is my own addition. It shows a judge if this exact number was checked.

```powershell
& $python -m medsurance query --workspace $workspace --preset metformin-hba1c --certificate |
    ConvertFrom-Json |
    Select-Object count, verification_status, membership, date_shift_membership
```

```text
count verification_status membership date_shift_membership
----- ------------------- ---------- ---------------------
   66 PASS                MATCH      MATCH
```

It compares the saved check with the dataset, question, rules, date shift and source files. If one differs, the status is `STALE`. If there was no check, or for another question, the status is `UNVERIFIED`. The full output holds hashes of the source files, so keep it private.

## Benchmarks

| Operation | Runs | Mean | Median | Other |
|---|---:|---:|---:|---|
| `ingest`, whole command | 3 | 37.0 s | 37.7 s | 958 MB peak memory |
| `verify`, whole command | 3 | 14.9 s | 15.4 s | 96 MB peak memory |
| Official question over HTTP, warm server | 50 | 72 ms | 71 ms | 91 ms at the 95th percentile |

I ran each measurement alone on one laptop with an Intel i7-1165G7, 16 GB and Windows 11. It used Python 3.12.10 and DuckDB 2.0.1. HTTP requests came one after the other. Small changes to `verify` came after its runs. These numbers do not predict another computer or larger data. [Method and all results](docs/benchmarks.md)

## Tests

```powershell
& $python -m pip install -e ".[dev]"
& $python -m pytest -q
```

The 469 tests use made-up patients only.

| Area | What the tests try |
|---|---|
| Bad inputs | Wrong units, impossible dates, unknown patients, broken CSV files and repeated rows |
| Boundaries | The 18th birthday, exactly 5.7%, the same day and the next day, and groups of 9 and 10 |
| Failures | A process killed at five points during publication, a lost key and a changed source |
| Requests | SQL text, unknown fields, large bodies and other host names, sent to a real local server |
| Two methods | 600 random patients with damaged rows, where both methods must agree |

I also put wrong rules into copies of the code to see if a test fails. [Three such changes to the second method](docs/architecture.md#verification-limits) still pass the tests. The [test plan](docs/test-plan.md) links each risk to its test.

## Known limits

- **Counts can be compared.** Medsurance does not remember earlier questions. A shared service would need logins, a query history and limits on similar questions.
- **The two methods share fact lists.** Both use the same reviewed drug names and lab units. An error in a list would be in both.
- **Only the official question has a second check.** Other counts are not checked again.
- **Some valid rows are rejected.** A unit without a reviewed conversion is rejected. So is a number such as `6.1E+00`.
- **The certificate trusts its workspace.** A person who can edit the private folder can change the saved check.
- **It is a hackathon project.** It runs on one computer with synthetic data. It is not a medical or legal guarantee of privacy.

Possible next steps are a query history, more reviewed unit conversions and a web page. None of them exists today.

## AI use

I used AI assistants to draft code, tests and documents, and to attack the result. The AI made real mistakes, and tests or reviews found them. The [one-page submission](docs/design-and-ai-log.md) lists examples and what changed.

## Documents

| Document | Read it for |
|---|---|
| [One-page submission](docs/design-and-ai-log.md) | Design, limits, what I left out, AI log |
| [Two-minute demo](docs/demo.md) | The answer and the bad input tests |
| [API and query commands](docs/api.md) | Filters, answers and errors |
| [Architecture](docs/architecture.md) | Diagrams of each part |
| [Technical design](docs/technical-design.md) | Exact rules for dates, drugs, units and privacy |
| [Decisions](docs/ADR.md) and [requirements](docs/PRD.md) | Why it is built this way |
| [Test plan](docs/test-plan.md) and [benchmarks](docs/benchmarks.md) | Evidence |
