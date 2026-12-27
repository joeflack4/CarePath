-- "Patient/MRN1001" to "MRN1001"
{% macro reference_id(expression) %}nullif(split_part({{ expression }}, '/', 2), ''){% endmacro %}

-- A FHIR date or dateTime to a date. One that gives only a year or a month counts as none
{% macro fhir_date(expression) %}
  case when {{ expression }} ~ '^\d{4}-\d{2}-\d{2}' then left({{ expression }}, 10)::date end
{% endmacro %}
