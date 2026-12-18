-- Every code this pipeline minted, in the shape of export_eligible_pending.sql plus its code,
-- for the repair of the codes minted before the origine marker and the CNAF complement
-- (run_reparation_matricule_cnaf.sh). Read-only, on the worker database, through the tunnel.
--
-- A minted code is a 'psp.code_writeback' history row (writeback_verdict.sql), as in
-- export_adresses_qf.sql. Its row is the eligibility_results row that history names, whatever
-- happened to the run since: no latest_run, no resubmission guard. Codes matched to an existing
-- row (psp.code_match_base) are left out: that row comes from a partner file.
--
-- The columns are export_eligible_pending.sql's, so that fc_pipeline.py clean reads them
-- unchanged; see that file for what each one is. The API answers are the latest successful
-- ones BEFORE the write-back, the pivot's own: those the code was minted on.
--
-- One row per code, pass_sport_code last.

\set ON_ERROR_STOP on

COPY (
  with fabriques as (
    select distinct on (w.response_payload ->> 'pass_sport_code')
           w.response_payload ->> 'pass_sport_code'       as pass_sport_code,
           w.response_payload ->> 'eligibility_result_id' as eligibility_result_id,
           w.created_at                                   as writeback_at
    from eligibility_history w
    where w.action = 'psp.code_writeback'
      and w.status = 'success'
      and coalesce(w.response_payload ->> 'pass_sport_code', '') <> ''
    order by w.response_payload ->> 'pass_sport_code', w.created_at
  )
  select
    r.id as eligibility_result_id,
    r.source,
    r.created_at,
    r.allocataire_fc_sub,

    r.allocataire_identite ->> 'family_name'        as "allocataire-nom_naissance",
    r.allocataire_identite ->> 'preferred_username' as "allocataire-nom_usage",
    r.allocataire_identite ->> 'given_name'         as "allocataire-prenom",
    r.allocataire_identite ->> 'birthdate'          as "allocataire-date_naissance",
    r.allocataire_identite ->> 'gender'             as "allocataire-genre",
    r.allocataire_identite ->> 'birthplace'         as "allocataire-code_insee_naissance",
    r.allocataire_identite ->> 'birthcountry'       as "allocataire-code_pays_naissance",
    r.allocataire_identite ->> 'email'              as "allocataire-courriel",

    r.enfant_identite ->> 'family_name'        as enfant_nom,
    r.enfant_identite ->> 'given_name'         as enfant_prenom,
    r.enfant_identite ->> 'birthdate'          as enfant_date_naissance,
    r.enfant_identite ->> 'preferred_username' as enfant_nom_usage,

    qf.response_payload -> 'data' -> 'quotient_familial' ->> 'valeur'      as qf_valeur,
    qf.response_payload -> 'data' -> 'quotient_familial' ->> 'fournisseur' as qf_fournisseur,
    qf.response_payload -> 'data' -> 'enfants'                             as qf_enfants,
    qf.response_payload -> 'data' -> 'adresse'                             as qf_adresse,
    aah.response_payload -> 'data' ->> 'est_beneficiaire'                  as aah_est_beneficiaire,
    case when r.source = 'enfant'
         then (r.situation = 'boursier')::text
         else crous.response_payload -> 'data' -> 'statut_boursier' ->> 'est_boursier'
    end as crous_est_boursier,

    qf.response_payload -> 'data' -> 'allocataires'                        as qf_allocataires,

    case when r.source = 'enfant'
         then r.ine
         else coalesce(r.ine, crous.response_payload -> 'data' ->> 'ine')
    end as crous_ine,

    f.pass_sport_code

  from fabriques f
  join eligibility_results r on r.id::text = f.eligibility_result_id

  -- The same three actions as export_eligible_pending.sql, each answer the latest one before
  -- the write-back.
  left join lateral (
    select h.response_payload from eligibility_history h
    where h.job_id = r.job_id and h.actor = 'api_particulier' and h.status = 'success'
      and h.action = 'dss.quotient_familial_identite'
      and coalesce(h.subject, 'self') <> 'enfant' and h.created_at <= f.writeback_at
    order by h.created_at desc limit 1
  ) qf on true
  left join lateral (
    select h.response_payload from eligibility_history h
    where h.job_id = r.job_id and h.actor = 'api_particulier' and h.status = 'success'
      and h.action = 'dss.allocation_adulte_handicape_identite'
      and coalesce(h.subject, 'self') <> 'enfant' and h.created_at <= f.writeback_at
    order by h.created_at desc limit 1
  ) aah on true
  left join lateral (
    select h.response_payload from eligibility_history h
    where h.job_id = r.job_id and h.actor = 'api_particulier' and h.status = 'success'
      and h.action = 'cnous.etudiant_boursier_identite'
      and coalesce(h.subject, 'self') <> 'enfant' and h.created_at <= f.writeback_at
    order by h.created_at desc limit 1
  ) crous on true

  order by f.writeback_at, f.pass_sport_code
) TO STDOUT WITH (format csv, header, force_quote *);
