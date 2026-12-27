-- Only warns: the claim stays, and someone may want to look. Voided claims don't matter
select workspace, record_id, claim_number, payer_id, service_start, coverage_status
from {{ ref('fct_claims') }}
where status = 'active' and coverage_status <> 'active'
