-- Every row of the two raw 2026 CNAF files, shaped for the FranceConnect cron to look a
-- household up: the main file (CNAF_PATHFILE_2026, fichier 1) and the 2026-10-06 AEEH file
-- (CNAF_PATHFILE_10_06_2026, fichier 2).
--
-- A FranceConnect CAF beneficiary that match_beneficiaires.sql does not find gets a new code,
-- and API Particulier gives no matricule, caisse or address for it.
-- franceconnect/export_cnaf_candidats.sql reads this table so that the cron can match the
-- child on its five identity fields (cnaf_matricule_fc_lca_matching) and complete the code
-- with the CNAF's matricule, code organisme and address before it is injected.
--
-- All rows, coded or not: the 'unique' verdict must see every CNAF row carrying an identity,
-- or a homonym already coded would go unseen and the wrong matricule be written.
--
-- Filled by load_cnaf_fichiers_bruts.sql from the CSV of
-- data/2026/partners/cnaf/export_cnaf_fichiers_bruts.py, never by inject_csv.sh. Loaded after
-- 00-schema.sql on a fresh volume, and re-applied (it is idempotent) by every load.
--
-- Values are already shaped: matricule zero-padded to 7 digits, as LCA stores it (the AEEH
-- file drops leading zeros); qualite M/Mme; origine_selection ARS/AAH/AEEH (every row of the
-- AEEH file is AEEH).
--
-- The lamp is short of disk space, so the table only keeps what can change a verdict or a
-- completion (cnaf_inscrits_lib.to_cnaf_table): children born in the campaign window, no
-- second-file copy of a first-file row, no allocataire birthplace (it only adds to the score,
-- and the FranceConnect personas never fill it). An empty value is NULL, which costs a bit
-- rather than a byte, and the dates are dates.

CREATE TABLE IF NOT EXISTS public.cnaf_fichiers_bruts (
	fichier smallint NOT NULL,
	origine_selection text NOT NULL,
	allocataire_matricule text NOT NULL,
	allocataire_code_organisme text,
	allocataire_qualite text,
	allocataire_nom text,
	allocataire_nom_naissance text,
	allocataire_prenom text,
	allocataire_date_naissance date,
	allocataire_courriel text,
	nom text,
	prenom text,
	date_naissance date NOT NULL,
	genre text,
	adresse_voie text,
	adresse_cplt_adresse text,
	adresse_code_postal text,
	adresse_commune text,
	adresse_code_insee text
);

-- The cron only ever reads the rows born on its candidates' birthdates. The rows are loaded
-- sorted by date_naissance, so a BRIN index finds them for a few kilobytes, where a B-tree
-- would weigh some twenty bytes per row.
CREATE INDEX IF NOT EXISTS cnaf_fichiers_bruts_date_naissance_idx
	ON public.cnaf_fichiers_bruts USING brin (date_naissance);
