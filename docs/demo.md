# Two-minute demo

## In plain words

Show the official answer, the independent check, and how the API reacts to bad questions. Keep the source files and private audit off screen.

## Before recording

Use the [README commands](../README.md#quick-start-on-windows) to install, ingest with `--date-shift`, and run `verify`. Keep the verified workspace active. Open a second terminal for API calls. Setup is outside the two-minute recording.

| Time | Show | Expected result |
|---|---|---|
| 0 to 20 s | Name the four files and show the aggregate ingestion summary | Accepted, rejected, and duplicate records with reason codes |
| 20 to 45 s | Run the official query and show the earlier verifier output | `Patients who match: 66`, `PASS`, and membership `MATCH` |
| 45 to 65 s | Request the official REST preset | HTTP 200, released count `66` |
| 65 to 105 s | Send three bad requests and one rare diagnosis | Three HTTP 422 errors, then a suppressed count |
| 105 to 120 s | Display selected certificate fields | `PASS`, `MATCH`, shifted membership `MATCH`. Explain the saved audit scope |

## Commands

```powershell
& $python -m medsurance query --workspace $workspace --preset metformin-hba1c
& $python -m medsurance query --workspace $workspace --preset metformin-hba1c --certificate |
    ConvertFrom-Json |
    Select-Object count, verification_status, membership, date_shift_membership
& $python -m medsurance serve --workspace $workspace --port 8000
```

Run these in the second terminal. They work in Windows PowerShell 5.1, which is part of Windows.

```powershell
$base = 'http://127.0.0.1:8000'
Invoke-RestMethod "$base/api/v1/cohorts/presets/metformin-hba1c" |
    Select-Object status, count, data_quality

$queries = @(
    '{"lab":{"code":"4548-4","operator":"gt","value":"5.7","unit":"mmol/mol"}}'
    '{"diagnosis_code":"44054006","minimum_age_at_first_medication":18}'
    '{"diagnosis_code":"44054006","unexpected":true}'
    '{"diagnosis_code":"999999999"}'
)
$queries | ForEach-Object {
    $_ | curl.exe -s -w ' %{http_code}\n' -H 'Content-Type: application/json' --data-binary '@-' "$base/api/v1/cohorts/query"
}
```

```text
{"error":{"code":"UNSUPPORTED_UNIT","message":"The unit does not match the lab test. Check the catalog."}} 422
{"error":{"code":"AGE_NEEDS_MEDICATION","message":"The minimum age applies to the first medication, so it needs a medication filter."}} 422
{"error":{"code":"INVALID_QUERY","message":"A filter is missing, repeated, unknown or has the wrong type."}} 422
{"snapshot_id":"run-a1b2c3d4","data_quality":"NO_REVIEW_FLAGS","status":"suppressed","count":null,"reason":"minimum_cohort_size"} 200
```
