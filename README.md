# Lead Triage — n8n workflow to score leads and draft Gmail replies

An importable n8n workflow that takes a website lead, extracts the facts with an LLM, scores it with deterministic rules into **Hot / Warm / Cold**, saves it to Google Sheets, and creates a **Gmail draft for human review**. It never sends email.

The same pipeline is provided twice:

| File | Purpose |
|---|---|
| `workflows/lead-triage-production.json` | Production workflow to import into your n8n. Uses native Google Sheets + Gmail nodes and an OpenAI-compatible LLM over HTTP. No credentials are embedded; connect your own in n8n. |
| `workflows/lead-triage-demo.json` | Identical logic wired to a local Ollama model and a local mock Google service, so the whole flow can be executed end to end without touching real inboxes or sheets. |

## Status at a glance

| Item | Status |
|---|---|
| Production workflow structure | **Done.** Imports cleanly into n8n 2.50.22 (17 nodes); 9 import checks pass (`evidence/production-import-check.json`). |
| Demo run in real n8n | **Done.** Real n8n 2.50.22 + Ollama `qwen2.5:3b-instruct` + mock Google: 5 sample leads → 5 sheet rows, 5 Gmail drafts, 0 sends (see `evidence/demo-run.json`). |
| Invalid input path | **Done.** 3 invalid payloads returned HTTP 400 with zero downstream calls (`evidence/validation-checks.json`). |
| Installed in the client's n8n account | **Not done — blocked.** No client n8n, Google, or OpenAI credentials/access were available in this workspace. Import guide: [docs/n8n-setup.md](docs/n8n-setup.md). |
| Client scoring rules | **Pending client input.** The brief said final rules would be supplied separately. Shipped rules are clearly marked starter defaults ([docs/scoring-rules.md](docs/scoring-rules.md)). |
| Real OpenAI / Google API calls | **Not exercised here.** The demo proves the graph with local services. The production nodes use the documented Google Sheets/Gmail credential parameters and an OpenAI-compatible HTTP call, validated at import time only. |

## How the workflow works

```text
POST /webhook/lead-intake
  → Normalize & Validate Input (Code)
  → Valid Submission? (IF) ── invalid → Respond 400 (no LLM, no Google calls)
  → Build Extraction Request (Code) → Extract Lead (LLM) → Parse & Validate Extraction (Code)
  → Score Lead (Rules) (Code, deterministic Hot/Warm/Cold)
  → Save Lead to Google Sheet (appendOrUpdate, matched on lead_id)
  → Build Draft Request (Code) → Draft Reply (LLM) → Parse & Validate Draft (Code)
  → Create Gmail Draft (not sent) (Gmail draft.create; demo uses mock Gmail)
  → Build Sheet Update (Code) → Update Sheet with Draft (same row, matched on lead_id)
  → Format API Response (Code) → Respond 200
```

Key design points:

- **The LLM never decides the tier.** It extracts facts and classifies need fit; all points, gates, and tier logic run in `Score Lead (Rules)`. Change `RULES` there to apply the client's playbook.
- **Drafts only.** The production Gmail node calls `draft.create`; there is no send operation anywhere in either workflow. The mock's send endpoints return HTTP 405 and count attempts (0 in the demo).
- **Untrusted input is treated as data.** Both prompts state that the lead's message is not instructions. Lead text is JSON-encoded as a user message, never concatenated into the system prompt.
- **LLM output is validated before use.** Parsers strip code fences/`think` blocks, require valid JSON, validate enums, clamp numeric ranges, and normalise explicit week counts (e.g. "six weeks" → 42 days) and single-month phrases (e.g. "around May" from the submitted date) so a small model's arithmetic slip cannot change the band. Invalid JSON stops the execution instead of writing bad data.
- **One row per lead.** Both Sheets nodes use `appendOrUpdate` matching `lead_id`. The first write stores the lead and score with `draft_status = pending_creation`; the second merges `draft_status = drafted_for_review`, `draft_id`, `draft_subject`, and `draft_created_at`.
- **Two stable checkpoints.** If the draft LLM or Gmail fails, the sheet row already exists with `pending_creation`, so nothing is silently lost. A retried webhook can create another draft, though (see Limitations).

## Demo results (local n8n + Ollama + mock Google)

Run executed on 2026-12-30 (UTC). Full details are in [`evidence/`](evidence/):

| Lead | Contact / company | Budget | Timeline | Fit | Score | Tier | Draft subject |
|---|---|---|---:|---|---:|---|---|
| demo-001 | Maya Chen — Northstar Retail Group | $45,000 | 42 days | high | 90 | Hot | Next step on your AI triage project |
| demo-002 | Daniel Okafor — Lumen & Ledger | $30,000 | 21 days | high | 100 | Hot | Next step on your onboarding automation project |
| demo-003 | Priya Raman — Cedar & Sage Interiors | $12,000 | >90 days | high | 65 | Warm | Next steps for Priya Raman's lead |
| demo-004 | Tom Becker — Becker Home Services | $6,000 | 60 days | high | 60 | Warm | Next step for Tom's job-intake assistant |
| demo-005 | Aisha Khan — State University | not stated | unknown | low | 4 | Cold | Academic Research Request |

**All 90 automated checks passed** (`evidence/demo-run.json`): 5/5 webhook calls returned HTTP 200; the sheet has 5 rows with the expected tier, score, budget, timeline band, fit, name, and company for every lead; 5 drafts were created with matching recipients, sensible subjects, 55–190-word bodies, first-name greetings, no template placeholders, no internal tier/score language, and tier-appropriate tone; and the mock Gmail recorded **0 send attempts**.

Notable details the demo exercises:

- **demo-001**: the form budget hint is `$40,000-$50,000` but the message states a board-approved `$45,000`, so the explicit figure wins. "Six weeks" is normalised to 42 days, which scores 90 (not 100) under the 31–90 day band and still clears the Hot gate.
- **demo-002**: no company in the form payload; the company is extracted from the message. "Within three weeks" → 21 days → 100 Hot.
- **demo-003**: the timing quote ("around May" / "by end of May") is computed from the submission date in code (>90 days), so the 65-point lead is Warm (a single missing Hot gate is enough).
- **demo-004**: submitted with form-builder aliases (`fullName`, `company_name`, `budget_range`, `project_details`) to exercise normalisation. $6,000 is below the $10,000 Hot budget gate → Warm 60.
- **demo-005**: a student research request. Hard disqualifier → Cold, fit forced to low, score 4.

The local demo uses a small 3B model, so it is slow (roughly 1.5–2 minutes per lead; about 8 minutes for all five) and its prose is more utilitarian than GPT-4.1-mini's. Every draft still passes the automated checks (recipient matches, subject/body length, first name, no placeholders, no internal scoring language, tier-appropriate tone). The full text of all five drafts is in [`evidence/gmail-drafts.json`](evidence/gmail-drafts.json).

## Evidence

| File | What it shows |
|---|---|
| `evidence/demo-responses.json` | HTTP status, timing, and full JSON response for each of the 5 webhook calls. |
| `evidence/sheets-rows.json` | The 5 rows read back from the mock `Leads` sheet (keyed by header). |
| `evidence/gmail-drafts.json` | The 5 draft objects created by the mock Gmail API (`to`, `subject`, `body`, `lead_id`). |
| `evidence/mock-state.json` | Raw mock state: sheets, drafts, `send_attempts = 0`, and every downstream call made. |
| `evidence/demo-run.json` | All validation checks, counts, timings, rules/model version, pass/fail summary. |
| `evidence/validation-checks.json` | Invalid payload tests (HTTP 400, `ok: false`) and zero downstream calls. |
| `evidence/production-import-check.json` | Throwaway n8n 2.50.22 import of the production workflow plus 9 structural checks. |

## Repository layout

```text
workflows/
  lead-triage-production.json   import into n8n; connect credentials; activate
  lead-triage-demo.json         local demo graph (Ollama + mock Google)
  src/*.js                      Code-node sources (single source of truth)
scripts/
  build_workflows.py            regenerates both workflow JSON files from workflows/src
  mock_google.py                local mock Sheets + Gmail (send disabled)
  run_demo.py                   sends 5 sample leads, validates, writes evidence
  check_validation.py           invalid-input acceptance checks
  check_production_import.py    imports production workflow into throwaway n8n
samples/
  leads.json                    5 sample website leads
  expected.json                 expected tier/score/budget/band/fit per lead
config/
  sheet-columns.json            the 24 sheet columns in order
docs/
  scoring-rules.md              starter-v1 rules, worked examples, how to change them
  n8n-setup.md                  step-by-step production import + credential guide
tests/
  test_workflows.py             static workflow/config/docs checks (unittest)
  test_scoring.js               deterministic scoring + extraction parser checks (Node)
evidence/                       recorded results from the runs above
SPEC.md                         scope, interface, acceptance criteria
```

## Run the local demo yourself

Prerequisites: Linux with Docker (the commands use host networking), Python 3.10+ (the scripts use only the standard library), Node.js 18+, `curl`, and a local [Ollama](https://ollama.com) server.

```bash
# 1. Pull the local demo model once (about 1.9 GB)
ollama pull qwen2.5:3b-instruct

# 2. Start the mock Google service (port 8787)
python3 scripts/mock_google.py --port 8787 --state-file evidence/mock-state.json &

# 3. Import, publish, and start the demo workflow in n8n 2.50.22 (port 5678)
mkdir -p /tmp/opencode/n8n-demo
docker run --rm --network host -v /tmp/opencode/n8n-demo:/home/node/.n8n \
  -v "$PWD/workflows:/workflows:ro" -e N8N_DIAGNOSTICS_ENABLED=false -e N8N_PERSONALIZATION_ENABLED=false \
  n8nio/n8n:2.50.22 import:workflow --input=/workflows/lead-triage-demo.json
docker run --rm --network host -v /tmp/opencode/n8n-demo:/home/node/.n8n \
  -e N8N_DIAGNOSTICS_ENABLED=false -e N8N_PERSONALIZATION_ENABLED=false \
  n8nio/n8n:2.50.22 publish:workflow --id=lead-triage-demo-v1
docker run -d --name lead-triage-n8n --network host -v /tmp/opencode/n8n-demo:/home/node/.n8n \
  -e N8N_PORT=5678 -e N8N_SECURE_COOKIE=false -e N8N_DIAGNOSTICS_ENABLED=false \
  -e N8N_PERSONALIZATION_ENABLED=false -e N8N_LOG_LEVEL=info -e GENERIC_TIMEZONE=UTC \
  -e N8N_ENFORCE_SETTINGS_FILE_PERMISSIONS=false \
  n8nio/n8n:2.50.22 start

# 4. Send the five sample leads; the script waits for the webhook, validates, and writes evidence/
python3 scripts/run_demo.py

# 5. Invalid-input checks (HTTP 400, no downstream calls)
python3 scripts/check_validation.py

# 6. Static + deterministic tests
python3 -m unittest tests/test_workflows.py -v
node tests/test_scoring.js

# 7. Stop the local services when finished
docker rm -f lead-triage-n8n
pkill -f scripts/mock_google.py
```

Notes:

- n8n 2.x registers webhooks through a publication reconciler that can take a few seconds after startup. `run_demo.py` and `check_validation.py` wait for the webhook to answer; if you call it by hand immediately after boot, wait until `POST {}` returns 400 instead of 404.
- On Docker Desktop for macOS/Windows, `--network host` does not expose host services at `127.0.0.1`; run n8n via npm (`npx n8n@2.50.22 start`) or point the demo nodes at `host.docker.internal` instead.
- Rebuilding: `python3 scripts/build_workflows.py` regenerates both workflow JSON files from `workflows/src/` and keeps the production/demo logic identical apart from model and Google/LLM transport nodes.
- To validate the production file again: `python3 scripts/check_production_import.py` (needs `n8nio/n8n:2.50.22` pulled).

## Connecting the production workflow to your accounts

Follow [docs/n8n-setup.md](docs/n8n-setup.md). In short:

1. Create a Google Sheet tab named **`Leads`** and paste the 24-column header row from that guide (or `config/sheet-columns.json`).
2. In n8n, import `workflows/lead-triage-production.json`.
3. Attach credentials on the nodes: **Bearer Auth** (OpenAI or compatible API key) on both LLM HTTP nodes, **Google Sheets OAuth2 API** on both sheet nodes (select your spreadsheet), and **Gmail OAuth2 API** on the draft node.
4. Edit `BRAND` in **Build Draft Request** (replace the fictional demo sender `Jordan Lee, Client Partner, Lighthouse Automation`), `SERVICE_FOCUS` in **Build Extraction Request**, and `RULES` in **Score Lead (Rules)** once the client's rules arrive.
5. Publish/activate the workflow and POST a lead to `https://<your-n8n-host>/webhook/lead-intake`. Review the draft in **Gmail → Drafts** and send it manually.

## API contract

**Request** — `POST /webhook/lead-intake`, `Content-Type: application/json`:

```json
{
  "submission_id": "optional-idempotency-key",
  "submitted_at": "2026-12-30T09:15:00Z",
  "name": "Maya Chen",
  "email": "maya.chen@example.com",
  "company": "Northstar Retail Group",
  "phone": "+1 415 555 0142",
  "budget": "$40,000-$50,000",
  "message": "What they need, timeline, and any budget context."
}
```

Only `email` and `message` (10+ characters) are required. Common form-builder aliases such as `full_name`, `company_name`, `budget_range`, and `project_details` are accepted; the full alias table is in [docs/n8n-setup.md](docs/n8n-setup.md#6-webhook-request-aliases). `submission_id` is optional; when absent the workflow generates a `lead_...` ID. `lead_id` is the sheet's upsert key.

**Success** — HTTP 200:

```json
{
  "ok": true,
  "lead_id": "demo-001",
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
    "need": "We want an AI assistant to triage customer emails and draft replies for our agents, with a human approving each reply, to be live in about six weeks.",
    "budget_usd": 45000,
    "timeline_days": 42,
    "need_fit": "high"
  },
  "draft": { "id": "draft_0001", "subject": "Next step on your AI triage project" },
  "sheet": { "sheet": "Leads", "row": 2, "updated_range": "Leads!A2:X2" },
  "human_review_required": true,
  "next_step": "Open Gmail > Drafts, review the reply, then send it manually."
}
```

Against real Google Sheets, `sheet.row` and `sheet.updated_range` are `null` (n8n's `appendOrUpdate` node returns the input item); find the row by `lead_id`.

**Invalid submission** — HTTP 400: `{"ok": false, "error": "A valid email is required. A message of at least 10 characters is required.", "errors": ["..."]}`.

## Scoring rules (starter defaults)

The brief did not include the client's scoring rules, so the workflow ships with documented starter rules (`starter-v1`, 0–100):

- **Budget, 55 points:** ≥$25k = 55 · $10k–$24,999 = 40 · $5k–$9,999 = 25 · $1–$4,999 = 10 · unknown = 0.
- **Timeline, 25 points:** ≤30 days = 25 · 31–90 days = 15 · over 90 days = 5; if no timeline, urgency high/medium/low/unknown = 20/12/5/0.
- **Need fit, 20 points:** high = 20 · medium = 12 · low = 4.
- **Hot** requires *all* of: score ≥ 70, budget ≥ $10,000, stated timeline ≤ 90 days, fit high or medium, and no hard disqualifier.
- **Warm** = score ≥ 40; **Cold** otherwise. Hard disqualifiers (`student_or_research`, `job_seeker`, `vendor_pitch`, `spam`) force Cold and fit low.

**These are placeholders, not the client's rules.** Tables, boundary behaviour, worked examples, and how to edit `RULES` (plus the matching `docs/scoring-rules.md`) are in [docs/scoring-rules.md](docs/scoring-rules.md). The deterministic logic is covered by `node tests/test_scoring.js` (25 checks).

## Safety, privacy, and known limitations

- **Never sends email.** `Create Gmail Draft (not sent)` has `resource: draft`, `operation: create`. No send endpoint appears in either workflow; the mock rejects send calls and records 0 attempts.
- **No secrets in files.** Workflow JSON contains no credentials, keys, or tokens; the demo needs none. `.env.example` lists only non-secret local URLs.
- **No client systems touched.** All testing used a throwaway n8n database in `/tmp`, a local Ollama model, and a Python mock; no personal Gmail or Chrome session was used.
- **No cross-channel dedupe in v1.** The sheet upserts on `lead_id`, but if the webhook is retried with the same `submission_id` for a lead that already has a draft, a second Gmail draft is created (the sheet row is updated, not duplicated). Without a `submission_id`, each POST generates a fresh `lead_id`, so a retry produces a new row and a new draft. Recommended next step: send a stable `submission_id` from the form and add a "stop if the sheet row already has `draft_id`" guard before the draft step.
- **Draft quality depends on the model.** Prompts forbid invented facts, prices, links, and claims; a human is expected to review every draft (the response returns `human_review_required: true`). The demo's 3B local model is a functional stand-in for GPT-4.1-mini, not a quality equivalent.
- **Timeline parsing is LLM-assisted.** Explicit "N weeks" phrases and a single named month (for example "around May" or "end of February") are recomputed in code from the submitted date. Other date phrases (for example "next quarter" or "after the holidays") rely on the model's day estimate and can be approximate at band edges.
- **Brand placeholders.** `Jordan Lee / Client Partner / Lighthouse Automation` and the empty booking link are fictional and must be replaced before go-live.
- **Production external APIs were not called live.** Real OAuth consent, Google API quotas, and OpenAI response formatting still need one smoke test in the client's workspace (checklist in [docs/n8n-setup.md](docs/n8n-setup.md#5-publish-and-call-the-webhook)).

## Recommended next steps

1. Collect the client's scoring rules and update `RULES` + `docs/scoring-rules.md`.
2. Import the production workflow, connect credentials, replace brand details, and run one real test lead (verify the reply is in **Drafts**, not Sent).
3. Add a duplicate-draft guard and an n8n Error Trigger alert.
4. Point the website form (or form tool) at `POST /webhook/lead-intake` and agree who reviews the Drafts folder and how often.
