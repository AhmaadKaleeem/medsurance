# Medsurance

**Count the patients who match a study question, without showing who they are.**

Medical researchers often start with one question: how many patients fit our study? The answer sits in large, messy files that also hold names, addresses and ID numbers.

Medsurance is being built to answer that question on one computer. It will load the files, record every row it removes, and return only a count. If fewer than 10 patients match, it will hide the count, because a small group can point to one person.

> **Status: early build.** Today you can load a data folder and see how many rows were read. Checks, privacy and queries are planned, and the sections below mark them as planned.

The data is synthetic, which means computer-made. It contains no real patients. Do not use Medsurance with real patient data.

## The question it must answer

> How many adults with type 2 diabetes had a high blood sugar test after they first started metformin?

Metformin is a common diabetes drug. HbA1c is a blood test that shows average blood sugar over about three months.

| Rule | In plain words | Exact definition |
|---|---|---|
| Diagnosis | The patient has type 2 diabetes | SNOMED `44054006`, on any date |
| First drug date | The first time they started metformin | Earliest `START` of any metformin row |
| Age | They were an adult on that day | 18 or over on the first metformin date |
| Lab test | A later test was high | LOINC `4548-4`, above 5.7%, on a later calendar day |

SNOMED and LOINC are standard code lists for diagnoses and lab tests. A result of exactly 5.7% does not count. A test on the same day as the first metformin date does not count.

The answer is a count. It does not show that metformin caused any change.

## How it will work

Step 1 works today. Steps 2 to 5 are planned.

1. **Load.** Read four files: patients, conditions, medications and observations.
2. **Check.** Remove repeated rows and reject impossible ones. Record a reason for each.
3. **Protect.** Replace names, addresses and ID numbers with made-up IDs.
4. **Publish.** Switch to the new data only if every check passes. If not, keep the last good version.
5. **Answer.** Return the count, or hide it when fewer than 10 patients match.

## What it will not do

- It will not show a single patient's record.
- It will not guess a drug ingredient or a unit conversion.
- It will not stop every privacy risk. Someone could compare several answers to learn about one person. The [design](docs/ADR.md) covers this risk.
- It does not claim to meet HIPAA, GDPR or any other health privacy law.

## Try what works today

You need Windows and Python 3.12. Open PowerShell in the project folder.

```powershell
py -3.12 -m venv .venv
```

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

```powershell
.\.venv\Scripts\python.exe -m medsurance --version
```

This prints `medsurance 0.1.0`. Then run the test:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

This ends with `20 passed`. The tests check that the package starts and that loading works. They do not check any medical result.

Keep the data files outside this folder. Never commit them.

### Load a data folder

```powershell
.\.venv\Scripts\python.exe -m medsurance ingest --source "D:\data\clinical-csv" --workspace "D:\private\medsurance"
```

`--source` is the folder that holds `patients.csv`, `conditions.csv`, `medications.csv` and `observations.csv`. `--workspace` is a private folder for the run. It must be outside the source folder.

The command prints the number of rows that loaded and failed in each file. It never prints a row.

- **A row has too many columns, too few columns, or unreadable characters.** The command skips the row and records where it starts, in bytes, in `audits/` in the workspace. The record holds no value from the row.
- **A file or column is missing, a column is repeated or unexpected, or a quotation mark is never closed.** The command stops with an error code.

For now, the command deletes the loaded copy when it ends. The next build stage will check the rows before that point.

## Read more

Each planning document starts with a summary in plain words.

| You want to know | Read |
|---|---|
| What we are building, and for whom | [Product requirements](docs/PRD.md) |
| Why we chose this design | [Decision log](docs/ADR.md) |
| How each part works | [Technical design](docs/technical-design.md) |
| How we will prove it works | [Test plan](docs/test-plan.md) |
| How we write | [Writing guide](docs/WRITING.md) |

Built by Ahmad Kaleem Bhatti for Dumroo Hackathon 2026, Problem 3.
