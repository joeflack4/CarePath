select lines.line_key, lines.claim_key, lines.workspace, lines.record_id, claims.claim_number, claims.mrn, claims.payer_id,
       claims.status as claim_status, claims.coverage_status, lines.line_number, lines.procedure_code, lines.serviced_date,
       lines.quantity, lines.amount
from {{ ref('stg_claim_lines') }} as lines
join {{ ref('fct_claims') }} as claims using (claim_key)
