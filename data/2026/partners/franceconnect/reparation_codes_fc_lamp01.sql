-- Marks, in the lamp01 beneficiary database, every code this pipeline minted with
-- allocataire_origine = 'FC', and completes the CAF ones the CNAF files hold unambiguously with
-- their matricule, code organisme and address (fc_2026_codes_fc.csv, written by
-- run_reparation_matricule_cnaf.sh). The allocataire and its address are stored flattened
-- here, one column per key, as inject_csv.sh does.
--
-- Run from the repair folder: \copy reads a path relative to where psql runs, and takes no
-- variable (see writeback_verdict.sql).
--   psql -v ON_ERROR_STOP=1 -f <chemin>/reparation_codes_fc_lamp01.sql
--   psql -v ON_ERROR_STOP=1 -v dry_run=1 -f <chemin>/reparation_codes_fc_lamp01.sql   # rolled back
--
-- The origine is written where it is empty. The matricule, code organisme and address only on
-- a CAF row whose matricule is empty: the CNAF address replaces the one there, unless it is
-- empty itself. Replayed, the script updates 0 rows.
--
-- Counts: lignes_csv = codes_trouves + id_psp_introuvables. Among the codes found:
-- origines_posees, matricules_poses; deja_renseignes and autre_caisse are 'unique' codes left
-- as they were, already carrying a matricule or not CAF.

\set ON_ERROR_STOP on

begin;

-- lamp01/db-init/03-allocataire-origine.sql, for a lamp01 created before that column. Repeated
-- rather than included (\ir): a copy of this script, run elsewhere, would not find it.
alter table public.beneficiaires add column if not exists allocataire_origine varchar(255) null;

create temp table codes_fc (
  id_psp text primary key,
  matricule text,
  code_organisme text,
  adresse_allocataire text
) on commit drop;

\copy codes_fc from 'fc_2026_codes_fc.csv' with (format csv, header match, delimiter ';')

create temp table cibles on commit drop as
select b.id as beneficiaire_id,
       nullif(c.matricule, '') is not null                  as unique_cnaf,
       b.organisme = 'CAF'                                  as caf,
       coalesce(b.allocataire_origine, '') = ''             as sans_origine,
       coalesce(b.allocataire_matricule, '') = ''           as sans_matricule,
       c.matricule,
       nullif(c.code_organisme, '')                         as code_organisme,
       nullif(nullif(c.adresse_allocataire, ''), '{}')::jsonb as adresse
from codes_fc c
join public.beneficiaires b on b.id_psp = c.id_psp;

alter table cibles add column complete boolean;
update cibles set complete = unique_cnaf and caf and sans_matricule;

with maj as (
  update public.beneficiaires b
     set allocataire_origine        = case when c.sans_origine then 'FC' else b.allocataire_origine end,
         allocataire_matricule      = case when c.complete then c.matricule else b.allocataire_matricule end,
         allocataire_code_organisme = case when c.complete then c.code_organisme
                                           else b.allocataire_code_organisme end,
         adresse_allocataire_voie                = case when c.complete and c.adresse is not null
                                                        then c.adresse ->> 'voie'
                                                        else b.adresse_allocataire_voie end,
         adresse_allocataire_code_postal         = case when c.complete and c.adresse is not null
                                                        then c.adresse ->> 'code_postal'
                                                        else b.adresse_allocataire_code_postal end,
         adresse_allocataire_commune             = case when c.complete and c.adresse is not null
                                                        then c.adresse ->> 'commune'
                                                        else b.adresse_allocataire_commune end,
         adresse_allocataire_code_insee          = case when c.complete and c.adresse is not null
                                                        then c.adresse ->> 'code_insee'
                                                        else b.adresse_allocataire_code_insee end,
         adresse_allocataire_cplt_adresse        = case when c.complete and c.adresse is not null
                                                        then c.adresse ->> 'cplt_adresse'
                                                        else b.adresse_allocataire_cplt_adresse end,
         adresse_allocataire_nom_adresse_postale = case when c.complete and c.adresse is not null
                                                        then c.adresse ->> 'nom_adresse_postale'
                                                        else b.adresse_allocataire_nom_adresse_postale end,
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
