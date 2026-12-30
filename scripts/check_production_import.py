#!/usr/bin/env python3
"""Import the production workflow into a throwaway n8n 2.x database and record structural checks.

Requires Docker with the n8n image (default n8nio/n8n:2.50.22, already pulled for the demo).
The production workflow is imported only; no node is executed and no credentials are attached.

Run: python3 scripts/check_production_import.py
"""
from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / "workflows" / "lead-triage-production.json"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--image", default="n8nio/n8n:2.50.22")
    parser.add_argument("--out", default=str(ROOT / "evidence" / "production-import-check.json"))
    args = parser.parse_args()

    data_dir = Path(tempfile.mkdtemp(prefix="n8n-prod-check-"))
    try:
        cmd = [
            "docker", "run", "--rm", "--network", "host",
            "-v", f"{data_dir}:/home/node/.n8n",
            "-v", f"{ROOT / 'workflows'}:/workflows:ro",
            "-e", "N8N_DIAGNOSTICS_ENABLED=false",
            "-e", "N8N_PERSONALIZATION_ENABLED=false",
            "-e", "N8N_LOG_LEVEL=warn",
            args.image, "import:workflow", "--input=/workflows/lead-triage-production.json",
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=240)
        db = data_dir / "database.sqlite"
        failures: list[str] = []
        if proc.returncode != 0:
            failures.append(f"n8n import exited {proc.returncode}: {proc.stderr[-800:]}")
        if not db.exists():
            failures.append("n8n did not create a database after import")
        workflow = None
        if db.exists():
            con = sqlite3.connect(db)
            row = con.execute("select id, name, nodes, connections from workflow_entity").fetchone()
            con.close()
            if row is None:
                failures.append("no workflow row found after import")
            else:
                workflow = {"id": row[0], "name": row[1], "nodes": json.loads(row[2]), "connections": json.loads(row[3])}

        checks = []
        if workflow:
            nodes = {n["name"]: n for n in workflow["nodes"]}
            text = json.dumps(workflow)

            def check(name: str, ok: bool, detail: str = "") -> None:
                checks.append({"check": name, "ok": bool(ok), "detail": detail})
                if not ok:
                    failures.append(f"{name}: {detail}")

            check("imports with 17 nodes", len(workflow["nodes"]) == 17, f"got {len(workflow['nodes'])}")
            check("no credentials or credential IDs embedded", '"credentials"' not in text, "found credentials key")
            gmail = nodes.get("Create Gmail Draft (not sent)", {})
            check("Gmail node creates drafts only", gmail.get("type") == "n8n-nodes-base.gmail"
                  and gmail.get("parameters", {}).get("resource") == "draft"
                  and gmail.get("parameters", {}).get("operation") == "create", "unexpected Gmail params")
            check("no Gmail send endpoint or operation", "messages/send" not in text and '"operation": "send"' not in text)
            for name in ("Save Lead to Google Sheet", "Update Sheet with Draft"):
                p = nodes.get(name, {}).get("parameters", {})
                check(f"{name}: appendOrUpdate matched on lead_id",
                      nodes.get(name, {}).get("type") == "n8n-nodes-base.googleSheets"
                      and p.get("operation") == "appendOrUpdate"
                      and p.get("columns", {}).get("matchingColumns") == ["lead_id"], "unexpected Sheets params")
            llm_urls = [nodes[n]["parameters"].get("url") for n in ("Extract Lead (LLM)", "Draft Reply (LLM)")]
            check("LLM nodes call the OpenAI-compatible endpoint with Bearer auth",
                  llm_urls == ["https://api.openai.com/v1/chat/completions"] * 2
                  and all(nodes[n]["parameters"].get("authentication") == "genericCredentialType"
                          and nodes[n]["parameters"].get("genericAuthType") == "httpBearerAuth"
                          for n in ("Extract Lead (LLM)", "Draft Reply (LLM)")), str(llm_urls))
            check("production graph has no local mock or Ollama URLs",
                  "127.0.0.1" not in text and "localhost" not in text, "local URL found in production JSON")
            check("webhook is POST /webhook/lead-intake with responseNode mode",
                  nodes["New Website Lead"]["parameters"].get("httpMethod") == "POST"
                  and nodes["New Website Lead"]["parameters"].get("path") == "lead-intake"
                  and nodes["New Website Lead"]["parameters"].get("responseMode") == "responseNode", "")

        result = {
            "run_at": datetime.now(timezone.utc).isoformat(),
            "image": args.image,
            "workflow_file": str(WORKFLOW.relative_to(ROOT)),
            "import_stdout_tail": proc.stdout.strip().splitlines()[-3:],
            "n8n_import_exit_code": proc.returncode,
            "workflow_id": workflow["id"] if workflow else None,
            "workflow_name": workflow["name"] if workflow else None,
            "node_count": len(workflow["nodes"]) if workflow else 0,
            "checks": checks,
            "passed": not failures,
            "failures": failures,
        }
        Path(args.out).write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
        for c in checks:
            print(f"{'PASS' if c['ok'] else 'FAIL'}  {c['check']}")
        for failure in failures:
            print(f"FAIL  {failure}")
        print(f"import checks passed: {result['passed']}")
        return 0 if not failures else 1
    finally:
        shutil.rmtree(data_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
