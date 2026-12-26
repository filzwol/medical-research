# medical-research

A Claude Code skill that checks whether a health claim is true, using published research only.

## Use

Open Claude Code in this folder and ask normally, in any language:

- `Does creatine improve memory?`
- `Czy to prawda, że witamina C zapobiega przeziębieniom?`
- `/evidence-check full <claim>` for an in-depth check, or `quick` for a fast one

Without `quick` or `full`, the skill picks the depth itself and tells you why. The answer comes in the language of your question. Papers are always searched in English.

Claude Code asks for permission the first time the skill runs. It needs Python 3 and nothing else.

## Verdicts

Confirmed, partly true, unproven, plausible but untested, no evidence found, or contradicted. Each comes with a separate certainty rating. Animal and cell studies alone never count as confirmation.

## How it works

| Step | Who | Model |
|---|---|---|
| Split the claim, first search, final verdict and report | main session | the one you are using |
| Reviews and trials in people | `evidence-human` | Sonnet |
| Null results, criticism, retractions, unreported trials | `evidence-sceptic` | Sonnet |
| Animal, cell and mechanism studies, only when needed | `evidence-preclinical` | Haiku |
| Do the papers really say that? | `evidence-verifier` | Sonnet |
| Search, retraction check, quote and number check | `evidence.py` | none |

A quick check uses only the main session and the script. To change a model, edit the `model:` line in `.claude/agents/`.

## Limits

- Many papers are free only as abstracts. The report marks these and tells you what to look for in the full paper. You can give Claude the PDF to continue.
- Sources are PubMed through Europe PMC, PubMed Central, ClinicalTrials.gov and OpenAlex. Preprints, news and blogs are not used.
- It summarises research. It does not replace a doctor's advice about your own case.

## Network

In a restricted environment, allow `www.ebi.ac.uk`, `eutils.ncbi.nlm.nih.gov`, `clinicaltrials.gov` and `api.openalex.org`.

## Files

- `.claude/skills/evidence-check/`: the skill, its script, tests and example claims (`evals/`)
- `.claude/agents/`: the four subagents
- `.evidence/`: downloaded papers and findings (not committed)

Run the script's tests with `python3 -m unittest discover -s .claude/skills/evidence-check/scripts`.
