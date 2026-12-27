-- dbt's own tests return the bad values. These return the rows, with the record that each one came from

{% test filled(model, column_name) %}
  select workspace, record_id from {{ model }} where {{ column_name }} is null
{% endtest %}

{% test one_of_a_kind(model, column_name) %}
  -- The first one stays: only those that came after it are in the way
  select workspace, record_id, {{ column_name }}
  from (
    select workspace, record_id, {{ column_name }},
           row_number() over (partition by {{ column_name }} order by updated_at, record_id) as place
    from {{ model }}
  ) as numbered
  where place > 1
{% endtest %}

{% test one_of(model, column_name, values) %}
  select workspace, record_id, {{ column_name }}
  from {{ model }}
  where {{ column_name }} is null
     or {{ column_name }} not in ({% for value in values %}'{{ value }}'{{ "," if not loop.last }}{% endfor %})
{% endtest %}

{% test known_patient(model, column_name) %}
  -- Another workspace's patient doesn't count
  select child.workspace, child.record_id, child.{{ column_name }}
  from {{ model }} as child
  left join {{ ref('stg_patients') }} as patient
    on patient.workspace = child.workspace and patient.mrn = child.{{ column_name }}
  where patient.mrn is null
{% endtest %}

{% test not_in_future(model, column_name) %}
  -- A day of grace, for time zones
  select workspace, record_id, {{ column_name }}
  from {{ model }}
  where {{ column_name }} > current_date + 1
{% endtest %}
