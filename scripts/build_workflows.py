#!/usr/bin/env python3
"""Generate the importable production and local-demo n8n workflows from shared Code-node sources.

Run: python3 scripts/build_workflows.py
"""
from __future__ import annotations

import json
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "workflows" / "src"
OUT = ROOT / "workflows"
NS = uuid.UUID("cc79f9f2-5a17-4a7a-a2f4-d2c8df43b4e1")


def uid(name: str) -> str:
    return str(uuid.uuid5(NS, name))


def code(name: str, pos: list[int], demo_model: str | None = None) -> dict:
    js = (SRC / name).read_text()
    if demo_model:
        js = js.replace("const MODEL = 'gpt-4.1-mini';", f"const MODEL = '{demo_model}';")
    return {
        "parameters": {"jsCode": js, "options": {}},
        "id": uid(f"code:{name}"),
        "name": CODE_NAMES[name],
        "type": "n8n-nodes-base.code",
        "typeVersion": 2,
        "position": pos,
    }


CODE_NAMES = {
    "normalize.js": "Normalize & Validate Input",
    "build_extraction_request.js": "Build Extraction Request",
    "parse_extraction.js": "Parse & Validate Extraction",
    "score_lead.js": "Score Lead (Rules)",
    "build_draft_request.js": "Build Draft Request",
    "parse_draft.js": "Parse & Validate Draft",
    "build_sheet_update.js": "Build Sheet Update",
    "format_response.js": "Format API Response",
}


def webhook() -> dict:
    return {
        "parameters": {
            "httpMethod": "POST",
            "path": "lead-intake",
            "responseMode": "responseNode",
            "options": {},
        },
        "id": uid("webhook"),
        "name": "New Website Lead",
        "type": "n8n-nodes-base.webhook",
        "typeVersion": 2.3,
        "position": [0, 300],
        "webhookId": uid("webhook-id"),
    }


def respond(name: str, pos: list[int], body: str, status: int) -> dict:
    return {
        "parameters": {
            "respondWith": "json",
            "responseBody": body,
            "options": {"responseCode": status},
        },
        "id": uid(f"respond:{name}"),
        "name": name,
        "type": "n8n-nodes-base.respondToWebhook",
        "typeVersion": 1.5,
        "position": pos,
    }


def llm_http(name: str, url: str, pos: list[int], authenticated: bool, timeout_ms: int = 90000) -> dict:
    params = {
        "method": "POST",
        "url": url,
        "sendBody": True,
        "contentType": "json",
        "specifyBody": "json",
        "jsonBody": "={{ JSON.stringify($json.llm_body) }}",
        "options": {"timeout": timeout_ms},
    }
    if authenticated:
        params["authentication"] = "genericCredentialType"
        params["genericAuthType"] = "httpBearerAuth"
    return {
        "parameters": params,
        "id": uid(f"llm:{name}"),
        "name": name,
        "type": "n8n-nodes-base.httpRequest",
        "typeVersion": 4.5,
        "position": pos,
        "retryOnFail": True,
        "maxTries": 2,
        "waitBetweenTries": 1500,
    }


def mock_http(name: str, url: str, body_expr: str, pos: list[int]) -> dict:
    return {
        "parameters": {
            "method": "POST",
            "url": url,
            "sendBody": True,
            "contentType": "json",
            "specifyBody": "json",
            "jsonBody": body_expr,
            "options": {"timeout": 30000},
        },
        "id": uid(f"mock:{name}"),
        "name": name,
        "type": "n8n-nodes-base.httpRequest",
        "typeVersion": 4.5,
        "position": pos,
    }


SHEET_URL = ("http://127.0.0.1:8787/sheets/v4/spreadsheets/demo-leads/values/"
             "Leads!A1:append?upsertColumn=lead_id&valueInputOption=USER_ENTERED")
SHEETS_BODY = "={{ JSON.stringify({ values: [$json.sheet_values] }) }}"


def sheets_node(name: str, pos: list[int]) -> dict:
    return {
        "parameters": {
            "operation": "appendOrUpdate",
            "documentId": {"__rl": True, "mode": "list", "value": ""},
            "sheetName": {"__rl": True, "mode": "name", "value": "Leads"},
            "columns": {
                "mappingMode": "autoMapInputData",
                "value": {},
                "matchingColumns": ["lead_id"],
                "schema": [],
            },
            "options": {"handlingExtraData": "ignoreIt"},
        },
        "id": uid(f"sheets:{name}"),
        "name": name,
        "type": "n8n-nodes-base.googleSheets",
        "typeVersion": 4.7,
        "position": pos,
    }


def gmail_node(pos: list[int]) -> dict:
    return {
        "parameters": {
            "resource": "draft",
            "operation": "create",
            "subject": "={{ $json.subject }}",
            "emailType": "text",
            "message": "={{ $json.body }}",
            "options": {"sendTo": "={{ $json.to }}"},
        },
        "id": uid("gmail:create-draft"),
        "name": "Create Gmail Draft (not sent)",
        "type": "n8n-nodes-base.gmail",
        "typeVersion": 2.2,
        "position": pos,
    }


def build(demo: bool) -> dict:
    y = 300
    nodes = [
        webhook(),
        code("normalize.js", [220, y]),
        {
            "parameters": {
                "conditions": {
                    "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                    "conditions": [{
                        "id": uid("if-valid"),
                        "leftValue": "={{ $json.valid }}",
                        "rightValue": "",
                        "operator": {"type": "boolean", "operation": "true", "singleValue": True},
                    }],
                    "combinator": "and",
                },
                "options": {},
            },
            "id": uid("if:valid"),
            "name": "Valid Submission?",
            "type": "n8n-nodes-base.if",
            "typeVersion": 2.4,
            "position": [440, y],
        },
        respond("Respond 400 Invalid", [660, y + 180], "={{ $json.error_body }}", 400),
        code("build_extraction_request.js", [660, y - 80], "qwen2.5:3b-instruct" if demo else None),
        llm_http("Extract Lead (LLM)",
                 "http://127.0.0.1:11434/v1/chat/completions" if demo else "https://api.openai.com/v1/chat/completions",
                 [880, y - 80], authenticated=not demo, timeout_ms=240000 if demo else 90000),
        code("parse_extraction.js", [1100, y - 80]),
        code("score_lead.js", [1320, y - 80]),
    ]

    if demo:
        nodes.append(mock_http("Save Lead to Google Sheet", SHEET_URL, SHEETS_BODY, [1540, y - 80]))
    else:
        nodes.append(sheets_node("Save Lead to Google Sheet", [1540, y - 80]))

    nodes += [
        code("build_draft_request.js", [1760, y - 80], "qwen2.5:3b-instruct" if demo else None),
        llm_http("Draft Reply (LLM)",
                 "http://127.0.0.1:11434/v1/chat/completions" if demo else "https://api.openai.com/v1/chat/completions",
                 [1980, y - 80], authenticated=not demo, timeout_ms=240000 if demo else 90000),
        code("parse_draft.js", [2200, y - 80]),
    ]

    if demo:
        nodes.append(mock_http(
            "Create Gmail Draft (not sent)",
            "http://127.0.0.1:8787/gmail/v1/users/me/drafts",
            "={{ JSON.stringify({ message: { to: $json.to, subject: $json.subject, body: $json.body, lead_id: $json.lead_id, tier: $json.tier } }) }}",
            [2420, y - 80],
        ))
    else:
        nodes.append(gmail_node([2420, y - 80]))

    nodes.append(code("build_sheet_update.js", [2640, y - 80]))

    if demo:
        nodes.append(mock_http("Update Sheet with Draft", SHEET_URL, SHEETS_BODY, [2860, y - 80]))
    else:
        nodes.append(sheets_node("Update Sheet with Draft", [2860, y - 80]))

    nodes += [
        code("format_response.js", [3080, y - 80]),
        respond("Respond 200 Success", [3300, y - 80], "={{ $json }}", 200),
    ]

    def main(*names: str) -> dict:
        return {names[i]: {"main": [[{"node": names[i + 1], "type": "main", "index": 0}]]} for i in range(len(names) - 1)}

    chain = [
        "New Website Lead", "Normalize & Validate Input", "Valid Submission?", "Build Extraction Request",
        "Extract Lead (LLM)", "Parse & Validate Extraction", "Score Lead (Rules)", "Save Lead to Google Sheet",
        "Build Draft Request", "Draft Reply (LLM)", "Parse & Validate Draft", "Create Gmail Draft (not sent)",
        "Build Sheet Update", "Update Sheet with Draft", "Format API Response", "Respond 200 Success",
    ]
    connections = main(*chain)
    connections["Valid Submission?"] = {
        "main": [
            [{"node": "Build Extraction Request", "type": "main", "index": 0}],
            [{"node": "Respond 400 Invalid", "type": "main", "index": 0}],
        ]
    }

    return {
        "id": "lead-triage-demo-v1" if demo else "lead-triage-prod-v1",
        "name": "Lead Triage — Demo (Ollama + mock Google)" if demo else "Lead Triage — Score, Sheet & Gmail Draft",
        "active": False,
        "nodes": nodes,
        "connections": connections,
        "settings": {"executionOrder": "v1"},
        "pinData": {},
        "versionId": uid("version-demo" if demo else "version-prod"),
        "meta": {"templateCredsSetupCompleted": not demo},
        "tags": [],
    }


def main() -> None:
    for demo, filename in ((False, "lead-triage-production.json"), (True, "lead-triage-demo.json")):
        wf = build(demo)
        (OUT / filename).write_text(json.dumps(wf, indent=2, ensure_ascii=False) + "\n")
        print(f"wrote {filename}: {len(wf['nodes'])} nodes")


if __name__ == "__main__":
    main()
