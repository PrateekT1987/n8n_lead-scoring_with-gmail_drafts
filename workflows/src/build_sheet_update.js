// After Gmail returns the new draft id, merge draft metadata into the lead's sheet row.
const scored = $('Score Lead (Rules)').first().json;
const draft = $('Parse & Validate Draft').first().json;
const gmailResponse = $input.first().json;
const draftId = gmailResponse.id || gmailResponse.draftId || gmailResponse.draft_id;

if (!draftId) {
  throw new Error(`Gmail draft response did not include an id. Keys: ${Object.keys(gmailResponse || {}).join(', ')}`);
}

const fields = {
  ...scored.sheet_fields,
  draft_status: 'drafted_for_review',
  draft_id: String(draftId),
  draft_subject: draft.subject,
  draft_created_at: new Date().toISOString(),
};
const columns = scored.sheet_columns;
const values = columns.map((column) => fields[column]);
const flat = {};
for (const column of columns) flat[column] = fields[column];

return [{
  json: {
    ...flat, // flattened so the Google Sheets node can auto-map directly
    sheet_columns: columns,
    sheet_values: values,
    tier: scored.tier,
    score: scored.score,
    score_reasons_list: scored.score_reasons_list,
  },
}];
