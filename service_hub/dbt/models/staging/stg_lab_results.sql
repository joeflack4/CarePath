select workspace,
       record_id,
       updated_at,
       workspace || '/' || id as result_key,
       id as result_id,
       {{ reference_id("resource -> 'subject' ->> 'reference'") }} as mrn,
       resource -> 'code' -> 'coding' -> 0 ->> 'code' as loinc_code,
       (resource -> 'valueQuantity' ->> 'value')::numeric as value,
       resource -> 'valueQuantity' ->> 'unit' as unit,
       resource ->> 'status' as status,
       {{ fhir_date("resource ->> 'effectiveDateTime'") }} as result_date,
       resource ->> 'effectiveDateTime' as effective_at
from {{ source('hub', 'fhir_resources') }}
where resource_type = 'Observation'
