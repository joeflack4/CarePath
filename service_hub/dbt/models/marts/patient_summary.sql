-- What the hub holds about each patient. Voided claims don't count
with coverages as (
    select workspace, mrn, count(*) as coverages,
           count(*) filter (where status = 'active' and start_date <= current_date
                                  and (end_date is null or end_date >= current_date)) as active_coverages
    from {{ ref('stg_coverages') }}
    group by workspace, mrn
),

claims as (
    select workspace, mrn, count(*) as claims, sum(total_amount) as billed_amount, max(service_start) as last_service
    from {{ ref('fct_claims') }}
    where status = 'active'
    group by workspace, mrn
),

results as (
    select workspace, mrn, count(*) as lab_results, max(result_date) as last_result
    from {{ ref('stg_lab_results') }}
    group by workspace, mrn
)

select patients.patient_key, patients.workspace, patients.mrn, patients.family_name, patients.given_name,
       coalesce(coverages.coverages, 0) as coverages,
       coalesce(coverages.active_coverages, 0) as active_coverages,
       coalesce(claims.claims, 0) as claims,
       coalesce(claims.billed_amount, 0) as billed_amount,
       claims.last_service,
       coalesce(results.lab_results, 0) as lab_results,
       results.last_result
from {{ ref('dim_patients') }} as patients
left join coverages using (workspace, mrn)
left join claims using (workspace, mrn)
left join results using (workspace, mrn)
