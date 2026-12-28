# Medsurance · Problem 3

## Summary

Medsurance counts the patients who match a study question and never shows who they are. For the official question the answer is **66 patients**. A second program reads the raw files its own way and finds the same 66 people.

**Design.** One Python command loads the four CSV files into DuckDB. It checks every row, uses one date format, generic drug names and one unit for each lab test, then replaces names, addresses and ID numbers with stable made-up IDs. The new dataset goes live only after its checks pass. Counts come from the command line or a local REST API, and any count below 10 is hidden.

**What happened to the rows.** Of 1,891,032 rows, 1,847,174 were accepted, 42,609 rejected and 1,249 removed as exact repeats. Each one that did not make it has a reason code. A blank optional field stays blank. A blank or impossible value in a field the count needs rejects the row.

**Bad inputs.** I tried a lab result in the wrong unit, an impossible date, a record for an unknown patient, and questions built to break the API or single someone out. Bad rows are rejected with a reason and flagged if they could change the answer. Bad questions get a clear error, and small groups get no number.

**My own feature.** A judge sees a number and cannot tell if anyone checked it. That gave me the idea for the Cohort Correctness Certificate. It says if this exact dataset was checked by the second program, and it goes out of date when the data changes. I also built date shifting, and the answer stays 66.

**Limits.** Two allowed counts can differ by one person and reveal them. A shared service would need logins, a query history, a check for overlapping questions and rounded counts. I wrote this up but did not build it. The two programs share the same reviewed drug and unit lists, so a wrong entry would affect both. Three wrong rules that I planted in the second program still pass the tests.

**Left out.** There is no web page, login or public hosting. I spent the 24 hours on a correct count and on privacy, which matter more here. I rejected 25,546 globulin and total protein rows because their units look mislabeled and I could not prove the right one. I also rejected 14,640 kidney results (eGFR) in `mL/min`, because the data has no body size to convert them. Counts on these three tests can be too low. None of them is part of the question.

**AI log.** I used Claude and Codex to draft code, tests and documents, and to attack the result. I made the design decisions and approved each stage.

| What AI got wrong | What I changed or rejected |
|---|---|
| Found metformin by searching for the word in the drug text | Rejected. Names now come from a reviewed code or an exact reviewed text |
| Treated two enzyme units, `[iU]/L` and `U/L`, as equal | Rejected. There is no proven conversion, so 30 rows are rejected |
| Said the loader had no open problems | A harder review found rows lost without a message. The loader now accounts for every record |
| No test failed when the lab was compared with the latest metformin start | Added a patient with a lab result between two starts |
| The second program could save `PASS` for a dataset replaced during the check | It now stops and saves nothing, with a test |

[Setup](../README.md) · [Design and limits](architecture.md)
