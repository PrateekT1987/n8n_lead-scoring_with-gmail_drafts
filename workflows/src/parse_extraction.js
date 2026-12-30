// Validate the extraction LLM's JSON before any rule or Google write touches it.
const lead = $('Normalize & Validate Input').first().json;
const response = $input.first().json;

function textOf(content) {
  if (typeof content === 'string') return content;
  if (Array.isArray(content)) return content.map((part) => part.text || part.content || '').join('');
  return '';
}

function parseJsonObject(raw) {
  let s = textOf(raw).trim();
  s = s.replace(/<think>[\s\S]*?<\/think>/gi, '').trim();
  s = s.replace(/^```(?:json)?\s*/i, '').replace(/\s*```$/i, '').trim();
  try {
    return JSON.parse(s);
  } catch (firstError) {
    const start = s.indexOf('{');
    const end = s.lastIndexOf('}');
    if (start >= 0 && end > start) {
      try {
        return JSON.parse(s.slice(start, end + 1));
      } catch (secondError) {
        // fall through to the descriptive error below
      }
    }
    throw new Error(`Extraction LLM did not return valid JSON: ${s.slice(0, 240)}`);
  }
}

const content = response?.choices?.[0]?.message?.content;
if (!textOf(content).trim()) {
  throw new Error(`Extraction LLM returned no content. Response keys: ${Object.keys(response || {}).join(', ')}`);
}

const x = parseJsonObject(content);
const warnings = [];
const clean = (value, max) => (value === undefined || value === null ? '' : String(value).replace(/\s+/g, ' ').trim().slice(0, max));

let name = clean(x.name, 100);
if (!name || /@/.test(name) || name.toLowerCase() === 'unknown') {
  name = lead.name_hint || 'Unknown';
  if (!lead.name_hint) warnings.push('name missing from extraction');
}
let company = clean(x.company, 120);
if (!company || company.toLowerCase() === 'n/a') company = lead.company_hint || 'Not provided';

let need = clean(x.need, 320);
if (!need) {
  need = lead.message.slice(0, 280);
  warnings.push('need missing from extraction; used message excerpt');
}

// Budget: accept a number or a messy numeric string, but never trust a negative/NaN value.
let budgetAmount = null;
if (typeof x.budget_amount === 'number' && Number.isFinite(x.budget_amount)) {
  budgetAmount = Math.round(x.budget_amount);
} else if (typeof x.budget_amount === 'string') {
  const parsed = Number(x.budget_amount.replace(/[^0-9.]/g, ''));
  if (Number.isFinite(parsed)) budgetAmount = Math.round(parsed);
}
if (budgetAmount !== null && budgetAmount <= 0) budgetAmount = null;

const budgetRaw = clean(x.budget_raw, 160) || (budgetAmount ? `$${budgetAmount.toLocaleString('en-US')}` : 'Not stated');
let currency = clean(x.budget_currency, 3).toUpperCase();
if (!/^[A-Z]{3}$/.test(currency)) currency = 'USD';

// Timeline: accept only a sane integer; otherwise treat as unknown so it scores conservatively.
let timelineDays = null;
if (typeof x.timeline_days === 'number' && Number.isFinite(x.timeline_days)) {
  timelineDays = Math.round(x.timeline_days);
} else if (typeof x.timeline_days === 'string' && x.timeline_days.trim() !== '') {
  const parsed = Number(x.timeline_days.replace(/[^0-9.-]/g, ''));
  if (Number.isFinite(parsed)) timelineDays = Math.round(parsed);
}
if (timelineDays !== null && (timelineDays < 0 || timelineDays > 3650)) timelineDays = null;

// Small models sometimes fumble week -> day arithmetic. When the raw quote explicitly says "N weeks",
// normalise it deterministically (e.g. "six weeks" = 42 days) instead of trusting the guessed number.
const WEEK_WORDS = { one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10, eleven: 11, twelve: 12 };
const weekMatch = String(x.timeline_raw || '').match(/\b(\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s*(?:business\s+)?weeks?\b/i);
if (weekMatch) {
  const token = weekMatch[1].toLowerCase();
  const weeks = WEEK_WORDS[token] ?? Number(token);
  if (Number.isFinite(weeks) && weeks >= 1 && weeks <= 52) {
    const derivedDays = weeks * 7;
    if (timelineDays !== derivedDays) {
      warnings.push(`timeline_days ${timelineDays} corrected to ${derivedDays} from "${x.timeline_raw}"`);
      timelineDays = derivedDays;
    }
  }
}

// Month names are the other common source of small-model arithmetic errors ("around May", "end of February").
// When the timing quote names exactly one month, compute the date from the submission date deterministically.
const MONTH_NUMBERS = {
  january: 1, february: 2, march: 3, april: 4, may: 5, june: 6,
  july: 7, august: 8, september: 9, october: 10, november: 11, december: 12,
};
const MONTH_PATTERN = '(january|february|march|april|may|june|july|august|september|october|november|december)';
const timelineQuote = String(x.timeline_raw || '');
const monthNamesInQuote = [...new Set(
  [...timelineQuote.matchAll(new RegExp(`\\b${MONTH_PATTERN}\\b`, 'gi'))].map((match) => match[1].toLowerCase()),
)];
let monthDerivedDays = null;
const submittedDate = new Date(lead.submitted_at);
if (monthNamesInQuote.length === 1 && !Number.isNaN(submittedDate.getTime())) {
  const monthName = monthNamesInQuote[0];
  const monthMatch = timelineQuote.match(new RegExp(
    `\\b(?:(?:(?:by|around|in|during|until|starting|from|before|after)\\s+)?(end|mid|early|late)(?:\\s+of\\s+|\\s*[-\\s]\\s*)|(?:around|by|in|during|until|starting|from|before|after)\\s+)?${MONTH_PATTERN}\\b(?:\\s+(\\d{4}))?`, 'i'));
  if (monthMatch && monthMatch[2].toLowerCase() === monthName) {
    const qualifier = (monthMatch[1] || '').toLowerCase();
    const explicitYear = monthMatch[3] ? Number(monthMatch[3]) : null;
    const month = MONTH_NUMBERS[monthName];
    const submittedDay = Date.UTC(
      submittedDate.getUTCFullYear(), submittedDate.getUTCMonth(), submittedDate.getUTCDate());
    const targetFor = (year) => {
      const lastDay = new Date(Date.UTC(year, month, 0)).getUTCDate();
      const day = qualifier === 'end' ? lastDay
        : qualifier === 'mid' ? 15
          : qualifier === 'early' ? 5
            : qualifier === 'late' ? 22 : 1;
      return Date.UTC(year, month - 1, Math.min(day, lastDay));
    };
    let year = explicitYear || submittedDate.getUTCFullYear();
    let target = targetFor(year);
    if (target < submittedDay && !explicitYear) {
      year += 1;
      target = targetFor(year);
    }
    if (target >= submittedDay) {
      monthDerivedDays = Math.round((target - submittedDay) / 86400000);
      if (timelineDays !== monthDerivedDays) {
        warnings.push(`timeline_days ${timelineDays} corrected to ${monthDerivedDays} from "${x.timeline_raw}"`);
        timelineDays = monthDerivedDays;
      }
    }
  }
}

let urgency = clean(x.urgency, 16).toLowerCase();
if (!['high', 'medium', 'low', 'unknown'].includes(urgency)) {
  warnings.push(`urgency "${urgency}" was not recognised`);
  urgency = timelineDays === null ? 'unknown' : timelineDays <= 30 ? 'high' : timelineDays <= 90 ? 'medium' : 'low';
} else if ((weekMatch || monthDerivedDays !== null) && timelineDays !== null) {
  // Keep urgency consistent with a deterministic timing value.
  urgency = timelineDays <= 30 ? 'high' : timelineDays <= 90 ? 'medium' : 'low';
}

let needFit = clean(x.need_fit, 16).toLowerCase();
if (!['high', 'medium', 'low'].includes(needFit)) {
  warnings.push(`need_fit "${needFit}" was not recognised; defaulted to medium`);
  needFit = 'medium';
}

let disqualifier = clean(x.disqualifier, 32).toLowerCase().replace(/[\s-]+/g, '_');
if (!['none', 'student_or_research', 'job_seeker', 'vendor_pitch', 'spam'].includes(disqualifier)) {
  warnings.push(`disqualifier "${disqualifier}" was not recognised; defaulted to none`);
  disqualifier = 'none';
}
if (disqualifier !== 'none') needFit = 'low';

const asList = (value, maxItems, maxLen) => {
  const list = Array.isArray(value) ? value : value ? [value] : [];
  const seen = new Set();
  const out = [];
  for (const entry of list) {
    const item = clean(entry, maxLen);
    if (item && !seen.has(item.toLowerCase())) {
      seen.add(item.toLowerCase());
      out.push(item);
    }
    if (out.length >= maxItems) break;
  }
  return out;
};

const extracted = {
  name,
  company,
  need,
  budget_raw: budgetRaw,
  budget_amount_usd: budgetAmount,
  budget_currency: currency,
  timeline_raw: clean(x.timeline_raw, 160) || 'Not stated',
  timeline_days: timelineDays,
  urgency,
  need_fit: needFit,
  need_fit_reason: clean(x.need_fit_reason, 160),
  disqualifier,
  signals: asList(x.signals, 4, 100),
  missing_info: asList(x.missing_info, 3, 60),
};

return [{
  json: {
    ...lead,
    extracted,
    extraction_warnings: warnings,
  },
}];
