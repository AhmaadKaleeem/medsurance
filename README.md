<div align="center">

<h1>Medsurance</h1>

<h3>Count the patients who match a study question,<br>without showing who they are.</h3>

<a href="#how-it-works">How it works</a> &nbsp;•&nbsp; <a href="#quick-start">Quick start</a> &nbsp;•&nbsp; <a href="#documentation">Documentation</a>

</div>

<br>

Medical researchers often need to know how many patients fit a study. The answer sits in large, messy files next to names, addresses and ID numbers.

Medsurance keeps that work on one computer. You point it at a folder of data files. It loads them and records every row it could not read. The finished version will answer the study question with a count, and hide any count below 10.

## How it works

```mermaid
flowchart LR
    A[Load] --> B[Check] --> C[Protect] --> D[Publish] --> E[Answer]
    classDef ready fill:#1f6feb,stroke:#1f6feb,color:#ffffff
    classDef next fill:#eaeef2,stroke:#8c959f,color:#24292f
    class A ready
    class B,C,D,E next
```

| Stage | What it does | Status |
|:---|:---|:---:|
| **Load** | Reads four data files and records every broken row | Ready |
| **Check** | Removes repeated rows and rejects impossible ones, with a reason | In review |
| **Protect** | Replaces names, addresses and ID numbers with made up IDs | Planned |
| **Publish** | Switches to new data only when every check passes | Planned |
| **Answer** | Returns a count, or hides it when fewer than 10 patients match | Planned |

## Quick start

You need Windows, Git and Python 3.12.4 or a later 3.12 version. Run these in PowerShell.

```powershell
git clone https://github.com/AhmaadKaleeem/medsurance.git
cd medsurance
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

Load a folder that holds `patients.csv`, `conditions.csv`, `medications.csv` and `observations.csv`. Keep the workspace outside that folder.

```powershell
.\.venv\Scripts\python.exe -m medsurance ingest --source "D:\data\clinical" --workspace "D:\private\medsurance"
```

Use synthetic data only. Do not use Medsurance with real patient data.

## Documentation

[Product requirements](docs/PRD.md) &nbsp;•&nbsp; [Decision log](docs/ADR.md) &nbsp;•&nbsp; [Technical design](docs/technical-design.md) &nbsp;•&nbsp; [Test plan](docs/test-plan.md)

<br>

<div align="center">

Built by **Ahmad Kaleem Bhatti** for Dumroo Hackathon 2026, Problem 3

</div>
