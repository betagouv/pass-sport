-- Les lignes CNAF où chercher les non-appariés CAF, pour `fc_pipeline.py enrich-cnaf`.
--
-- Un non-apparié reçoit un code neuf, et API Particulier ne donne pour lui ni matricule, ni
-- caisse, ni adresse. Les deux fichiers CNAF bruts de 2026, chargés dans la table
-- cnaf_fichiers_bruts du lamp (lamp01/db-init/02-cnaf-fichiers-bruts.sql), les portent :
-- enrich-cnaf y retrouve l'enfant sur ses cinq champs d'identité et complète la ligne avant
-- la génération des codes.
--
-- Elle tourne contre la base LOCALE, comme match_beneficiaires.sql :
--
--   cd <dossier du passage>
--   psql "$LAMP_DATABASE_URL" -v ON_ERROR_STOP=1 -v out=/chemin/cnaf_candidats.csv \
--        -f export_cnaf_candidats.sql
--
-- Le nom du fichier d'entrée est figé (fc_2026_non_apparies.csv, écrit par
-- `fc_pipeline.py split-matched`) pour la même raison que celui de match_beneficiaires.sql :
-- \copy n'interpole aucune variable.
--
-- Ne sortent que les lignes nées le jour d'un non-apparié CAF en jeune, AEEH ou AAH :
-- enrich-cnaf apparie de toute façon sur la date de naissance et le nom, ce filtre ne lui
-- retire donc rien. Toutes les lignes de ce jour sortent, codées ou non : le verdict
-- « unique » doit voir tous les homonymes.
--
-- id_psp_en_base : les codes CAF de la campagne que l'enfant de cette ligne a déjà sous ce
-- matricule, du plus ancien au plus récent, séparés par « | » ; deja_en_base dit s'il y en a.
-- Si enrich-cnaf retient une telle ligne, match_beneficiaires.sql a laissé passer
-- quelqu'un qui avait déjà un code, et un second va lui être fabriqué. On le compte pour
-- le savoir ; rien ne l'empêche encore. Le matricule est comparé sur 7 chiffres et sans ses
-- zéros de tête : le fichier AEEH du 06/10 les a perdus, et ses codes ont été injectés tels quels.

\if :{?exercice}
\else
  \set exercice 5
\endif

begin;

-- Le schéma PSP du fichier nettoyé, tout en text comme dans match_beneficiaires.sql.
create temp table fc_non_apparies (
	eligibility_result_id text not null,
	nom text,
	prenom text,
	date_naissance text,
	genre text,
	situation text,
	organisme text,
	allocataire text,
	adresse_allocataire text
) on commit drop;

\copy fc_non_apparies (eligibility_result_id, nom, prenom, date_naissance, genre, situation, organisme, allocataire, adresse_allocataire) from 'fc_2026_non_apparies.csv' with (format csv, header match, delimiter ';')

-- Une table vide ne lève aucune erreur et ne complète personne : c'est le cas d'une base
-- recréée (down -v) sans recharger les fichiers CNAF. Le passage s'arrête plutôt, avant la
-- génération des codes.
do $$
begin
	if not exists (select 1 from public.cnaf_fichiers_bruts) then
		raise exception 'cnaf_fichiers_bruts est vide : charger les fichiers CNAF, voir lamp01/README.md';
	end if;
end $$;

create temp table fc_dates on commit drop as
select distinct nullif(public.normalise_date_recherche(date_naissance), '')::date as date_naissance
from fc_non_apparies
where organisme = 'CAF'
  and situation in ('jeune', 'AEEH', 'AAH')
  and nullif(public.normalise_date_recherche(date_naissance), '') is not null;

\o :out
copy (
	select r.fichier, r.origine_selection, r.allocataire_matricule,
	       r.allocataire_code_organisme, r.allocataire_qualite, r.allocataire_nom,
	       r.allocataire_nom_naissance, r.allocataire_prenom,
	       to_char(r.allocataire_date_naissance, 'YYYY-MM-DD') as allocataire_date_naissance,
	       r.allocataire_courriel, r.nom, r.prenom, to_char(r.date_naissance, 'YYYY-MM-DD') as date_naissance, r.genre,
	       r.adresse_voie, r.adresse_cplt_adresse, r.adresse_code_postal, r.adresse_commune,
	       r.adresse_code_insee,
	       e.id_psp_en_base is not null as deja_en_base,
	       e.id_psp_en_base
	from public.cnaf_fichiers_bruts r
	join fc_dates d on d.date_naissance = r.date_naissance
	left join lateral (
		select string_agg(b.id_psp, '|' order by b.created_at, b.id_psp) as id_psp_en_base
		from public.beneficiaires b
		where b.allocataire_matricule in (r.allocataire_matricule, ltrim(r.allocataire_matricule, '0'))
		  and b.exercice_id = :exercice
		  and b.organisme = 'CAF'
		  and b.id_psp is not null
		  and b.date_naissance::date = r.date_naissance
		  and public.normalise_recherche(b.nom) = public.normalise_recherche(r.nom)
		  and public.normalise_recherche(b.prenom) = public.normalise_recherche(r.prenom)
	) e on true
	order by r.date_naissance, r.allocataire_matricule, r.fichier
) to stdout with (format csv, header, delimiter ';');
\o

-- Ce que le journal de la cron affiche.
select
	(select count(*) from fc_non_apparies) as non_apparies,
	(select count(*) from fc_non_apparies
	  where organisme = 'CAF' and situation in ('jeune', 'AEEH', 'AAH')) as non_apparies_caf,
	(select count(*) from public.cnaf_fichiers_bruts r
	  join fc_dates d on d.date_naissance = r.date_naissance) as lignes_cnaf;

commit;
