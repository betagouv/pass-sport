-- Third input of 25_11_2026_export_cnaf_inscrits.py: for each pass Sport code the FranceConnect
-- parcours led to, the CAF's quotient_familial answer naming both allocataires of the household.
-- The CNAF files carry the responsable du dossier, who may be the other parent than the one who
-- FranceConnected; the export tries that conjoint too, resolved in Python by
-- clean_fc_lib.resolve_allocataire_conjoint (same rule as the FranceConnect pipeline).
--
-- qf_allocataires rather than eligibility_results.allocataire_conjoint_identite: that column is
-- NULL on the rows written before it existed.
--
-- Run on the FranceConnect worker database, through the Scalingo tunnel:
--   psql "$FC_DATABASE_URL" -f cnaf_conjoints_fc_export.sql
--   psql "$FC_DATABASE_URL" -v out=/chemin/autre.csv -f cnaf_conjoints_fc_export.sql

\set ON_ERROR_STOP on
\if :{?out}
\else
  \set out 'fc_conjoints.csv'
\endif

\o :out

COPY (
  with api as (
    -- Last successful quotient_familial call of the pivot per job, as export_eligible_pending.sql.
    select distinct on (job_id) job_id, response_payload
    from eligibility_history
    where actor = 'api_particulier' and status = 'success'
      and action = 'dss.quotient_familial_identite'
      and coalesce(subject, 'self') <> 'enfant'
    order by job_id, created_at desc
  )
  select distinct
    r.pass_sport_code                                as id_psp,
    r.allocataire_identite ->> 'family_name'         as "allocataire-nom_naissance",
    r.allocataire_identite ->> 'birthdate'           as "allocataire-date_naissance",
    qf.response_payload -> 'data' -> 'allocataires'  as qf_allocataires
  from eligibility_results r
  join api qf on qf.job_id = r.job_id
  where r.pass_sport_code is not null
    -- Only a couple has a conjoint. CASE, because jsonb_array_length raises on a non-array.
    and case when jsonb_typeof(qf.response_payload -> 'data' -> 'allocataires') = 'array'
             then jsonb_array_length(qf.response_payload -> 'data' -> 'allocataires')
        end = 2
) TO STDOUT WITH (format csv, header);

\o

\echo 'export terminé ->' :out
