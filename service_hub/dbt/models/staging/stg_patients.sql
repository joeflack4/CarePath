select workspace,
       record_id,
       updated_at,
       workspace || '/' || id as patient_key,
       id as mrn,
       {{ fhir_date("resource ->> 'birthDate'") }} as birth_date,
       resource ->> 'gender' as sex,
       resource -> 'name' -> 0 ->> 'family' as family_name,
       resource -> 'name' -> 0 -> 'given' ->> 0 as given_name
from {{ source('hub', 'fhir_resources') }}
where resource_type = 'Patient'
