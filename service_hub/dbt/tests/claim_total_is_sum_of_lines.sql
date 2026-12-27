select claim.workspace, claim.record_id, claim.claim_number, claim.total_amount, sum(line.amount) as sum_of_lines
from {{ ref('stg_claims') }} as claim
left join {{ ref('stg_claim_lines') }} as line using (claim_key)
group by claim.workspace, claim.record_id, claim.claim_number, claim.total_amount
having claim.total_amount is distinct from sum(line.amount)
