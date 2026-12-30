# Connecting the production workflow to your n8n and Google accounts

This guide takes `workflows/lead-triage-production.json` from an import-ready file to a live webhook in **your** n8n instance. It has not been run against live Google/OpenAI accounts from this workspace because no client credentials or account access were provided; the local demo uses mock Google endpoints instead (see the README).

## 0. What you need

- An n8n instance you own (tested against n8n **2.50.22**).
- A Google account that owns (or can edit) the target Google Sheet and the Gmail inbox that should hold drafts.
- An OpenAI API key, or any OpenAI-compatible chat-completions endpoint that supports `response_format: {"type": "json_object"}`.
- The final scoring rules from the client. The workflow ships with **starter defaults** until they are supplied (see [scoring-rules.md](scoring-rules.md)).

## 1. Import the workflow

1. Download [workflows/lead-triage-production.json](../workflows/lead-triage-production.json).
2. In n8n: **Workflows → Create Workflow → … (menu) → Import from File**, and choose the JSON file.
3. Open the imported workflow, named **Lead Triage — Score, Sheet & Gmail Draft**.

n8n shows red credential warnings on the OpenAI HTTP nodes, Google Sheets nodes, and Gmail node. That is expected: the workflow JSON deliberately contains no credential IDs or secrets. You will attach them in the next steps.

## 2. Prepare the Google Sheet

1. Create a spreadsheet (or pick an existing one) with a tab named exactly **`Leads`**.
2. Paste this header row into `Leads!A1`, one column per cell, in this exact order:

```
received_at  lead_id  tier  score  name  email  company  phone  need  budget_raw  budget_amount_usd  timeline_raw  timeline_days  urgency  need_fit  score_reasons  signals  missing_info  source  disqualifier  draft_status  draft_id  draft_subject  draft_created_at
```

The same list is in [config/sheet-columns.json](../config/sheet-columns.json). `Score Lead (Rules)` uses the same 24 columns to build each row; if you add or rename a column, update **both** the sheet and `SHEET_COLUMNS` in that Code node.

> **Do not rename `lead_id`.** Both Google Sheets nodes use `appendOrUpdate` with `lead_id` as the matching column, so the first write inserts the lead and the second write merges the draft metadata into the same row.

## 3. Connect credentials in n8n

Create/select credentials from the credential dropdown on each node. Nothing needs to be pasted into the workflow.

| Node(s) | Credential type in n8n | Notes |
|---|---|---|
| **Extract Lead (LLM)**, **Draft Reply (LLM)** | **Bearer Auth** (`httpBearerAuth`) | Paste your OpenAI (or compatible) API key as the token. |
| **Save Lead to Google Sheet**, **Update Sheet with Draft** | **Google Sheets OAuth2 API** | Follow n8n's OAuth flow and enable the Google Sheets API in the Google Cloud project behind the credential. |
| **Create Gmail Draft (not sent)** | **Gmail OAuth2 API** | Follow n8n's OAuth flow and enable the Gmail API. This node performs `draft.create` only; it never sends. |

After attaching credentials:

1. Open **Save Lead to Google Sheet** and select your spreadsheet in **Document** (choose *From list*). Confirm **Sheet** resolves to `Leads`, **Mapping Column Mode** is *Map Automatically* (`autoMapInputData`), the matching column is `lead_id`, and **Handling Extra Data** is *Ignore*.
2. Open **Update Sheet with Draft** and do the same.
3. Open **Create Gmail Draft (not sent)** and select the Gmail credential. The recipient comes from `{{ $json.to }}` in **Options → To Email**; subject and body come from the parsed draft.

The two LLM nodes call `https://api.openai.com/v1/chat/completions` with model `gpt-4.1-mini`. To use a different OpenAI-compatible provider, change the URL in both HTTP Request nodes and update `MODEL` at the top of `workflows/src/build_extraction_request.js` and `workflows/src/build_draft_request.js` (or edit the **Build Extraction Request** / **Build Draft Request** Code nodes directly).

## 4. Set your brand, service focus, and scoring rules

All business-specific settings live at the top of three Code nodes:

- **Build Draft Request** → `BRAND`: `sender_name`, `sender_title`, `company_name`, optional `booking_link`. The demo values (`Jordan Lee`, `Client Partner`, `Lighthouse Automation`, empty booking link) are fictional placeholders and **must** be replaced. If `booking_link` is empty, the prompt tells the model to ask the lead for two suitable times instead of inventing a link.
- **Build Extraction Request** → `SERVICE_FOCUS`: who you are a good fit for. This drives the LLM's `need_fit` classification.
- **Score Lead (Rules)** → `RULES`: budget/timeline/fit points, Hot gate, Warm threshold, hard disqualifiers. Replace the starter values with the client's rules when they arrive. Details and worked examples: [scoring-rules.md](scoring-rules.md).

If you edit the sources in `workflows/src/*.js` rather than the nodes in n8n, run `python3 scripts/build_workflows.py` to regenerate both workflow JSON files, then re-import.

## 5. Publish and call the webhook

1. In n8n, click **Publish** / **Activate** on the workflow (the toggle in the top-right; in n8n 2.x publishing activates the production webhook).
2. The production endpoint is:

```
POST https://<your-n8n-host>/webhook/lead-intake
Content-Type: application/json
```

3. Smoke test with one of the sample leads:

```bash
curl -sS -X POST "https://<your-n8n-host>/webhook/lead-intake" \
  -H 'Content-Type: application/json' \
  --data @- <<'JSON'
{
  "submission_id": "smoke-test-001",
  "name": "Maya Chen",
  "email": "maya.chen@northstarretail.example",
  "company": "Northstar Retail Group",
  "budget": "$40,000-$50,000",
  "message": "We want an AI assistant that can triage incoming customer emails and draft replies for our agents, with a human approving each reply. We'd like it live in about six weeks. Our board-approved budget is $45,000."
}
JSON
```

Expected response (HTTP 200): `ok: true`, `tier: "Hot"`, `score: 90` under the starter rules, the draft's `id` and `subject`, and `human_review_required: true`.

> `sheet.row` / `sheet.updated_range` are best-effort. The local demo's mock fills them in; n8n's Google Sheets `appendOrUpdate` node returns the input item, so against real Google Sheets these two fields will be `null` even though the row was written. The lead's `lead_id` is the reliable lookup key in the sheet.

4. Check:
   - **Google Sheet → `Leads`**: one row with the lead, score, `score_reasons`, `draft_status = drafted_for_review`, `draft_id`, `draft_subject`.
   - **Gmail → Drafts**: one unsent draft addressed to the lead. Open it, review/edit it, and send it manually. Nothing in this workflow calls Gmail's send endpoint.

5. Invalid payloads (missing/invalid email, or a message shorter than 10 characters) return HTTP 400 with `{"ok": false, "error": "..."}` and stop at **Valid Submission?** before any LLM or Google call.

## 6. Webhook request aliases

The **Normalize & Validate Input** node accepts common form-builder field names:

| Canonical | Also accepted |
|---|---|
| `name` | `full_name`, `fullName`, `contact_name`, `contactName` |
| `email` | `email_address`, `work_email`, `workEmail` |
| `company` | `company_name`, `companyName`, `organization`, `organisation` |
| `phone` | `phone_number`, `phoneNumber`, `mobile` |
| `budget` | `budget_range`, `budgetRange`, `estimated_budget`, `estimatedBudget` |
| `message` | `project_details`, `projectDetails`, `requirements`, `need`, `project`, `details`, `comments` |
| `submission_id` | `submissionId` |
| `submitted_at` | `submittedAt`, `timestamp` |
| `source` | `form_id`, `formId`, `form_name` |

`submission_id` is optional. When absent, the workflow generates `lead_<time>_<hash>`. Use a stable, unique `submission_id` from your form if you want the same submission to map to the same `lead_id`.

## 7. Troubleshooting

| Symptom | Likely cause / fix |
|---|---|
| Webhook returns 404 | Workflow is not published/active, or n8n has only just restarted. Publish it in the UI and retry after a few seconds. |
| HTTP Request node fails with 401 | Bearer credential missing/wrong, or the API key has no access to the chosen model. |
| Draft node fails with 403 / insufficient scope | Gmail OAuth credential lacks draft permission; recreate it with n8n's Gmail OAuth2 flow and allow draft/compose access. |
| Google Sheets error about columns or "could not find matching column" | Tab is not named `Leads`, header row differs from the 24 columns, or `lead_id` was renamed. |
| Google Sheets writes into a new row on the update step | `lead_id` is blank or duplicated in the sheet; the update node matches on `lead_id`. |
| LLM returns invalid JSON / parser error | The model does not support JSON mode or refused the prompt. Check the execution's LLM node output; use a JSON-capable model. |
| Draft body sounds off-brand | Update `BRAND` in **Build Draft Request** and the `tierGuidance` text if you want a different tone per tier. |

## 8. Recommended before go-live

- Replace the starter scoring rules and the fictional brand values.
- Run a test lead through the real accounts and confirm the draft is in **Drafts**, not Sent.
- Add an n8n **Error Trigger** workflow or email/Slack alert so failed LLM/Google calls are noticed.
- Consider duplicate protection. v1 upserts the sheet row on `lead_id`, but a retried webhook call with the same `submission_id` can create a second Gmail draft; without a `submission_id`, each POST generates a new `lead_id` and therefore a new row and draft. Send a stable `submission_id` from the form and add a "draft already exists" check (for example, look up the row and stop if it already has `draft_id`) before the draft step if retries are possible.
- Restrict who can call the webhook (unguessable path, secret header, or a gateway) if the URL will be public.
