-- Fills, in the lamp01 beneficiary database, the empty address of the codes this pipeline
-- minted, with the household address of their QF answer (fc_2026_adresses_qf.csv, written by
-- run_reparation_adresse_qf.sh). The address is stored flattened here, one column per key, as
-- inject_csv.sh does.
--
-- Run from the repair folder: \copy reads a path relative to where psql runs, and takes no
-- variable (see writeback_verdict.sql).
--   psql -v ON_ERROR_STOP=1 -f <chemin>/reparation_adresse_qf_lamp01.sql
--   psql -v ON_ERROR_STOP=1 -v dry_run=1 -f <chemin>/reparation_adresse_qf_lamp01.sql   # rolled back
--
-- Only a row whose six address columns are all empty is written: an address already there (the
-- CNAF's, from the CNAF complement) is kept. Replayed, the script updates 0 rows.
--
-- Counts: lignes_csv = lignes_mises_a_jour + deja_adressees + id_psp_introuvables.

\set ON_ERROR_STOP on

begin;

create temp table adresses_qf (
  id_psp text primary key,
  adresse_allocataire jsonb not null
) on commit drop;

\copy adresses_qf from 'fc_2026_adresses_qf.csv' with (format csv, header, delimiter ';')

create temp table cibles on commit drop as
select b.id as beneficiaire_id,
       a.adresse_allocataire,
       concat(b.adresse_allocataire_voie, b.adresse_allocataire_code_postal,
              b.adresse_allocataire_commune, b.adresse_allocataire_code_insee,
              b.adresse_allocataire_cplt_adresse,
              b.adresse_allocataire_nom_adresse_postale) = '' as sans_adresse
from adresses_qf a
join public.beneficiaires b on b.id_psp = a.id_psp;

with maj as (
  update public.beneficiaires b
     set adresse_allocataire_voie                = c.adresse_allocataire ->> 'voie',
         adresse_allocataire_code_postal         = c.adresse_allocataire ->> 'code_postal',
         adresse_allocataire_commune             = c.adresse_allocataire ->> 'commune',
         adresse_allocataire_code_insee          = c.adresse_allocataire ->> 'code_insee',
         adresse_allocataire_cplt_adresse        = c.adresse_allocataire ->> 'cplt_adresse',
         adresse_allocataire_nom_adresse_postale = c.adresse_allocataire ->> 'nom_adresse_postale',
         updated_at = now()
    from cibles c
   where b.id = c.beneficiaire_id
     and c.sans_adresse
  returning 1
)
select
  (select count(*) from adresses_qf)                  as lignes_csv,
  (select count(*) from maj)                          as lignes_mises_a_jour,
  (select count(*) from cibles where not sans_adresse) as deja_adressees,
  (select count(*) from adresses_qf a
    where not exists (select 1 from public.beneficiaires b where b.id_psp = a.id_psp))
                                                      as id_psp_introuvables;

\if :{?dry_run}
rollback;
\else
commit;
\endif
