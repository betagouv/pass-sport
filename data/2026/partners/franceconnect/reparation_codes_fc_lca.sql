-- Marks, in the LCA beneficiary database (preprod, then prod), every code this pipeline minted
-- with "origine": "FC" in its allocataire JSON, and completes the CAF ones the CNAF files hold
-- unambiguously with their matricule, code organisme and address (fc_2026_codes_fc.csv,
-- written by run_reparation_matricule_cnaf.sh). LCA keeps allocataire and adresse_allocataire
-- as two JSON columns.
--
-- Run from the repair folder: \copy reads a path relative to where psql runs, and takes no
-- variable (see writeback_verdict.sql).
--   psql -v ON_ERROR_STOP=1 -f <chemin>/reparation_codes_fc_lca.sql
--   psql -v ON_ERROR_STOP=1 -v dry_run=1 -f <chemin>/reparation_codes_fc_lca.sql   # rolled back
--
-- The origine is written where it is empty. The matricule and code organisme only on a CAF row
-- whose matricule is empty, merged into the JSON: its other keys are kept. The CNAF address
-- then replaces the one there, unless it is empty itself. Replayed, the script updates 0 rows.
--
-- Counts: lignes_csv = codes_trouves + id_psp_introuvables. Among the codes found:
-- origines_posees, matricules_poses; deja_renseignes and autre_caisse are 'unique' codes left
-- as they were, already carrying a matricule or not CAF.

\set ON_ERROR_STOP on

begin;

create temp table codes_fc (
  id_psp text primary key,
  matricule text,
  code_organisme text,
  adresse_allocataire text
) on commit drop;

\copy codes_fc from 'fc_2026_codes_fc.csv' with (format csv, header match, delimiter ';')

create temp table cibles on commit drop as
select b.id as beneficiaire_id,
       nullif(c.matricule, '') is not null                         as unique_cnaf,
       b.organisme = 'CAF'                                         as caf,
       coalesce(b.allocataire ->> 'origine', '') = ''              as sans_origine,
       nullif(trim(b.allocataire ->> 'matricule'), '') is null     as sans_matricule,
       c.matricule,
       nullif(c.code_organisme, '')                                as code_organisme,
       nullif(nullif(c.adresse_allocataire, ''), '{}')::jsonb      as adresse
from codes_fc c
join public.beneficiaires b on b.id_psp = c.id_psp;

alter table cibles add column complete boolean;
update cibles set complete = unique_cnaf and caf and sans_matricule;

with maj as (
  update public.beneficiaires b
     set allocataire = (
           coalesce(nullif(b.allocataire::jsonb, 'null'::jsonb), '{}'::jsonb)
           || case when c.sans_origine then jsonb_build_object('origine', 'FC')
                   else '{}'::jsonb end
           || case when c.complete
                   then jsonb_strip_nulls(jsonb_build_object(
                          'matricule', c.matricule, 'code_organisme', c.code_organisme))
                   else '{}'::jsonb end
         )::json,
         adresse_allocataire = case when c.complete and c.adresse is not null
                                    then c.adresse::json
                                    else b.adresse_allocataire end,
         updated_at = now()
    from cibles c
   where b.id = c.beneficiaire_id
     and (c.sans_origine or c.complete)
  returning c.sans_origine, c.complete
)
select
  (select count(*) from codes_fc)                                        as lignes_csv,
  (select count(*) from cibles)                                          as codes_trouves,
  (select count(*) from maj where sans_origine)                          as origines_posees,
  (select count(*) from maj where complete)                              as matricules_poses,
  (select count(*) from cibles where unique_cnaf and caf and not sans_matricule) as deja_renseignes,
  (select count(*) from cibles where unique_cnaf and not caf)            as autre_caisse,
  (select count(*) from codes_fc c
    where not exists (select 1 from public.beneficiaires b where b.id_psp = c.id_psp))
                                                                         as id_psp_introuvables;

\if :{?dry_run}
rollback;
\else
commit;
\endif
