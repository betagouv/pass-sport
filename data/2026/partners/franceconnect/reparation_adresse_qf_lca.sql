-- Fills, in the LCA beneficiary database (preprod, then prod), the empty address of the codes
-- this pipeline minted, with the household address of their QF answer (fc_2026_adresses_qf.csv,
-- written by run_reparation_adresse_qf.sh). LCA keeps adresse_allocataire as one JSON column.
--
-- Run from the repair folder: \copy reads a path relative to where psql runs, and takes no
-- variable (see writeback_verdict.sql).
--   psql -v ON_ERROR_STOP=1 -f <chemin>/reparation_adresse_qf_lca.sql
--   psql -v ON_ERROR_STOP=1 -v dry_run=1 -f <chemin>/reparation_adresse_qf_lca.sql   # rolled back
--
-- Only an empty address is written (SQL NULL, JSON null or {}): one already there (the CNAF's,
-- from the CNAF complement) is kept. Replayed, the script updates 0 rows.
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
       coalesce(nullif(b.adresse_allocataire::jsonb, 'null'::jsonb), '{}'::jsonb) = '{}'::jsonb
         as sans_adresse
from adresses_qf a
join public.beneficiaires b on b.id_psp = a.id_psp;

with maj as (
  update public.beneficiaires b
     set adresse_allocataire = c.adresse_allocataire::json,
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
