# Writing guide

Use this guide for the README, the docs, the demo, the one-page write-up and all text in the product.

**Goal.** A person with no technical background understands the first screen. A researcher or an engineer finds the exact rule below it.

## The two readers

| Reader | Asks | Give them |
|---|---|---|
| Non-technical (judge, manager, patient advocate) | What is this? Why does it matter? Is it safe? | The answer first, everyday words, one example |
| Technical (researcher, data analyst, engineer) | How did you define it? What did you remove? Can I repeat it? | Exact codes, rules, counts, limits, commands |

Write one document for both. Do not write a separate simple version, because two versions stop matching.

## The three layers

Put these layers in this order in each doc.

1. **In plain words.** Two to five sentences. Say what the page is about and why it matters. Use no code and no acronym.
2. **How it works.** Steps, a table or one example.
3. **Exact detail.** Codes, formulas, commands, limits and test names.

A reader can stop after any layer and still have a true picture. The plain layer must not hide a limit that changes the meaning.

## Rules for words

- Use sentences of 20 words or fewer. Split any sentence over 25 words.
- Put the main point in the first sentence.
- Explain a technical term the first time you use it. Example, "HbA1c, a blood test that shows average blood sugar over about three months".
- Keep the exact term after you explain it. Researchers search for it.
- Use one name for one thing. Do not change "patient" to "subject" or "record".
- Use the active voice, as in "Medsurance rejects the row".

| Technical term | Plain words for the first use |
|---|---|
| Cohort | A group of patients who match the same rules |
| Ingest | Load and check the data files |
| Normalize | Write the same thing in the same way each time |
| Pseudonym, alias | A made-up ID that replaces the real one |
| Suppress | Hide a result because the group is too small |
| Orphan record | A record whose patient is not in the patient file |
| Snapshot | One complete, checked version of the data |
| SNOMED, LOINC | Standard code lists for diagnoses and lab tests |

## Rules for numbers

- Give the number, its unit and what it counts, as in "1,249 repeated observation rows".
- Give the total next to a part, as in "1,249 of 1,480,409 rows".
- Prefer "1 in 4" to "25%" when you explain a chance to a general reader.
- Write the exact boundary, as in "above 5.7%, so 5.7% does not count".
- Never show or hint at a patient count below 10. Do not give a total and a part that reveal it.
- Give no number that a command did not produce.

## What a researcher needs

State these for each result.

- The question, as one sentence.
- The codes and the rule for each condition.
- The order of the rules, such as "find the first metformin date, then check the age".
- The rows removed, with the reason and the number.
- The checks that ran, and the checks that did not run.
- The limits, and what the result does not prove. A count does not show that a drug caused a change.
- A source link for each outside fact.

## Honest claims

- Separate "works today" from "planned". Use the present tense only for code that runs.
- Do not write "secure", "anonymous", "compliant", "accurate" or "trusted" alone. State the rule or the test instead.
- Say that the data is synthetic, which means computer-made. Say that no real patients are in it.
- Remove empty words such as seamless, robust, powerful, revolutionary, cutting-edge.

## Example

**Avoid.** "Medsurance leverages robust HMAC pseudonymization to deliver seamless, privacy-preserving cohort analytics."

**Plain layer.** "Medsurance replaces each patient's ID with a made-up one. The same patient always gets the same made-up ID, so their records still match."

**Exact layer.** "The alias is HMAC-SHA256 over the ID type and the ID, with a random 32-byte key. The key stays outside the repository."

## Check before you share

1. Read only the plain layer. Can you say what it does and why it matters?
2. Ask one non-technical person to explain it back to you. Fix each part they get wrong.
3. Ask one technical person to find the rule for one edge case.
4. Run each command in the text.
5. Search for terms with no explanation and for claims with no evidence.

## Sources

- [Plain language for experts, Nielsen Norman Group](https://www.nngroup.com/articles/plain-language-experts/). Highly educated readers also want short, scannable text.
- [Writing for domain experts, Nielsen Norman Group](https://www.nngroup.com/articles/writing-domain-experts/). Experts want facts, original sources and dates.
- [Clear language, GOV.UK](https://guidance.publishing.service.gov.uk/writing-to-gov-uk-standards/writing-guidelines/clear-language/). Explain specialist terms at first use and split sentences over 25 words.
- [CDC Clear Communication Index](https://www.cdc.gov/ccindex/tool/page-20.html). "1 in 4" is easier to understand than "25%".
- [RECORD statement](https://pubmed.ncbi.nlm.nih.gov/26440803/). The reporting checklist for studies that use routine health data. Read the checklist before you claim to follow it.

The three layers, the word table and the honest-claims rules are our own choices for this project.
