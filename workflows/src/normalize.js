// Normalize common website-form field names into one shape and validate before any AI call.
const incoming = $input.first().json;
let p = incoming.body !== undefined ? incoming.body : incoming;

if (typeof p === 'string') {
  try {
    p = JSON.parse(p);
  } catch (jsonError) {
    p = Object.fromEntries(new URLSearchParams(p).entries());
  }
}

const pick = (keys, max = 5000) => {
  for (const key of keys) {
    const value = p && p[key];
    if (value !== undefined && value !== null && String(value).trim() !== '') {
      return String(value).trim().slice(0, max);
    }
  }
  return '';
};

if (!p || typeof p !== 'object' || Array.isArray(p)) {
  p = {};
}

const email = pick(['email', 'email_address', 'work_email', 'workEmail'], 254).toLowerCase();
const message = pick(['message', 'project_details', 'projectDetails', 'requirements', 'need', 'project', 'details', 'comments'], 5000);
const name = pick(['name', 'full_name', 'fullName', 'contact_name', 'contactName'], 160);
const company = pick(['company', 'company_name', 'companyName', 'organization', 'organisation'], 160);
const phone = pick(['phone', 'phone_number', 'phoneNumber', 'mobile'], 60);
const budgetHint = pick(['budget', 'budget_range', 'budgetRange', 'estimated_budget', 'estimatedBudget'], 160);
const source = (pick(['source', 'form_id', 'formId', 'form_name'], 80) || 'website_form').replace(/[^\w .:/-]/g, '').slice(0, 80);

const errors = [];
if (!email || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) errors.push('A valid email is required.');
if (!message || message.length < 10) errors.push('A message of at least 10 characters is required.');
if (message.length > 5000) errors.push('Message is too long (maximum 5000 characters).');

let submittedAt = pick(['submitted_at', 'submittedAt', 'timestamp'], 40);
let parsedDate = submittedAt ? new Date(submittedAt) : null;
if (!parsedDate || Number.isNaN(parsedDate.getTime())) {
  submittedAt = new Date().toISOString();
}

let suppliedId = pick(['submission_id', 'submissionId'], 80).replace(/[^a-zA-Z0-9_-]/g, '_');
if (!suppliedId) {
  // Small deterministic suffix so the same email + message keeps a stable short hash.
  let hash = 2166136261;
  for (const ch of `${email}|${message}`) {
    hash ^= ch.charCodeAt(0);
    hash = Math.imul(hash, 16777619);
  }
  suppliedId = `lead_${Date.now().toString(36)}_${(hash >>> 0).toString(36)}`;
}

return [{
  json: {
    valid: errors.length === 0,
    error_body: errors.length ? { ok: false, error: errors.join(' '), errors } : null,
    lead_id: suppliedId,
    submitted_at: submittedAt,
    email,
    name_hint: name,
    company_hint: company,
    phone,
    budget_hint: budgetHint,
    source,
    message,
  },
}];
