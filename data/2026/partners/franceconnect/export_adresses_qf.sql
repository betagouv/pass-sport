-- The household address of every code this pipeline minted, for the repair of the codes
-- injected with an empty adresse_allocataire (run_reparation_adresse_qf.sh). Read-only, on the
-- worker database, through the tunnel.
--
-- A minted code is a 'psp.code_writeback' history row (writeback_verdict.sql). Its code is the
-- one the row recorded, which is the one sent to production. Codes matched to an existing row
-- (psp.code_match_base) are left out: that row belongs to a partner and has its own address.
--
-- The address is the one of the QF answer current when the code was minted: the job's latest
-- successful quotient_familial answer before the writeback, the pivot's own (an 'enfant'
-- subject is a call about a child). A code without one, an AAH code for instance, is not
-- listed.
--
-- One row per code: id_psp, then qf_adresse, the answer's data.adresse as JSON text, which
-- fc_pipeline.py adresses-qf turns into the PSP address exactly as clean does for a new code.

\set ON_ERROR_STOP on

COPY (
  select distinct on (w.response_payload ->> 'pass_sport_code')
         w.response_payload ->> 'pass_sport_code' as id_psp,
         qf.adresse                               as qf_adresse
  from eligibility_history w
  join eligibility_results r
    on r.id::text = w.response_payload ->> 'eligibility_result_id'
  cross join lateral (
    select h.response_payload -> 'data' -> 'adresse' as adresse
    from eligibility_history h
    where h.job_id = r.job_id
      and h.actor = 'api_particulier' and h.status = 'success'
      and h.action in ('dss.quotient_familial_identite', 'dss.quotient_familial')
      and coalesce(h.subject, 'self') <> 'enfant'
      and h.created_at <= w.created_at
      and jsonb_typeof(h.response_payload -> 'data') = 'object'
    order by h.created_at desc
    limit 1
  ) qf
  where w.action = 'psp.code_writeback'
    and w.status = 'success'
    and coalesce(w.response_payload ->> 'pass_sport_code', '') <> ''
    and jsonb_typeof(qf.adresse) = 'object'
  order by w.response_payload ->> 'pass_sport_code', w.created_at
) TO STDOUT WITH (format csv, header);
