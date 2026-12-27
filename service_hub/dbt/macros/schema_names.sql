-- The schemas are exactly hub_dbt and hub_dbt_failures, without dbt's prefix
{% macro generate_schema_name(custom_schema_name, node) -%}
  {{ custom_schema_name | trim if custom_schema_name else target.schema }}
{%- endmacro %}
