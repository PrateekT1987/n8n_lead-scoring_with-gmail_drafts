# Lead Triage Workflow — Specification

## Objective

Turn each website lead into a scored Google Sheets row and a human-reviewed Gmail draft through one importable n8n workflow.

## In scope

- `POST /webhook/lead-intake` accepts a website form submission as JSON.
- An LLM extraction step returns the contact name, company, need, budget, timeline, urgency, fit, and disqualifiers as validated JSON.
- A deterministic rule step scores the lead 0–100 and assigns `Hot`, `Warm`, or `Cold`.
- The lead and its score are saved to a Google Sheet.
- A second LLM step writes a tier-appropriate reply; the workflow creates a Gmail **draft only**.
- The sheet row is updated with draft metadata.
- An invalid submission returns HTTP 400 and never reaches an LLM or Google.
- A local demo graph runs the same pipeline against Ollama, a mock Sheets API, and a mock Gmail API on five sample leads.

## Out of scope

- Sending email, following up, or booking calendar appointments.
- Website form hosting/CSS, CRM sync, enrichment, deduplication beyond `submission_id`, analytics.
- Live credentials or live tenant changes. No client n8n, Google, or LLM credentials were provided; the production graph is import-ready but must be connected to the client's accounts.

## Interface

Request (`application/json`):

```json
{
  "submission_id": "optional-idempotency-key",
  "name": "Maya Chen",
  "email": "maya@example.com",
  "company": "Example Co",
  "phone": "+1 555 0100",
  "budget": "$40,000-$50,000",
  "message": "What they need, timeline, and any budget context."
}
```

Aliases accepted for common form builders: `full_name`, `fullName`, `contact_name`, `company_name`, `organization`, `need`, `project`, `requirements`, `project_details`, `budget_range`, `estimated_budget`, `phone_number`. Any extra form fields are ignored.

Success response (HTTP 200):

```json
{
  "ok": true,
  "lead_id": "lead_...",
  "tier": "Hot",
  "score": 90,
  "score_reasons": [
    "Budget: $45,000 -> 55/55 ($25,000+)",
    "Timeline: 42 days -> 15/25 (31-90 days)",
    "Need fit: high -> 20/20",
    "Hot gate met: score 90 >= 70, budget >= $10,000, timeline <= 90 days, fit high"
  ],
  "lead": {
    "name": "Maya Chen",
    "company": "Northstar Retail Group",
    "email": "maya.chen@northstarretail.example",
    "need": "...",
    "budget_usd": 45000,
    "timeline_days": 42,
    "need_fit": "high"
  },
  "draft": { "id": "draft_0001", "subject": "..." },
  "sheet": { "sheet": "Leads", "row": 2, "updated_range": "Leads!A2:X2" },
  "human_review_required": true,
  "next_step": "Open Gmail > Drafts, review the reply, then send it manually."
}
```

`sheet.row` and `sheet.updated_range` are filled by the local mock; against real Google Sheets the `appendOrUpdate` node returns the input item, so those two fields are `null` (use `lead_id` to find the row).

Validation failure (HTTP 400): `{"ok": false, "error": "..."}`.

Identity: `lead_id` is the submitted `submission_id` when provided, otherwise a generated `lead_...` ID. The sheet upserts on `lead_id`. Cross-channel dedupe (for example, suppressing a second draft after a webhook retry) is not in v1 and is listed as a next step.

## Data

- Google Sheet tab `Leads`; columns are listed in `config/sheet-columns.json`. The first row is a header row.
- Tier rules are in `docs/scoring-rules.md` and mirrored in the `Score Lead (Rules)` Code node.
- Brand/sender values are in the `Build Draft Request` Code node, clearly marked `EDIT BEFORE GOING LIVE`.

## Boundaries

- Never call Gmail `send`; only `draft.create`.
- Never put API keys in workflow JSON; use n8n credentials. Demo uses a local mock with no credentials.
- Never trust LLM output directly: parse JSON, validate enum/type/range, and apply scoring in code.
- Treat lead message text as untrusted data; prompts explicitly ignore instructions inside it.

## Success criteria

1. `workflows/lead-triage-production.json` imports into n8n 2.x and contains the webhook → extract → score → sheet → draft → sheet update → response path.
2. `workflows/lead-triage-demo.json` executes end to end in local n8n on the five payloads in `samples/leads.json`.
3. Demo results show 5 sheet rows, 5 draft objects, 0 sends, expected tiers `Hot, Hot, Warm, Warm, Cold`, and valid email-shaped recipients/subjects/bodies.
4. Invalid payload returns 400 with zero LLM/Google calls and no sheet row or draft.
5. Evidence is saved in `evidence/` with reproducible commands in `README.md`.
