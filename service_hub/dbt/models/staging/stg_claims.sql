select workspace,
       record_id,
       updated_at,
       workspace || '/' || id as claim_key,
       id as claim_id,
       resource ->> 'status' as status,
       resource -> 'identifier' -> 0 ->> 'value' as claim_number,
       {{ reference_id("resource -> 'patient' ->> 'reference'") }} as mrn,
       resource -> 'insurer' -> 'identifier' ->> 'value' as payer_id,
       resource -> 'provider' -> 'identifier' ->> 'value' as provider_npi,
       {{ fhir_date("resource -> 'billablePeriod' ->> 'start'") }} as service_start,
       {{ fhir_date("resource -> 'billablePeriod' ->> 'end'") }} as service_end,
       (select string_agg(diagnosis -> 'diagnosisCodeableConcept' -> 'coding' -> 0 ->> 'code', ', ' order by place)
          from jsonb_array_elements(coalesce(resource -> 'diagnosis', '[]')) with ordinality as listed (diagnosis, place)
       ) as diagnosis_codes,
       (resource -> 'total' ->> 'value')::numeric as total_amount
from {{ source('hub', 'fhir_resources') }}
where resource_type = 'Claim'
