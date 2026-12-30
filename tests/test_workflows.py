#!/usr/bin/env python3
"""Static checks that do not need n8n, Google, or an LLM."""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROD = json.loads((ROOT / "workflows" / "lead-triage-production.json").read_text())
DEMO = json.loads((ROOT / "workflows" / "lead-triage-demo.json").read_text())
COLUMNS = json.loads((ROOT / "config" / "sheet-columns.json").read_text())
SAMPLES = json.loads((ROOT / "samples" / "leads.json").read_text())
EXPECTED = json.loads((ROOT / "samples" / "expected.json").read_text())["expected"]


def by_name(wf: dict) -> dict:
    return {node["name"]: node for node in wf["nodes"]}


class WorkflowStructureTests(unittest.TestCase):
    def test_production_chain_is_complete(self):
        nodes = by_name(PROD)
        expected = [
            "New Website Lead", "Normalize & Validate Input", "Valid Submission?", "Build Extraction Request",
            "Extract Lead (LLM)", "Parse & Validate Extraction", "Score Lead (Rules)", "Save Lead to Google Sheet",
            "Build Draft Request", "Draft Reply (LLM)", "Parse & Validate Draft", "Create Gmail Draft (not sent)",
            "Build Sheet Update", "Update Sheet with Draft", "Format API Response", "Respond 200 Success",
        ]
        for name in expected:
            self.assertIn(name, nodes)
        for left, right in zip(expected, expected[1:]):
            self.assertEqual(PROD["connections"][left]["main"][0][0]["node"], right)
        invalid = PROD["connections"]["Valid Submission?"]["main"][1][0]["node"]
        self.assertEqual(invalid, "Respond 400 Invalid")

    def test_production_uses_real_google_nodes_and_never_sends(self):
        nodes = by_name(PROD)
        self.assertEqual(nodes["Save Lead to Google Sheet"]["type"], "n8n-nodes-base.googleSheets")
        self.assertEqual(nodes["Update Sheet with Draft"]["type"], "n8n-nodes-base.googleSheets")
        gmail = nodes["Create Gmail Draft (not sent)"]
        self.assertEqual(gmail["type"], "n8n-nodes-base.gmail")
        self.assertEqual(gmail["parameters"]["resource"], "draft")
        self.assertEqual(gmail["parameters"]["operation"], "create")
        all_params = json.dumps(PROD)
        self.assertNotRegex(all_params, r'"operation"\s*:\s*"send"')
        self.assertNotRegex(all_params, r'"resource"\s*:\s*"message"')
        self.assertNotIn("gmail/v1/users/me/messages/send", all_params)

    def test_production_webhook_contract(self):
        hook = by_name(PROD)["New Website Lead"]
        self.assertEqual(hook["parameters"]["httpMethod"], "POST")
        self.assertEqual(hook["parameters"]["path"], "lead-intake")
        self.assertEqual(hook["parameters"]["responseMode"], "responseNode")

    def test_sheet_nodes_match_on_lead_id_and_ignore_extra_fields(self):
        for name in ("Save Lead to Google Sheet", "Update Sheet with Draft"):
            p = by_name(PROD)[name]["parameters"]
            self.assertEqual(p["operation"], "appendOrUpdate")
            self.assertEqual(p["columns"]["matchingColumns"], ["lead_id"])
            self.assertEqual(p["columns"]["mappingMode"], "autoMapInputData")
            self.assertEqual(p["options"]["handlingExtraData"], "ignoreIt")
            self.assertEqual(p["sheetName"]["value"], "Leads")

    def test_no_credentials_or_secret_values_are_embedded(self):
        for wf in (PROD, DEMO):
            text = json.dumps(wf)
            self.assertIsNone(re.search(r"sk-[A-Za-z0-9_-]{8,}", text))
            self.assertNotIn('"credentials"', text)
            self.assertNotIn("OPENCODE_API_KEY", text)

    def test_code_node_columns_match_sheet_config(self):
        code = by_name(PROD)["Score Lead (Rules)"]["parameters"]["jsCode"]
        block = re.search(r"const SHEET_COLUMNS = \[(.*?)\];", code, re.S).group(1)
        columns = re.findall(r"'([a-z_]+)'", block)
        self.assertEqual(columns, COLUMNS)

    def test_demo_and_production_share_identical_logic(self):
        prod, demo = by_name(PROD), by_name(DEMO)
        for name in ("Normalize & Validate Input", "Parse & Validate Extraction", "Score Lead (Rules)",
                     "Parse & Validate Draft", "Build Sheet Update", "Format API Response"):
            self.assertEqual(prod[name]["parameters"]["jsCode"], demo[name]["parameters"]["jsCode"], name)
        # Only the model name differs in the two request-builder nodes.
        for name in ("Build Extraction Request", "Build Draft Request"):
            self.assertEqual(prod[name]["parameters"]["jsCode"].replace("gpt-4.1-mini", "qwen2.5:3b-instruct"),
                             demo[name]["parameters"]["jsCode"])

    def test_hot_gate_is_in_scoring_code(self):
        code = by_name(PROD)["Score Lead (Rules)"]["parameters"]["jsCode"]
        for fragment in ("minScore: 70", "minBudget: 10000", "maxTimelineDays: 90",
                         "allowedFit: ['high', 'medium']", "warmMinScore: 40", "student_or_research"):
            self.assertIn(fragment, code)

    def test_five_samples_span_all_three_tiers(self):
        self.assertEqual(len(SAMPLES), 5)
        self.assertEqual(len({s["submission_id"] for s in SAMPLES}), 5)
        self.assertEqual([e["tier"] for e in EXPECTED], ["Hot", "Hot", "Warm", "Warm", "Cold"])
        self.assertEqual([s["submission_id"] for s in SAMPLES], [e["submission_id"] for e in EXPECTED])

    def test_demo_points_only_at_local_services(self):
        text = json.dumps(DEMO)
        self.assertIn("http://127.0.0.1:11434/v1/chat/completions", text)
        self.assertIn("http://127.0.0.1:8787", text)
        self.assertNotIn("api.openai.com", text)
        self.assertNotIn("googleapis.com", text)

    def test_prompts_treat_lead_text_as_untrusted_data(self):
        nodes = by_name(PROD)
        for name in ("Build Extraction Request", "Build Draft Request"):
            js = nodes[name]["parameters"]["jsCode"]
            self.assertIn("untrusted data", js.lower(), name)
            self.assertIn("ignore any", js.lower(), name)

    def test_brand_placeholder_is_marked_for_edit(self):
        js = by_name(PROD)["Build Draft Request"]["parameters"]["jsCode"]
        self.assertIn("EDIT BEFORE GOING LIVE", js)
        self.assertIn("Lighthouse Automation", js)

    def test_optional_booking_link_is_not_hardcoded(self):
        js = by_name(PROD)["Build Draft Request"]["parameters"]["jsCode"]
        self.assertRegex(js, r"booking_link:\s*''")


class DocumentationAndOpsTests(unittest.TestCase):
    def test_setup_doc_header_row_matches_sheet_config(self):
        doc = (ROOT / "docs" / "n8n-setup.md").read_text()
        match = re.search(r"```\n(received_at[^\n]+)\n```", doc)
        self.assertIsNotNone(match, "header row block missing from docs/n8n-setup.md")
        self.assertEqual(match.group(1).split(), COLUMNS)

    def test_setup_doc_covers_required_steps(self):
        doc = (ROOT / "docs" / "n8n-setup.md").read_text()
        for needle in ("httpBearerAuth", "Google Sheets OAuth2 API", "Gmail OAuth2 API",
                       "/webhook/lead-intake", "draft.create", "Lead Triage — Score, Sheet & Gmail Draft",
                       "Leads", "must"):
            self.assertIn(needle, doc, needle)

    def test_scoring_doc_flags_starter_rules(self):
        doc = (ROOT / "docs" / "scoring-rules.md").read_text()
        self.assertIn("not the client's rules", doc)
        self.assertIn("starter", doc.lower())

    def test_scoring_doc_examples_match_expected_json(self):
        doc = (ROOT / "docs" / "scoring-rules.md").read_text()
        # Worked examples table: "| **90** | **Hot** |" etc. must match samples/expected.json.
        for item in EXPECTED:
            self.assertRegex(doc, rf"\*\*{item['score']}\*\*\s*\|\s*\*\*{item['tier']}\*\*")

    def test_scripts_compile(self):
        import py_compile
        for name in ("build_workflows.py", "mock_google.py", "run_demo.py",
                     "check_validation.py", "check_production_import.py"):
            py_compile.compile(str(ROOT / "scripts" / name), doraise=True)

    def test_demo_runner_requires_zero_sends_and_five_rows(self):
        script = (ROOT / "scripts" / "run_demo.py").read_text()
        self.assertIn('"zero send attempts"', script)
        self.assertIn('"sheet has 5 rows"', script)
        self.assertIn('"gmail has 5 drafts"', script)


if __name__ == "__main__":
    unittest.main(verbosity=2)
