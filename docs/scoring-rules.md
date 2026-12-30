# Lead scoring rules (v1 defaults)

> **These are documented starter rules, not the client's rules.** The brief said the final scoring rules would be supplied separately. Replace the `RULES` object at the top of the **Score Lead (Rules)** Code node (and this document) with the client's rules. Nothing else in the workflow needs to change.

Scoring is **deterministic**: the LLM only extracts facts and classifies fit; all arithmetic and the final tier are calculated in code.

## 1. Points (0–100)

| Component | Max | Rule | Points |
|---|---|---|---|
| Budget | 55 | Budget ≥ $25,000 | 55 |
| | | $10,000–$24,999 | 40 |
| | | $5,000–$9,999 | 25 |
| | | $1–$4,999 | 10 |
| | | Unknown / not stated | 0 |
| Timeline | 25 | ≤ 30 days from submission | 25 |
| | | 31–90 days | 15 |
| | | > 90 days | 5 |
| | | No timeline, urgency `high` | 20 |
| | | No timeline, urgency `medium` | 12 |
| | | No timeline, urgency `low` | 5 |
| | | Unknown | 0 |
| Need fit | 20 | High: clear, specific project that matches our services | 20 |
| | | Medium: plausible fit, scope still vague | 12 |
| | | Low: not our work / research / solicitation / spam | 4 |

Budget is the total USD-equivalent the lead states for the project. If a range is given, extraction uses the **lower bound** (conservative). If no currency is stated, USD is assumed.

## 2. Tier rules

1. **Hard disqualifier** (`student_or_research`, `job_seeker`, `vendor_pitch`, `spam`) → **Cold**, regardless of score. The score is still recorded for transparency.
2. **Hot** requires **all** of:
   - total score ≥ 70
   - budget ≥ $10,000
   - timeline ≤ 90 days (must be stated and parsed)
   - need fit is `high` or `medium`
3. **Warm**: not Hot and total score ≥ 40.
4. **Cold**: everything else, including unknown budget with a low total.

Consequences worth knowing:

- A strong lead with no stated budget can reach Warm but never Hot; a person confirms budget on the first call.
- A large budget with no timeline or a timeline over 90 days lands in Warm, not Hot.
- A small budget (< $10k) can reach Warm at most.

## 3. Worked examples (the five demo leads)

| Lead | Budget pts | Timeline pts | Fit pts | Total | Tier | Why |
|---|---:|---:|---:|---:|---|---|
| Maya Chen — Northstar Retail Group | 55 ($45k) | 15 (6 weeks) | 20 | **90** | **Hot** | Meets every Hot gate |
| Daniel Okafor — Lumen & Ledger | 55 ($30k) | 25 (3 weeks) | 20 | **100** | **Hot** | Meets every Hot gate |
| Priya Raman — Cedar & Sage Interiors | 40 ($12k) | 5 (around May, >90 days) | 20 | **65** | **Warm** | Timeline pushes below Hot threshold |
| Tom Becker — Becker Home Services | 25 ($6k) | 15 (end of February, ≤90 days) | 20 | **60** | **Warm** | Budget below the $10k Hot gate |
| Aisha Khan — State University | 0 (none) | 0 (none) | 4 (research request) | **4** | **Cold** | Disqualified research request |

## 4. Changing the rules

Edit the `RULES` constant in the **Score Lead (Rules)** node:

```js
const RULES = {
  budgetBands: [
    { min: 25000, points: 55, label: '$25,000+' },
    // ...
  ],
  timelineBands: [
    { maxDays: 30, points: 25, label: 'Within 30 days' },
    // ...
  ],
  urgencyFallback: { high: 20, medium: 12, low: 5, unknown: 0 },
  fitPoints: { high: 20, medium: 12, low: 4 },
  hot: { minScore: 70, minBudget: 10000, maxTimelineDays: 90, allowedFit: ['high', 'medium'] },
  warmMinScore: 40,
  hardDisqualifiers: ['student_or_research', 'job_seeker', 'vendor_pitch', 'spam'],
};
```

If the client's rules need a new extracted fact (for example, "decision-maker"), add it to the extraction schema/prompt in **Build Extraction Request**, validate it in **Parse & Validate Extraction**, and reference it in `Score Lead (Rules)`.
