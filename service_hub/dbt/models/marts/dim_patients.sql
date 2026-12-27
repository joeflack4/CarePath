-- One row for each patient of each workspace
select patient_key, workspace, mrn, record_id, family_name, given_name, birth_date, sex,
       record_id is null as from_carepath
from {{ ref('stg_patients') }}
