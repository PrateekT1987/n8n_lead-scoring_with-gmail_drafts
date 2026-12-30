// Deterministic scoring. The LLM never chooses the tier: change RULES here to match your own playbook.
const RULES = {
  budgetBands: [
    { min: 25000, points: 55, label: '$25,000+', band: '25k_plus' },
    { min: 10000, points: 40, label: '$10,000-$24,999', band: '10k_to_25k' },
    { min: 5000, points: 25, label: '$5,000-$9,999', band: '5k_to_10k' },
    { min: 1, points: 10, label: 'Under $5,000', band: 'under_5k' },
  ],
  timelineBands: [
    { maxDays: 30, points: 25, label: 'Within 30 days', band: 'within_30_days' },
    { maxDays: 90, points: 15, label: '31-90 days', band: '31_to_90_days' },
    { maxDays: Infinity, points: 5, label: 'Over 90 days', band: 'over_90_days' },
  ],
  urgencyFallback: { high: 20, medium: 12, low: 5, unknown: 0 },
  fitPoints: { high: 20, medium: 12, low: 4 },
  hot: { minScore: 70, minBudget: 10000, maxTimelineDays: 90, allowedFit: ['high', 'medium'] },
  warmMinScore: 40,
  hardDisqualifiers: ['student_or_research', 'job_seeker', 'vendor_pitch', 'spam'],
};

// Keep in sync with config/sheet-columns.json (this array drives both sheet writes).
const SHEET_COLUMNS = [
  'received_at', 'lead_id', 'tier', 'score', 'name', 'email', 'company', 'phone', 'need',
  'budget_raw', 'budget_amount_usd', 'timeline_raw', 'timeline_days', 'urgency', 'need_fit',
  'score_reasons', 'signals', 'missing_info', 'source', 'disqualifier',
  'draft_status', 'draft_id', 'draft_subject', 'draft_created_at',
];

const lead = $input.first().json;
const x = lead.extracted;
const money = (n) => `$${Number(n).toLocaleString('en-US')}`;

// --- Budget (max 55) ---
const budgetBand = RULES.budgetBands.find((band) => x.budget_amount_usd !== null && x.budget_amount_usd >= band.min)
  || { points: 0, label: 'Not stated', band: 'unknown' };
const budget = {
  points: budgetBand.points,
  max: 55,
  band: budgetBand.band,
  label: budgetBand.label,
  reason: x.budget_amount_usd === null
    ? 'Budget: not stated -> 0/55'
    : `Budget: ${money(x.budget_amount_usd)} -> ${budgetBand.points}/55 (${budgetBand.label})`,
};

// --- Timeline (max 25) ---
let timeline;
if (x.timeline_days !== null) {
  const band = RULES.timelineBands.find((item) => x.timeline_days <= item.maxDays);
  timeline = {
    points: band.points,
    max: 25,
    band: band.band,
    label: band.label,
    reason: `Timeline: ${x.timeline_days} days -> ${band.points}/25 (${band.label})`,
  };
} else {
  const points = RULES.urgencyFallback[x.urgency] ?? 0;
  timeline = {
    points,
    max: 25,
    band: 'unknown',
    label: 'No timeline',
    reason: `Timeline: not stated; urgency ${x.urgency} -> ${points}/25`,
  };
}

// --- Need fit (max 20) ---
const fitPoints = RULES.fitPoints[x.need_fit] ?? 4;
const fit = {
  points: fitPoints,
  max: 20,
  label: x.need_fit,
  reason: `Need fit: ${x.need_fit} -> ${fitPoints}/20`,
};

const score = Math.max(0, Math.min(100, budget.points + timeline.points + fit.points));
const disqualified = RULES.hardDisqualifiers.includes(x.disqualifier);
const hotGate = {
  score: score >= RULES.hot.minScore,
  budget: x.budget_amount_usd !== null && x.budget_amount_usd >= RULES.hot.minBudget,
  timeline: x.timeline_days !== null && x.timeline_days <= RULES.hot.maxTimelineDays,
  fit: RULES.hot.allowedFit.includes(x.need_fit),
};
const isHot = !disqualified && Object.values(hotGate).every(Boolean);

let tier;
const tierReasons = [];
if (disqualified) {
  tier = 'Cold';
  tierReasons.push(`Hard disqualifier: ${x.disqualifier}`);
} else if (isHot) {
  tier = 'Hot';
  tierReasons.push(`Hot gate met: score ${score} >= ${RULES.hot.minScore}, budget >= ${money(RULES.hot.minBudget)}, timeline <= ${RULES.hot.maxTimelineDays} days, fit ${x.need_fit}`);
} else if (score >= RULES.warmMinScore) {
  tier = 'Warm';
  if (!hotGate.score) tierReasons.push(`Not Hot: score ${score} is below ${RULES.hot.minScore}`);
  if (!hotGate.budget) tierReasons.push(`Not Hot: budget is below ${money(RULES.hot.minBudget)} or not stated`);
  if (!hotGate.timeline) tierReasons.push(`Not Hot: timeline is missing or over ${RULES.hot.maxTimelineDays} days`);
  if (!hotGate.fit) tierReasons.push('Not Hot: need fit is low');
} else {
  tier = 'Cold';
  tierReasons.push(`Cold: score ${score} is below the Warm threshold of ${RULES.warmMinScore}`);
}

const scoreReasons = [budget.reason, timeline.reason, fit.reason, ...tierReasons];

const sheetFields = {
  received_at: lead.submitted_at,
  lead_id: lead.lead_id,
  tier,
  score,
  name: x.name,
  email: lead.email,
  company: x.company,
  phone: lead.phone || '',
  need: x.need,
  budget_raw: x.budget_raw,
  budget_amount_usd: x.budget_amount_usd,
  timeline_raw: x.timeline_raw,
  timeline_days: x.timeline_days,
  urgency: x.urgency,
  need_fit: x.need_fit,
  score_reasons: scoreReasons.join('; '),
  signals: x.signals.join('; '),
  missing_info: x.missing_info.join('; '),
  source: lead.source,
  disqualifier: x.disqualifier,
  draft_status: 'pending_creation',
  draft_id: '',
  draft_subject: '',
  draft_created_at: '',
};

return [{
  json: {
    ...sheetFields,
    // Extra context for later nodes (not written to the sheet because the sheet nodes ignore extra keys).
    submitted_at: lead.submitted_at,
    budget_currency: x.budget_currency,
    need_fit_reason: x.need_fit_reason,
    extracted: x,
    extraction_warnings: lead.extraction_warnings,
    breakdown: { budget, timeline, fit },
    tier_reasons: tierReasons,
    score_reasons_list: scoreReasons,
    sheet_columns: SHEET_COLUMNS,
    sheet_fields: sheetFields,
    sheet_values: SHEET_COLUMNS.map((column) => sheetFields[column]),
  },
}];
