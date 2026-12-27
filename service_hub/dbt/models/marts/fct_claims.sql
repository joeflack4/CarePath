-- Each claim, and whether its payer covered the patient on the first day of service
with claims as (
    select * from {{ ref('stg_claims') }}
),

covering as (
    select claims.claim_key,
           bool_or(coverage.status = 'active'
                   and coverage.start_date <= claims.service_start
                   and (coverage.end_date is null or coverage.end_date >= claims.service_start)) as covered
    from claims
    join {{ ref('stg_coverages') }} as coverage
      on coverage.workspace = claims.workspace and coverage.mrn = claims.mrn and coverage.payer_id = claims.payer_id
    group by claims.claim_key
)

select claims.claim_key, claims.workspace, claims.record_id, claims.claim_id, claims.claim_number, claims.status,
       claims.mrn, claims.payer_id, claims.provider_npi, claims.service_start, claims.service_end,
       claims.diagnosis_codes, claims.total_amount,
       case when covering.covered then 'active'
            when covering.claim_key is not null then 'not_on_that_day'
            else 'none'
       end as coverage_status
from claims
left join covering using (claim_key)
