-- (Re)load cnaf_fichiers_bruts from the CSV of
-- data/2026/partners/cnaf/export_cnaf_fichiers_bruts.py, read on standard input:
--
--   cd data && python 2026/partners/cnaf/export_cnaf_fichiers_bruts.py - \
--     | psql -h 127.0.0.1 -p <LAMP_DB_PORT> -U u_passsport -d passsport -1 -v ON_ERROR_STOP=1 \
--            -f ../lamp01/load_cnaf_fichiers_bruts.sql
--
-- -1 makes it one transaction: the cron never sees a half-loaded table. The previous rows are
-- replaced, so loading again after new CNAF files is the same command.

\ir db-init/02-cnaf-fichiers-bruts.sql

truncate public.cnaf_fichiers_bruts;

-- An empty CSV field, unquoted, loads as NULL: what the CNAF left empty costs no space.
-- The CSV comes sorted by date_naissance, which the BRIN index relies on.
\copy public.cnaf_fichiers_bruts (fichier, origine_selection, allocataire_matricule, allocataire_code_organisme, allocataire_qualite, allocataire_nom, allocataire_nom_naissance, allocataire_prenom, allocataire_date_naissance, allocataire_courriel, nom, prenom, date_naissance, genre, adresse_voie, adresse_cplt_adresse, adresse_code_postal, adresse_commune, adresse_code_insee) from pstdin with (format csv, header match, delimiter ';')

-- A failed export pipes nothing: without this, the truncate would commit an empty table.
do $$
begin
	if not exists (select 1 from public.cnaf_fichiers_bruts) then
		raise exception 'aucune ligne CNAF reçue : la table garde son contenu précédent';
	end if;
end $$;

analyze public.cnaf_fichiers_bruts;

select fichier, origine_selection, count(*) as lignes
from public.cnaf_fichiers_bruts
group by fichier, origine_selection
order by fichier, origine_selection;

-- The truncated rows' space only returns to the system at commit; this is what remains.
select 'taille' as mesure, pg_size_pretty(pg_total_relation_size('public.cnaf_fichiers_bruts'));
