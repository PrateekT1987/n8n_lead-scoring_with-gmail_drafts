#!/usr/bin/env python3
"""Acceptance checks for the invalid-input branch: HTTP 400 and zero side effects."""
from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def call(method: str, url: str, payload: dict | None = None, timeout: int = 30):
    req = urllib.request.Request(url, data=json.dumps(payload).encode() if payload is not None else None,
                                 method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode() or "{}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--webhook", default="http://127.0.0.1:5678/webhook/lead-intake")
    parser.add_argument("--mock", default="http://127.0.0.1:8787")
    parser.add_argument("--out", default=str(ROOT / "evidence" / "validation-checks.json"))
    args = parser.parse_args()

    # n8n's publication reconciler can take a few seconds after boot to register the webhook.
    deadline = time.time() + 60
    while time.time() < deadline:
        status, _ = call("POST", args.webhook, {}, timeout=10)
        if status != 404:
            break
        time.sleep(2)
    else:
        print(f"Webhook at {args.webhook} is not ready (still 404); is the workflow active in n8n?")
        return 2

    call("POST", f"{args.mock}/mock/reset", {})
    cases = [
        {"submission_id": "bad-email", "name": "No Email", "email": "not-an-email", "message": "We need help automating our intake process."},
        {"submission_id": "short-message", "name": "Short Message", "email": "lead@example.com", "message": "hi"},
        {"submission_id": "empty-body"},
    ]
    results, failures = [], []
    for payload in cases:
        status, body = call("POST", args.webhook, payload)
        ok = status == 400 and body.get("ok") is False and bool(body.get("error"))
        results.append({"payload": payload, "http_status": status, "response": body, "passed": ok})
        if not ok:
            failures.append(f"{payload['submission_id']}: expected 400 + ok:false, got {status} {body}")

    _, state = call("GET", f"{args.mock}/mock/state")
    no_side_effects = not state.get("calls") and not state.get("drafts") and not any(
        sheet.get("rows") for book in state.get("spreadsheets", {}).values() for sheet in book.values()
    )
    if not no_side_effects:
        failures.append(f"invalid requests reached a downstream service: {state.get('calls')}")

    out = {
        "run_at": datetime.now(timezone.utc).isoformat(),
        "purpose": "Invalid submissions return HTTP 400 from the Valid Submission? gate and never reach the LLM, Sheets, or Gmail.",
        "cases": results,
        "downstream_calls_after_invalid_requests": state.get("calls", []),
        "passed": not failures,
        "failures": failures,
    }
    Path(args.out).write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n")
    for r in results:
        print(f"{r['payload']['submission_id']}: HTTP {r['http_status']} -> {r['response'].get('error')}")
    print(f"downstream calls: {len(state.get('calls', []))}; passed: {out['passed']}")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
