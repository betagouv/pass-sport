-- Loads the geocoding output (pnpm start: scripts/geocoded-addresses-2026-12-31.csv) into table adresse.
-- The CSV is read from psql's stdin (pstdin): the pnpm command redirects the file to this script.
-- COPY cannot skip columns, so the 22-column file (; separator) goes through a temp table first.
-- HEADER MATCH fails if the file headers differ from the columns below.
-- Replaces the content of adresse; nothing changes on error.
-- Usage: cd scripts && pnpm import:adresse
BEGIN;

CREATE TEMP TABLE adresse_geocodee (
  id                 text,
  voie               text,
  code_postal        text,
  commune            text,
  code_insee         text,
  longitude          text,
  latitude           text,
  result_score       text,
  result_label       text,
  result_type        text,
  result_id          text,
  result_housenumber text,
  result_name        text,
  result_street      text,
  result_postcode    text,
  result_city        text,
  result_context     text,
  result_citycode    text,
  result_oldcitycode text,
  result_oldcity     text,
  result_district    text,
  result_status      text
) ON COMMIT DROP;

\copy adresse_geocodee FROM pstdin WITH (FORMAT csv, HEADER MATCH, DELIMITER ';')

-- Guard: an empty file (e.g. failed geocoding) rolls everything back
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM adresse_geocodee) THEN
    RAISE EXCEPTION 'Aucune adresse dans le fichier : vérifier la sortie de pnpm start';
  END IF;
END $$;

TRUNCATE adresse;

INSERT INTO adresse (id, voie, code_postal, code_insee, commune, longitude, latitude, result_score)
SELECT id::integer,
       voie,
       code_postal,
       code_insee,
       commune,
       NULLIF(longitude, '')::double precision,
       NULLIF(latitude, '')::double precision,
       NULLIF(result_score, '')::numeric
FROM adresse_geocodee;

COMMIT;

SELECT count(*) AS adresses,
       count(*) FILTER (WHERE result_score > 0.8) AS score_sup_0_8,
       count(*) FILTER (WHERE longitude IS NULL) AS non_geocodees
FROM adresse;
