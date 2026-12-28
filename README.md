# Medsurance

Medsurance counts the patients who match a study question, without showing who they are.

For [the research question it was built around](#the-question-and-the-answer), the answer is **66 patients**. A second program reads the original files again with its own code and finds the same 66 people.

Researchers often need only a number from patient records, but the files also hold names, addresses and ID numbers. They have repeated rows, blank fields and lab results in mixed units too, and any of these can change the number without causing an error. Medsurance checks every row, saves a reason for each one it removes, and replaces the real IDs with made-up ones. If fewer than 10 patients match a question, it hides the count.

It runs on one computer with Python and DuckDB. You ask questions from the command line or a local REST API.

| Result on the supplied data | |
|---|---|
| Patients who match the research question | **66** |
| Check by the second program | `PASS`, the same 66 patients |
| Rows read | 1,891,032 in 4 files, 341 MB |
| Time to load all the rows | 37.0 s on average, 3 runs |
| Time to answer over HTTP | 72 ms on average, 50 requests |
| Automated tests | 470 passed |

The times come from one laptop. See [benchmarks](#benchmarks).

The patients are synthetic, which means computer-made. The data is the Coherent Data Set from MITRE (CC BY 4.0), supplied for Problem 3 of the Dumroo Hackathon 2026.

**Where to look**

| If you want to see | Go to |
|---|---|
| How I read the question | [The question and the answer](#the-question-and-the-answer) |
| How to run it | [Quick start](#quick-start-on-windows) |
| What happened to bad data | [Rejected rows and bad inputs](#rejected-rows-and-bad-inputs) |
| How patients are protected | [Privacy](#privacy) |
| Why you can trust the answer | [Check the answer yourself](#check-the-answer-yourself) |
| What it cannot do | [Known limits](#known-limits) |
| Where AI helped and where it was wrong | [AI use](#ai-use) |

## The question and the answer

> How many patients aged 18 or over when they started metformin, with type 2 diabetes, had at least one HbA1c above 5.7% after their first metformin date?

HbA1c is a blood test that shows average blood sugar over about three months. **66 patients match** when I apply these rules.

| Part | Rule |
|---|---|
| Diabetes | SNOMED code `44054006`, on any date |
| Start | The earliest metformin `START` of the patient. A later start never replaces it |
| Age | 18 or over on that day |
| HbA1c | LOINC code `4548-4`, above 5.7%, so 5.7% itself does not count |
| Time | The test is on a later calendar day than the start. Dates are used as written |

The count describes this data only. It does not show that metformin caused a change.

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

If you have the data as a zip file, unzip it first. Change the path to your download.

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

The first command does all the loading and works on any folder with the same layout. The other two print this.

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

You can also build your own question from a diagnosis, a medicine, an age and a lab result. Use one filter or several. A patient must match all of them.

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

The `verify` command checks only the research question.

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

1. **Load.** Each file is read as text first. If it is unclear where a record ends, the load stops.
2. **Check and normalize.** Dates get one format, drugs get their generic name, and each lab test keeps one unit. A rejected row is saved with a reason code.
3. **Protect.** Patient and visit IDs are replaced, and only approved columns are copied.
4. **Publish.** The new dataset is built next to the old one and tested, then it takes over in one step. If a load fails, the old dataset stays active.
5. **Answer.** Fixed queries count different patients, then the rule for small counts is applied.

[Architecture](docs/architecture.md) has a diagram of each part.

## Rejected rows and bad inputs

Every row in the supplied data has a recorded result.

| Result | Rows |
|---|---:|
| Accepted | 1,847,174 |
| Rejected, globulin and total protein units look wrong | 25,546 |
| Rejected, no safe conversion for the lab unit | 14,670 |
| Rejected, ECG reports and other unreviewed text | 2,148 |
| Rejected, drug code and drug name disagree | 175 |
| Rejected, medicine stops before it starts | 70 |
| Removed, exact copy of an earlier row | 1,249 |

Two tests on the same day with different values both stay. A blank in a required field rejects the row. Other blanks stay blank.

I also gave it bad data and bad questions on purpose.

| What I tried | What it does |
|---|---|
| An HbA1c in `mmol/mol` | Rejects the row, `UNSUPPORTED_UNIT` |
| A date that does not exist | Rejects the row, `INVALID_DATE` |
| A record for an unknown patient | Rejects the row, `UNKNOWN_PATIENT` |
| SQL text or an unknown field in a request | Refuses it with HTTP 422 and does not repeat the input |
| A question that matches fewer than 10 patients | Hides the count |

If a rejected row could change the answer to the research question, the result comes with a warning.

## Privacy

Names, addresses and ID numbers, including patient IDs, are replaced with made-up IDs. Each one is an HMAC-SHA256 value, made with a random 32-byte key that stays on your computer. Birth dates stay in the private dataset, and no answer shows them.

With `--date-shift`, all dates of one patient move by the same secret number of days, from 1 to 180. The second program found the same patients after the shift.

The API accepts a fixed set of filters and has no field for SQL. It listens on `127.0.0.1` only, because it has no login. The query connection is read-only and cannot open other files.

Hiding small counts does not stop every attack. If one question gives 30 patients and a slightly narrower one gives 29, someone has learned something about one person. I explain this and the controls a shared service would need in [the design](docs/technical-design.md#how-two-counts-can-show-one-patient), but I did not build them.

## The second check and the certificate

`verify` runs a separate program that reads the source files again with its own Python code. It finds the patients for the research question itself, then compares them with the published dataset, patient by patient.

| Result | Meaning |
|---|---|
| `PASS` | Both methods found the same patients |
| `REVIEW_REQUIRED` | The same patients, but a rejected record could change the answer |
| `FAIL` | The patients or the shown answer differ |

It refuses source files that did not make the dataset. If the source or the dataset changes during the check, it saves no result.

The **Cohort Correctness Certificate** is my own feature. When you see a number, you cannot tell if anyone checked it, so I added a certificate that says if this exact dataset was checked.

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

## Check the answer yourself

You do not have to trust my second program. These are three ways to test the answer.

**1. Count it without Medsurance.** This query reads the CSV files directly and uses no Medsurance code. It also finds metformin by its name, so it does not depend on my drug list.

```powershell
@'
import sys, duckdb
patients, conditions, medications, observations = (
    f"read_csv('{sys.argv[1]}/{name}.csv', all_varchar=true)"
    for name in ("patients", "conditions", "medications", "observations")
)
print(duckdb.sql(f"""
    WITH first_metformin AS (
        SELECT PATIENT, min(left("START", 10)::DATE) AS day
        FROM {medications} WHERE DESCRIPTION ILIKE '%metformin%' GROUP BY PATIENT
    )
    SELECT count(DISTINCT p.Id) AS patients
    FROM {patients} p
    JOIN first_metformin m ON m.PATIENT = p.Id
    JOIN {conditions} c ON c.PATIENT = p.Id AND c.CODE = '44054006'
    JOIN {observations} o ON o.PATIENT = p.Id AND o.CODE = '4548-4'
    WHERE p.BIRTHDATE::DATE + INTERVAL 18 YEAR <= m.day
      AND left(o.DATE, 10)::DATE > m.day
      AND o.UNITS = '%' AND o.VALUE::DOUBLE > 5.7
""").fetchall()[0][0])
'@ | & $python - $source
```

It prints 66. This short query skips the row checks, so use it only to compare the result.

**2. Read the second program.** [reference.py](src/medsurance/verification/reference.py) uses Python's `csv` module and no SQL. It shares only the reviewed drug and unit lists and one error type with the main program, and a test fails if it starts to share more.

**3. Try to fool it.** The tests put wrong rules into the main query and expect `verify` to report `FAIL`. They also build two groups with the same count but different patients, and that must fail too.

```powershell
& $python -m pip install -e ".[dev]"
& $python -m pytest -q tests/test_verification.py
```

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

The 470 tests use made-up patients only.

| Area | What the tests try |
|---|---|
| Bad inputs | Wrong units, impossible dates, unknown patients, broken CSV files and repeated rows |
| Boundaries | The 18th birthday, exactly 5.7%, the same day and the next day, and groups of 9 and 10 |
| Failures | A process killed at five points during publication, a lost key and a changed source |
| Requests | SQL text, unknown fields, large bodies and other host names, sent to a real local server |
| Two methods | 600 random patients with damaged rows, where both methods must agree |

I also put wrong rules into copies of the code to see if a test would fail. [Three such changes to the second program](docs/architecture.md#verification-limits) still pass the tests. The [test plan](docs/test-plan.md) links each risk to its test.

## Known limits

- Medsurance does not remember earlier questions, so two counts can be compared. A shared service would need logins, a query history and limits on similar questions.
- Both programs use the same reviewed lists of drug names and lab units. A mistake in a list would affect both.
- Only the research question has a second check.
- Some valid rows are rejected, because I had no reviewed conversion for their unit. Counts for eGFR, globulin and total protein can be too low. A number written like `6.1E+00` is rejected too.
- A person who can edit the private folder can change the saved check behind the certificate.
- It runs on one computer and was tested with synthetic data only. It is not a medical or legal guarantee of privacy.

If I continue, I would add a query history, more reviewed unit conversions and a web page. None of them exists today.

## AI use

I used Claude and Codex to draft code, tests and documents, and to look for problems in the result. I made the design decisions and approved each stage. The AI got some things wrong. For example, it found metformin by searching the drug text for the word, and I rejected that. Drugs now need a reviewed code or name. The [one-page submission](docs/design-and-ai-log.md) lists more mistakes and what I changed.

## Documents

| Document | Read it for |
|---|---|
| [One-page submission](docs/design-and-ai-log.md) | Design, limits, what I left out, AI log |
| [API and query commands](docs/api.md) | Filters, answers and errors |
| [Architecture](docs/architecture.md) | Diagrams of each part |
| [Technical design](docs/technical-design.md) | Exact rules for dates, drugs, units and privacy |
| [Decisions](docs/ADR.md) and [requirements](docs/PRD.md) | Why it is built this way |
| [Test plan](docs/test-plan.md) and [benchmarks](docs/benchmarks.md) | Evidence |
