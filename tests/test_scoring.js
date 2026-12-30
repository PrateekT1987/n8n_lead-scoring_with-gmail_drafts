#!/usr/bin/env node
// Deterministic checks for the scoring Code node and the extraction week normaliser.
// No n8n, network, or LLM needed. Run: node tests/test_scoring.js
const fs = require('fs');
const path = require('path');
const assert = require('assert');

const root = path.resolve(__dirname, '..');
const scoreSrc = fs.readFileSync(path.join(root, 'workflows/src/score_lead.js'), 'utf8');
const parseSrc = fs.readFileSync(path.join(root, 'workflows/src/parse_extraction.js'), 'utf8');

function runScore(extracted, overrides = {}) {
  const lead = {
    submitted_at: '2026-12-30T09:15:00Z',
    lead_id: 'test-lead',
    email: 'lead@example.com',
    phone: '',
    source: 'website_form',
    extraction_warnings: [],
    extracted: {
      name: 'Test Lead',
      company: 'Test Co',
      need: 'A specific business automation project.',
      budget_raw: 'Not stated',
      budget_amount_usd: null,
      budget_currency: 'USD',
      timeline_raw: 'Not stated',
      timeline_days: null,
      urgency: 'unknown',
      need_fit: 'medium',
      need_fit_reason: '',
      disqualifier: 'none',
      signals: [],
      missing_info: [],
      ...extracted,
    },
    ...overrides,
  };
  const $input = { first: () => ({ json: lead }) };
  const $ = () => ({ first: () => ({ json: lead }) });
  return new Function('$input', '$', scoreSrc)($input, $)[0].json;
}

function runParse(content, lead = {}) {
  const response = { choices: [{ message: { content: JSON.stringify(content) } }] };
  const $input = { first: () => ({ json: response }) };
  const $ = () => ({
    first: () => ({
      json: {
        lead_id: 'test-lead',
        submitted_at: '2026-12-30T09:15:00Z',
        email: 'lead@example.com',
        message: 'Original message text long enough.',
        name_hint: '',
        company_hint: '',
        ...lead,
      },
    }),
  });
  return new Function('$input', '$', parseSrc)($input, $)[0].json;
}

let passed = 0;
function test(name, fn) {
  try {
    fn();
    passed += 1;
    console.log(`ok - ${name}`);
  } catch (error) {
    console.error(`FAIL - ${name}`);
    console.error(error.message);
    process.exitCode = 1;
  }
}

// --- The five demo profiles (see docs/scoring-rules.md) ---
test('demo-001: $45k, 42 days, high fit -> Hot 90', () => {
  const out = runScore({ budget_amount_usd: 45000, timeline_days: 42, urgency: 'medium', need_fit: 'high' });
  assert.strictEqual(out.score, 90);
  assert.strictEqual(out.tier, 'Hot');
});

test('demo-002: $30k, 21 days, high fit -> Hot 100', () => {
  const out = runScore({ budget_amount_usd: 30000, timeline_days: 21, urgency: 'high', need_fit: 'high' });
  assert.strictEqual(out.score, 100);
  assert.strictEqual(out.tier, 'Hot');
});

test('demo-003: $12k, >90 days, high fit -> Warm 65', () => {
  const out = runScore({ budget_amount_usd: 12000, timeline_days: 122, urgency: 'low', need_fit: 'high' });
  assert.strictEqual(out.score, 65);
  assert.strictEqual(out.tier, 'Warm');
});

test('demo-004: $6k, 60 days, high fit -> Warm 60', () => {
  const out = runScore({ budget_amount_usd: 6000, timeline_days: 60, urgency: 'medium', need_fit: 'high' });
  assert.strictEqual(out.score, 60);
  assert.strictEqual(out.tier, 'Warm');
});

test('demo-005: no budget/timeline, research disqualifier -> Cold 4', () => {
  const out = runScore({ budget_amount_usd: null, timeline_days: null, need_fit: 'low', disqualifier: 'student_or_research' });
  assert.strictEqual(out.score, 4);
  assert.strictEqual(out.tier, 'Cold');
  assert.ok(out.score_reasons_list.some((reason) => reason.includes('Hard disqualifier: student_or_research')));
});

// --- Hot gate edge cases ---
test('no stated budget cannot be Hot even with urgent timeline and high fit (Warm 45)', () => {
  const out = runScore({ budget_amount_usd: null, timeline_days: 21, urgency: 'high', need_fit: 'high' });
  assert.strictEqual(out.score, 45);
  assert.strictEqual(out.tier, 'Warm');
});

test('large budget with no timeline scores 95 via urgency fallback but stays Warm', () => {
  const out = runScore({ budget_amount_usd: 50000, timeline_days: null, urgency: 'high', need_fit: 'high' });
  assert.strictEqual(out.score, 95);
  assert.strictEqual(out.tier, 'Warm');
});

test('timeline over 90 days cannot be Hot even with top budget and fit (Warm 80)', () => {
  const out = runScore({ budget_amount_usd: 45000, timeline_days: 91, urgency: 'low', need_fit: 'high' });
  assert.strictEqual(out.score, 80);
  assert.strictEqual(out.tier, 'Warm');
});

test('low need fit cannot be Hot even with top budget and urgent timeline (Warm 84)', () => {
  const out = runScore({ budget_amount_usd: 45000, timeline_days: 21, urgency: 'high', need_fit: 'low' });
  assert.strictEqual(out.score, 84);
  assert.strictEqual(out.tier, 'Warm');
});

test('hard disqualifier forces Cold regardless of points', () => {
  const out = runScore({ budget_amount_usd: 100000, timeline_days: 7, urgency: 'high', need_fit: 'low', disqualifier: 'vendor_pitch' });
  assert.strictEqual(out.score, 84);
  assert.strictEqual(out.tier, 'Cold');
});

test('budget just under $10k with otherwise perfect profile is Warm 70, not Hot', () => {
  const out = runScore({ budget_amount_usd: 9999, timeline_days: 21, urgency: 'high', need_fit: 'high' });
  assert.strictEqual(out.score, 70);
  assert.strictEqual(out.tier, 'Warm');
});

test('budget of exactly $10k can be Hot when score >= 70', () => {
  const out = runScore({ budget_amount_usd: 10000, timeline_days: 30, urgency: 'high', need_fit: 'high' });
  assert.strictEqual(out.score, 85);
  assert.strictEqual(out.tier, 'Hot');
});

test('timeline of exactly 90 days can be Hot with medium fit ($25k -> Hot 82)', () => {
  const out = runScore({ budget_amount_usd: 25000, timeline_days: 90, urgency: 'medium', need_fit: 'medium' });
  assert.strictEqual(out.score, 82);
  assert.strictEqual(out.tier, 'Hot');
});

test('$25k, 30 days, high fit is Hot 100', () => {
  const out = runScore({ budget_amount_usd: 25000, timeline_days: 30, urgency: 'high', need_fit: 'high' });
  assert.strictEqual(out.score, 100);
  assert.strictEqual(out.tier, 'Hot');
});

test('timeline 91 days with $25k, high fit is Warm 80 (not Hot)', () => {
  const out = runScore({ budget_amount_usd: 25000, timeline_days: 91, urgency: 'low', need_fit: 'high' });
  assert.strictEqual(out.score, 80);
  assert.strictEqual(out.tier, 'Warm');
});

test('score components are recorded for transparency', () => {
  const out = runScore({ budget_amount_usd: 45000, timeline_days: 42, urgency: 'medium', need_fit: 'high' });
  assert.deepStrictEqual(out.breakdown.budget.points, 55);
  assert.deepStrictEqual(out.breakdown.timeline.points, 15);
  assert.deepStrictEqual(out.breakdown.fit.points, 20);
  assert.strictEqual(out.sheet_fields.draft_status, 'pending_creation');
  assert.strictEqual(out.sheet_values.length, 24);
});

// --- Extraction week normalisation ---
const baseExtraction = {
  name: 'Maya Chen',
  company: 'Northstar Retail Group',
  need: 'AI email triage assistant.',
  budget_raw: '$45,000',
  budget_amount: 45000,
  budget_currency: 'USD',
  timeline_raw: 'in about six weeks',
  timeline_days: 21,
  urgency: 'medium',
  need_fit: 'high',
  disqualifier: 'none',
  signals: [],
  missing_info: [],
};

test('parse: "six weeks" is normalised to 42 days even when the LLM says 21', () => {
  const out = runParse(baseExtraction);
  assert.strictEqual(out.extracted.timeline_days, 42);
  assert.ok(out.extraction_warnings.some((w) => w.includes('corrected to 42')));
});

test('parse: a 30-day urgency is upgraded to high when the quoted weeks normalise to <=30 days', () => {
  const out = runParse({ ...baseExtraction, timeline_raw: 'within three weeks', timeline_days: 21, urgency: 'medium' });
  assert.strictEqual(out.extracted.timeline_days, 21);
  assert.strictEqual(out.extracted.urgency, 'high');
});

test('parse: "around May" is normalised from the submission date (122 days, not 90)', () => {
  const out = runParse({ ...baseExtraction, timeline_raw: 'around May', timeline_days: 90, urgency: 'medium' });
  assert.strictEqual(out.extracted.timeline_days, 122);
  assert.strictEqual(out.extracted.urgency, 'low');
  assert.ok(out.extraction_warnings.some((w) => w.includes('corrected to 122')));
});

test('parse: month qualifiers and optional years are honoured', () => {
  const endFeb = runParse({ ...baseExtraction, timeline_raw: 'by end of February', timeline_days: 90, urgency: 'medium' });
  assert.strictEqual(endFeb.extracted.timeline_days, 60); // 2026-12-30 -> 2027-02-28
  assert.strictEqual(endFeb.extracted.urgency, 'medium');
  const explicit = runParse({ ...baseExtraction, timeline_raw: 'in March 2027', timeline_days: 10, urgency: 'high' });
  assert.strictEqual(explicit.extracted.timeline_days, 61); // 2026-12-30 -> 2027-03-01
});

test('parse: a month already in the past rolls to next year, explicit past year is ignored', () => {
  const rolled = runParse({ ...baseExtraction, timeline_raw: 'around March', timeline_days: 10, urgency: 'high' });
  assert.strictEqual(rolled.extracted.timeline_days, 61);
  const past = runParse({ ...baseExtraction, timeline_raw: 'around March 2025', timeline_days: 10, urgency: 'high' });
  assert.strictEqual(past.extracted.timeline_days, 10); // no positive future date; leave model value
});

test('parse: explicit non-month timings are not altered', () => {
  const out = runParse({ ...baseExtraction, timeline_raw: 'next quarter', timeline_days: 90, urgency: 'medium' });
  assert.strictEqual(out.extracted.timeline_days, 90);
  assert.strictEqual(out.extracted.urgency, 'medium');
});

test('parse: disqualifier forces need_fit low and invalid enums are sanitised', () => {
  const out = runParse({ ...baseExtraction, timeline_raw: 'Not stated', timeline_days: null, urgency: 'whenever', need_fit: 'great', disqualifier: 'Academic Research' });
  assert.strictEqual(out.extracted.disqualifier, 'none'); // unrecognised -> default none
  assert.strictEqual(out.extracted.urgency, 'unknown');
  assert.strictEqual(out.extracted.need_fit, 'medium'); // unrecognised fit defaults to medium
  const out2 = runParse({ ...baseExtraction, disqualifier: 'vendor_pitch', need_fit: 'high' });
  assert.strictEqual(out2.extracted.need_fit, 'low');
  assert.strictEqual(out2.extracted.disqualifier, 'vendor_pitch');
});

test('parse: code fences around JSON are tolerated', () => {
  const raw = '```json\n' + JSON.stringify(baseExtraction) + '\n```';
  const $input = { first: () => ({ json: { choices: [{ message: { content: raw } }] } }) };
  const $ = () => ({ first: () => ({ json: { message: 'Original message text long enough.', lead_id: 'x', email: 'a@b.com' } }) });
  const out = new Function('$input', '$', parseSrc)($input, $)[0].json;
  assert.strictEqual(out.extracted.timeline_days, 42);
});

test('parse: non-JSON output throws so the workflow stops before scoring', () => {
  const $input = { first: () => ({ json: { choices: [{ message: { content: 'I cannot help with that.' } }] } }) };
  const $ = () => ({ first: () => ({ json: { message: 'Original message text long enough.', lead_id: 'x', email: 'a@b.com' } }) });
  assert.throws(() => new Function('$input', '$', parseSrc)($input, $), /did not return valid JSON/);
});

console.log(`\n${passed} scoring/parser checks passed`);
