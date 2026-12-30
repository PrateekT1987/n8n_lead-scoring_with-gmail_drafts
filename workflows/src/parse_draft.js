// Validate the draft LLM's JSON and turn it into exactly what the Gmail draft node needs.
const lead = $('Score Lead (Rules)').first().json;
const response = $input.first().json;

function textOf(content) {
  if (typeof content === 'string') return content;
  if (Array.isArray(content)) return content.map((part) => part.text || part.content || '').join('');
  return '';
}

function parseJsonObject(raw) {
  let s = textOf(raw).trim();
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
    throw new Error(`Draft LLM did not return valid JSON: ${s.slice(0, 240)}`);
  }
}

const content = response?.choices?.[0]?.message?.content;
if (!textOf(content).trim()) {
  throw new Error(`Draft LLM returned no content. Response keys: ${Object.keys(response || {}).join(', ')}`);
}
const draft = parseJsonObject(content);

let subject = String(draft.subject ?? '').replace(/\s+/g, ' ').trim();
subject = subject.replace(/^subject\s*:\s*/i, '').replace(/^["']|["']$/g, '').slice(0, 120);
let body = String(draft.body ?? '').replace(/\r\n/g, '\n').trim();
body = body.replace(/^["']|["']$/g, '').trim();

if (subject.length < 4) throw new Error('Draft LLM returned an empty or too-short subject.');
if (body.length < 80) throw new Error('Draft LLM returned an empty or too-short body.');
if (body.length > 6000) body = body.slice(0, 6000);

return [{
  json: {
    lead_id: lead.lead_id,
    tier: lead.tier,
    to: lead.email,
    subject,
    body,
  },
}];
