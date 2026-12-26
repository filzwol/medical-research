# Findings format

One JSON list per worker, saved in the run directory. One object per paper and sub-claim:

```json
[
  {
    "claim": "A",
    "pmid": "35984306",
    "design": "meta-analysis of 8 RCTs",
    "tested_on": "human",
    "n": "",
    "direction": "supports",
    "result": "SMD 0.29 (95% CI 0.04-0.53)",
    "meaning": "small average improvement",
    "quote": "creatine supplementation improved measures of memory compared with placebo",
    "read": "abstract",
    "concerns": "results differ a lot between studies; effect absent in young adults"
  }
]
```

- `claim`: letter of the sub-claim.
- `tested_on`: `human`, `animal`, `cells` or `mixed`. The script's label comes from indexing; correct it from the text, especially `not-indexed`.
- `n`: participants, as a figure printed in the paper. Leave empty if not stated. Don't add groups up yourself, because the checker would reject it.
- `direction`: `supports`, `contradicts`, `no effect` or `mixed`. "No effect" means the study looked and found none; too small to tell is `mixed`.
- `result`: numbers exactly as printed. Put calculations and interpretation in `meaning`.
- `quote`: one unbroken passage copied word for word, without "...", that carries the finding.
- `read`: `abstract` or `full` (you opened the relevant full-text sections).
- `concerns`: what a careful reader should know, or an empty string.
