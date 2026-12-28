# API and query commands

## In plain words

You ask how many patients match a set of rules, such as a diagnosis, a drug and a lab result. Medsurance answers with a count. If fewer than 10 patients match, it says only that the count is hidden.

It never shows a patient, a record or a file. The `verify` command checks the official question with a second, separate method. Other questions have no such check.

## Start

```powershell
$source = '..\coherent-clinical-data-csv'
$workspace = '..\medsurance-workspace'
.\.venv\Scripts\python.exe -m medsurance query --workspace $workspace --preset metformin-hba1c
.\.venv\Scripts\python.exe -m medsurance serve --workspace $workspace --port 8000
```

Use `http://127.0.0.1:8000`, not `http://localhost:8000`. The API listens only on `127.0.0.1`, which is this computer. Some programs try another address first for `localhost`. One Python request that did this took about 2 seconds longer. It has no login. The address is fixed, so there is no `--host` option.

### Check the official answer

```powershell
.\.venv\Scripts\python.exe -m medsurance verify --source $source --workspace $workspace
```

This command needs the source files and the key, so it is for the person who loads the data. The API has no such address. It never prints a count.

| Result | Meaning | Exit code |
|---|---|---:|
| `PASS` | Both methods found the same patients, and no rejected record leaves a doubt | 0 |
| `REVIEW_REQUIRED` | Both methods found the same patients, but a rejected record could change the answer | 1 |
| `FAIL` | The membership or release comparison failed. Investigate before using the answer | 1 |

The command stops if the source files are not the files that made the dataset. Load an older dataset again before you check it.

### Get a certificate

```powershell
.\.venv\Scripts\python.exe -m medsurance query --workspace $workspace --preset metformin-hba1c --certificate
```

This prints one line of JSON with the answer and the state of its check. A hidden answer has no `count` field.

| `verification_status` | Meaning |
|---|---|
| `PASS`, `REVIEW_REQUIRED`, `FAIL` | The result of the last `verify` for this dataset |
| `UNVERIFIED` | Nobody checked this dataset, or the question is not the official one |
| `STALE` | The saved check is damaged or belongs to another dataset, rule version, date shift or source |

The output holds hashes of the source files, so do not share it as it is. The API has no such address. The exit code is 0 for every status, so read the field.

### Ask other questions

The command line takes the same filters as the API. List the allowed medications, lab codes and units first. This command needs no dataset.

```powershell
.\.venv\Scripts\python.exe -m medsurance catalog
```

```powershell
.\.venv\Scripts\python.exe -m medsurance query --workspace $workspace --medication metformin --minimum-age 18 --lab-code 4548-4 --lab-operator gt --lab-value 5.7 --lab-unit "%" --lab-timing after_first_medication
```

It ends with exit code 0 for a count or a hidden count. It ends with 1 for a refused query and 2 for a wrong option.

## Endpoints

| Method and path | Answer |
|---|---|
| `GET /health` | 200 if there is a dataset, 503 if not |
| `GET /api/v1/catalog` | The reviewed drugs, lab tests, units and operators, without counts |
| `GET /api/v1/datasets/status` | Dataset ID, data quality, rule version, creation time and if dates are shifted |
| `GET /api/v1/cohorts/presets/metformin-hba1c` | The official research question |
| `POST /api/v1/cohorts/query` | Any allowed set of filters |

The full schema is at `/openapi.json`. The `/docs` page is off, because it loads scripts from the internet.

## Ask a question

Send `Content-Type: application/json`. This is the official question.

```json
{
  "diagnosis_code": "44054006",
  "medication": "metformin",
  "minimum_age_at_first_medication": 18,
  "lab": {"code": "4548-4", "operator": "gt", "value": 5.7, "unit": "%"},
  "lab_timing": "after_first_medication"
}
```

| Field | Rule |
|---|---|
| `diagnosis_code` | SNOMED code, 1 to 18 digits. The diagnosis can have any date |
| `medication` | One ingredient from the catalog. A drug with several ingredients also matches |
| `minimum_age_at_first_medication` | Whole number, 0 to 122. It needs `medication` |
| `lab.code`, `lab.unit` | A test and its unit from the catalog |
| `lab.operator` | `gt`, `gte`, `eq`, `lt` or `lte` |
| `lab.value` | Decimal, as a number or a string, with 18 digits before the point and 20 after it. It is never rounded |
| `lab_timing` | `any_date` (default) or `after_first_medication`. The second needs `medication` and `lab` |

- Give at least one of `diagnosis_code`, `medication` and `lab`. A patient must match all given filters.
- An unknown field is refused. There is no field for SQL, a table or a path.
- A field that is there twice is refused, also inside `lab`.
- **Send `lab.value` as a string if your program cannot keep an exact decimal.** JavaScript turns `5.70000000000000000001` into `5.7` before it sends the number. The API cannot see that. `"5.70000000000000000001"` in quotes stays exact.
- On the command line, `--minimum-age` takes digits only. `1_8` and `+18` are refused. If you give one option twice, the last one counts.
- There is no reviewed list of all diagnoses. An unknown code gives the same hidden answer as a rare one.

## Answers

The count here is made up.

```json
{"status": "released", "count": 120, "snapshot_id": "run-a1b2c3d4", "data_quality": "NO_REVIEW_FLAGS"}
```

```json
{"status": "suppressed", "count": null, "reason": "minimum_cohort_size", "snapshot_id": "run-a1b2c3d4", "data_quality": "NO_REVIEW_FLAGS"}
```

For one dataset, the second answer is the same for every count from 0 to 9. Its status is also 200.

| Field | Meaning |
|---|---|
| `snapshot_id` | The dataset behind the count. It is a random name and holds no path or patient detail. Each ingestion makes a new one |
| `data_quality` | `REVIEW_REQUIRED` or `NO_REVIEW_FLAGS`. It is the same for every question about one dataset |

- `REVIEW_REQUIRED` means that a rejected or unreadable record could change the answer to the **official** question. The answer does not say how many records, or which ones. The person who ran the ingestion can see the reasons.
- A rejected record with a missing, damaged or unreviewed code also gives `REVIEW_REQUIRED`, because it could belong to the official question. The code is never corrected.
- A dataset from before this field also gives `REVIEW_REQUIRED`, because nobody saved its state. Run the ingestion again to get its real state.
- `NO_REVIEW_FLAGS` does not prove that the data is correct. It also says nothing about a rejected record of another drug, diagnosis or lab test.

An error has a fixed text and never repeats the input.

```json
{"error": {"code": "UNSUPPORTED_UNIT", "message": "The unit does not match the lab test. Check the catalog."}}
```

| Status | Meaning |
|---|---|
| 400 | The request cannot be read, or the host name is not `127.0.0.1` or `localhost` |
| 404, 405 | Wrong address or method |
| 413 | The body is over 4,096 bytes |
| 422 | The query is not allowed |
| 500 | An internal failure, without details |
| 503 | No dataset, a long publication, or too many open connections |

The connection limit is set to 16. In our test with Uvicorn 0.58.0, 15 connections worked and the 16th got 503. An idle connection also counts. Another version can count differently, so do not depend on the exact number.

The web framework sends a refused host name, the connection limit and most 413 answers as plain text, not JSON. If a body that is too large has no `Content-Length`, the 413 answer is JSON with the code `BODY_TOO_LARGE`.

## Limits

- **Counts can be compared.** Two allowed counts can show one patient, and then the diagnosis of that patient. Hiding small counts does not stop this. See the example in [technical design](technical-design.md#how-two-counts-can-show-one-patient).
- Each program and user on this computer can call the API. Do not open it to a network.
- Use synthetic data only.
