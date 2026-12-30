// Final webhook response. Keep it small: the full draft lives in Gmail, not in the HTTP response.
const updated = $('Build Sheet Update').first().json;
const sheetResult = $input.first().json;

return [{
  json: {
    ok: true,
    lead_id: updated.lead_id,
    tier: updated.tier,
    score: updated.score,
    score_reasons: updated.score_reasons_list,
    lead: {
      name: updated.name,
      company: updated.company,
      email: updated.email,
      need: updated.need,
      budget_usd: updated.budget_amount_usd,
      timeline_days: updated.timeline_days,
      need_fit: updated.need_fit,
    },
    draft: {
      id: updated.draft_id,
      subject: updated.draft_subject,
    },
    sheet: {
      sheet: 'Leads',
      row: sheetResult.row_number ?? null,
      updated_range: sheetResult.updatedRange || sheetResult.updates?.updatedRange || null,
    },
    human_review_required: true,
    next_step: 'Open Gmail > Drafts, review the reply, then send it manually.',
  },
}];
