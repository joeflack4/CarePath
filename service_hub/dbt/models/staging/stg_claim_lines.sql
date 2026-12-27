select claim.workspace,
       claim.record_id,
       claim.updated_at,
       claim.workspace || '/' || claim.id || '/' || (item ->> 'sequence') as line_key,
       claim.workspace || '/' || claim.id as claim_key,
       claim.id as claim_id,
       (item ->> 'sequence')::integer as line_number,
       item -> 'productOrService' -> 'coding' -> 0 ->> 'code' as procedure_code,
       {{ fhir_date("item ->> 'servicedDate'") }} as serviced_date,
       (item -> 'quantity' ->> 'value')::numeric as quantity,
       (item -> 'net' ->> 'value')::numeric as amount
from {{ source('hub', 'fhir_resources') }} as claim
cross join lateral jsonb_array_elements(coalesce(claim.resource -> 'item', '[]')) as lines (item)
where claim.resource_type = 'Claim'
