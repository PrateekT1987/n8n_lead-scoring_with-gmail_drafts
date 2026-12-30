#!/usr/bin/env python3
"""Send the five sample leads to a running demo n8n webhook and verify the results."""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXPECTED = json.loads((ROOT / "samples" / "expected.json").read_text())["expected"]
COLUMNS = json.loads((ROOT / "config" / "sheet-columns.json").read_text())


def request_json(method: str, url: str, payload: dict | None = None, timeout: int = 120):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode()
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode()
        try:
            return exc.code, json.loads(raw)
        except json.JSONDecodeError:
            return exc.code, {"raw": raw}


def band_from_days(days) -> str:
    if days is None:
        return "unknown"
    if days <= 30:
        return "within_30_days"
    if days <= 90:
        return "31_to_90_days"
    return "over_90_days"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--webhook", default="http://127.0.0.1:5678/webhook/lead-intake")
    parser.add_argument("--mock", default="http://127.0.0.1:8787")
    parser.add_argument("--evidence-dir", default=str(ROOT / "evidence"))
    parser.add_argument("--model", default="qwen2.5:3b-instruct (Ollama, local)")
    args = parser.parse_args()

    evidence_dir = Path(args.evidence_dir)
    evidence_dir.mkdir(parents=True, exist_ok=True)
    leads = json.loads((ROOT / "samples" / "leads.json").read_text())

    # After a restart, n8n's publication reconciler can take a few seconds to register the webhook.
    # An empty payload fails validation at the gate (HTTP 400) without touching the mock or any LLM.
    ready_deadline = time.time() + 60
    while time.time() < ready_deadline:
        status, _ = request_json("POST", args.webhook, {}, timeout=10)
        if status != 404:
            if status != 400:
                print(f"Webhook is up but returned HTTP {status} for an empty payload", file=sys.stderr)
            break
        time.sleep(2)
    else:
        print(f"Webhook at {args.webhook} did not become ready; is the demo workflow active in n8n?",
              file=sys.stderr)
        return 2

    status, _ = request_json("POST", f"{args.mock}/mock/reset", {})
    if status != 200:
        print(f"Could not reset mock at {args.mock}; start it with scripts/mock_google.py", file=sys.stderr)
        return 2

    started = datetime.now(timezone.utc)
    responses, failures = [], []
    for lead in leads:
        t0 = time.time()
        try:
            status, body = request_json("POST", args.webhook, lead, timeout=240)
        except Exception as exc:  # network error / timeout
            status, body = 0, {"error": str(exc)}
        elapsed = round(time.time() - t0, 2)
        responses.append({"submission_id": lead.get("submission_id"), "http_status": status,
                          "elapsed_seconds": elapsed, "response": body})
        print(f"{lead.get('submission_id')}: HTTP {status} in {elapsed}s -> "
              f"{body.get('tier', body.get('error', '?'))} {body.get('score', '')}")

    status, state = request_json("GET", f"{args.mock}/mock/state")
    book = state.get("spreadsheets", {}).get("demo-leads", {}).get("Leads", {})
    headers, raw_rows = book.get("headers", []), book.get("rows", [])
    rows = []
    for i, values in enumerate(raw_rows):
        row = dict(zip(headers, values))
        row["_sheet_row"] = i + 2
        rows.append(row)
    drafts = state.get("drafts", [])

    checks: list[dict] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})
        if not ok:
            failures.append(f"{name}: {detail}")

    check("all 5 webhook calls returned HTTP 200", all(r["http_status"] == 200 and r["response"].get("ok") for r in responses),
          ", ".join(f"{r['submission_id']}={r['http_status']}" for r in responses))
    check("sheet has 5 rows", len(rows) == 5, f"got {len(rows)}")
    check("sheet headers match config", headers == COLUMNS, f"got {headers}")
    check("gmail has 5 drafts", len(drafts) == 5, f"got {len(drafts)}")
    check("zero send attempts", state.get("send_attempts", 0) == 0, f"got {state.get('send_attempts')}")

    by_id = {str(r.get("lead_id")): r for r in rows}
    draft_by_id = {d["message"].get("lead_id"): d for d in drafts}
    for exp in EXPECTED:
        sid = exp["submission_id"]
        row = by_id.get(sid, {})
        draft = draft_by_id.get(sid, {})
        msg = draft.get("message", {})
        actual = {
            "tier": row.get("tier"), "score": row.get("score"), "budget": row.get("budget_amount_usd"),
            "timeline_days": row.get("timeline_days"), "need_fit": row.get("need_fit"),
        }
        check(f"{sid}: sheet row exists", bool(row), "")
        check(f"{sid}: tier is {exp['tier']}", row.get("tier") == exp["tier"], f"got {row.get('tier')} (score {row.get('score')})")
        check(f"{sid}: score is {exp['score']}", row.get("score") == exp["score"], f"got {row.get('score')}")
        check(f"{sid}: budget is {exp['budget_amount_usd']}", row.get("budget_amount_usd") == exp["budget_amount_usd"], f"got {row.get('budget_amount_usd')}")
        check(f"{sid}: timeline band is {exp['timeline_band']}", band_from_days(row.get("timeline_days")) == exp["timeline_band"], f"days={row.get('timeline_days')}")
        check(f"{sid}: need fit is {exp['need_fit']}", row.get("need_fit") == exp["need_fit"], f"got {row.get('need_fit')}")
        check(f"{sid}: name extracted", row.get("name") == exp["name"], f"got {row.get('name')}")
        check(f"{sid}: company extracted", row.get("company") == exp["company"], f"got {row.get('company')}")
        check(f"{sid}: sheet has draft id from Gmail", bool(row.get("draft_id")) and row.get("draft_id") == draft.get("id"), f"sheet={row.get('draft_id')} draft={draft.get('id')}")
        check(f"{sid}: draft_status is drafted_for_review", row.get("draft_status") == "drafted_for_review", f"got {row.get('draft_status')}")
        check(f"{sid}: draft recipient matches lead", msg.get("to") == row.get("email"), f"got {msg.get('to')}")
        subject, body = str(msg.get("subject", "")), str(msg.get("body", ""))
        words = len(re.findall(r"\S+", body))
        check(f"{sid}: draft subject present and reasonable", 8 <= len(subject) <= 90, f"len={len(subject)} subject={subject!r}")
        check(f"{sid}: draft body 55-190 words", 55 <= words <= 190, f"{words} words")
        check(f"{sid}: draft uses first name", str(row.get("name", "")).split(" ")[0] in body, "first name not found in body")
        check(f"{sid}: draft has no template placeholders", not re.search(r"\[[^\]]+\]|\{\{|\}\}|Your Name|Your Company|Lorem", body + " " + subject), "placeholder text found")
        low = (body + " " + subject).lower()
        check(f"{sid}: draft never mentions internal tier/score", not re.search(r"\b(hot lead|warm lead|cold lead|score of|tier[: ])", low), "internal scoring language found")
        if exp["tier"] == "Hot":
            check(f"{sid}: Hot draft invites a call", "call" in low, "no call invitation")
        if exp["tier"] == "Warm":
            check(f"{sid}: Warm draft uses low-pressure language", any(w in low for w in ("no pressure", "whenever", "if it", "worth a", "not urgent")), "no low-pressure framing")
        if exp["tier"] == "Cold":
            check(f"{sid}: Cold draft politely declines research pitch", any(w in low for w in ("not able", "unable", "not in a position", "can't help", "cannot help", "not taking part", "not participating")), "no polite decline")
        print(f"  {sid}: {actual['tier']} {actual['score']} | budget={actual['budget']} days={actual['timeline_days']} fit={actual['need_fit']} | draft={msg.get('subject')!r}")

    finished = datetime.now(timezone.utc)
    summary = {
        "run_at": started.isoformat(),
        "finished_at": finished.isoformat(),
        "webhook": args.webhook,
        "llm": args.model,
        "scoring_rules": "starter-v1 (docs/scoring-rules.md)",
        "counts": {"leads_sent": len(leads), "sheet_rows": len(rows), "drafts": len(drafts),
                   "sends": state.get("send_attempts", 0)},
        "tiers": {r.get("lead_id"): r.get("tier") for r in rows},
        "passed": len([c for c in checks if c["ok"]]),
        "failed": len(failures),
        "checks": checks,
        "failures": failures,
    }
    (evidence_dir / "demo-responses.json").write_text(json.dumps(responses, indent=2, ensure_ascii=False))
    (evidence_dir / "sheets-rows.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False))
    (evidence_dir / "gmail-drafts.json").write_text(json.dumps(drafts, indent=2, ensure_ascii=False))
    (evidence_dir / "mock-state.json").write_text(json.dumps(state, indent=2, ensure_ascii=False))
    (evidence_dir / "demo-run.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False))

    print(f"\n{summary['passed']} checks passed, {summary['failed']} failed")
    for failure in failures:
        print(f"  FAIL: {failure}")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
