#!/usr/bin/env python3
"""Tiny local stand-in for Google Sheets + Gmail used only by the demo workflow.

It keeps state in memory (optionally mirrored to JSON) and exposes:
  POST /sheets/v4/spreadsheets/<id>/values/<range>:append[?upsertColumn=lead_id]
  GET  /gmail/v1/users/me/drafts
  POST /gmail/v1/users/me/drafts           {"message": {"to", "subject", "body", "lead_id"}}
  GET  /mock/state
  POST /mock/reset
Gmail send endpoints deliberately return 405 and increment send_attempts.
"""
from __future__ import annotations

import argparse
import json
import re
import threading
import urllib.parse
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class Store:
    def __init__(self, columns: list[str], state_file: str | None):
        self.columns = columns
        self.state_file = Path(state_file) if state_file else None
        self.lock = threading.Lock()
        self.state: dict = {}
        self.reset()

    def reset(self) -> None:
        self.state = {
            "started_at": datetime.now(timezone.utc).isoformat(),
            "spreadsheets": {},
            "drafts": [],
            "send_attempts": 0,
            "calls": [],
        }
        self._persist()

    def _persist(self) -> None:
        if self.state_file:
            self.state_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.state_file.with_suffix(self.state_file.suffix + ".tmp")
            tmp.write_text(json.dumps(self.state, indent=2, ensure_ascii=False))
            tmp.replace(self.state_file)

    def record(self, method: str, path: str) -> None:
        self.state["calls"].append(
            {"at": datetime.now(timezone.utc).isoformat(), "method": method, "path": path}
        )

    def _sheet(self, spreadsheet_id: str, sheet_name: str) -> dict:
        book = self.state["spreadsheets"].setdefault(spreadsheet_id, {})
        return book.setdefault(sheet_name, {"headers": list(self.columns), "rows": []})

    def upsert_row(self, spreadsheet_id: str, sheet_name: str, values: list,
                   upsert_column: str | None) -> dict:
        with self.lock:
            sheet = self._sheet(spreadsheet_id, sheet_name)
            headers = sheet["headers"]
            if len(values) != len(headers):
                raise ValueError(f"expected {len(headers)} values, got {len(values)}")
            match_index = headers.index(upsert_column) if upsert_column in headers else None
            row_index = None
            if match_index is not None and values[match_index] not in (None, ""):
                for i, row in enumerate(sheet["rows"]):
                    if str(row[match_index]) == str(values[match_index]):
                        # Preserve previously stored draft metadata if the new value is blank.
                        merged = [
                            new if new not in (None, "") else old
                            for old, new in zip(row, values)
                        ]
                        sheet["rows"][i] = merged
                        row_index = i
                        break
            if row_index is None:
                sheet["rows"].append(values)
                row_index = len(sheet["rows"]) - 1
            self._persist()
            row_number = row_index + 2  # +1 header, +1 one-based
            return {
                "spreadsheetId": spreadsheet_id,
                "tableRange": f"{sheet_name}!A1:{chr(64 + len(headers))}1",
                "updates": {
                    "spreadsheetId": spreadsheet_id,
                    "updatedRange": f"{sheet_name}!A{row_number}:{chr(64 + len(headers))}{row_number}",
                    "updatedRows": 1,
                    "updatedColumns": len(headers),
                    "updatedCells": len(headers),
                    "updatedData": {"range": f"{sheet_name}!A{row_number}", "values": [values]},
                },
                "row_number": row_number,
            }

    def create_draft(self, message: dict) -> dict:
        for field in ("to", "subject", "body"):
            if not str(message.get(field, "")).strip():
                raise ValueError(f"draft message.{field} is required")
        with self.lock:
            n = len(self.state["drafts"]) + 1
            now = datetime.now(timezone.utc).isoformat()
            draft = {
                "id": f"draft_{n:04d}",
                "message": {
                    "id": f"msg_{n:04d}",
                    "threadId": f"thread_{n:04d}",
                    "labelIds": ["DRAFT"],
                    "to": message["to"],
                    "subject": message["subject"],
                    "body": message["body"],
                    "lead_id": message.get("lead_id", ""),
                    "tier": message.get("tier", ""),
                },
                "created_at": now,
            }
            self.state["drafts"].append(draft)
            self._persist()
            return draft

    def snapshot(self) -> dict:
        with self.lock:
            return json.loads(json.dumps(self.state))


STORE: Store


class Handler(BaseHTTPRequestHandler):
    server_version = "MockGoogle/1.0"

    def log_message(self, fmt, *args):  # keep demo output readable
        return

    def _send(self, status: int, body: dict) -> None:
        raw = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        return json.loads(self.rfile.read(length).decode() or "{}")

    def do_GET(self):  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/health":
            return self._send(200, {"ok": True, "service": "mock-google"})
        if parsed.path == "/mock/state":
            return self._send(200, STORE.snapshot())
        if parsed.path == "/gmail/v1/users/me/drafts":
            return self._send(200, {"drafts": STORE.snapshot()["drafts"], "resultSizeEstimate": len(STORE.state["drafts"])})
        return self._send(404, {"error": f"no route GET {parsed.path}"})

    def do_POST(self):  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        query = urllib.parse.parse_qs(parsed.query)

        if path == "/mock/reset":
            STORE.reset()
            return self._send(200, {"ok": True})

        if path.endswith("/drafts/send") or path.endswith("/messages/send"):
            with STORE.lock:
                STORE.state["send_attempts"] += 1
                STORE.record("POST", path)
                STORE._persist()
            return self._send(405, {"error": "send is disabled: this workflow may only create drafts"})

        match = re.match(r"^/sheets/v4/spreadsheets/([^/]+)/values/(.+):append$", path)
        if match:
            spreadsheet_id, range_name = match.group(1), match.group(2)
            sheet_name = range_name.split("!")[0] or "Leads"
            upsert_column = (query.get("upsertColumn") or [None])[0]
            try:
                values = self._body().get("values", [[]])[0]
                result = STORE.upsert_row(spreadsheet_id, sheet_name, values, upsert_column)
            except (ValueError, IndexError) as exc:
                return self._send(400, {"error": str(exc)})
            with STORE.lock:
                STORE.record("POST", path)
                STORE._persist()
            return self._send(200, result)

        if path == "/gmail/v1/users/me/drafts":
            try:
                draft = STORE.create_draft(self._body().get("message", {}))
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            with STORE.lock:
                STORE.record("POST", path)
                STORE._persist()
            return self._send(200, draft)

        return self._send(404, {"error": f"no route POST {path}"})


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--state-file", default=None)
    parser.add_argument("--columns", default=str(ROOT / "config" / "sheet-columns.json"))
    args = parser.parse_args()
    columns = json.loads(Path(args.columns).read_text())
    global STORE
    STORE = Store(columns, args.state_file)
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"mock-google listening on http://{args.host}:{args.port} (state={args.state_file or 'memory'})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
