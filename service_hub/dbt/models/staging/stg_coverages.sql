select workspace,
       record_id,
       updated_at,
       workspace || '/' || id as coverage_key,
       id as coverage_id,
       resource ->> 'status' as status,
       resource ->> 'subscriberId' as member_id,
       {{ reference_id("resource -> 'beneficiary' ->> 'reference'") }} as mrn,
       resource -> 'payor' -> 0 -> 'identifier' ->> 'value' as payer_id,
       resource -> 'payor' -> 0 ->> 'display' as payer_name,
       {{ fhir_date("resource -> 'period' ->> 'start'") }} as start_date,
       {{ fhir_date("resource -> 'period' ->> 'end'") }} as end_date
from {{ source('hub', 'fhir_resources') }}
where resource_type = 'Coverage'
