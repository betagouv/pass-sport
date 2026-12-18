-- Run on the PRODUCTION database: exports the beneficiaries' addresses to geocode
-- to /csv/adresse_des_beneficiaires_2026.csv on the database server (; separator, header).
-- Then fetch the file into the pipeline folder and set its name in the "start" command of scripts/package.json.
-- Adjust exercice_id to the campaign being processed.
COPY (
  SELECT id,
         adresse_allocataire->>'voie'                     AS voie,
         adresse_allocataire->>'code_postal'              AS code_postal,
         adresse_allocataire->>'commune'                  AS commune,
         lpad(adresse_allocataire->>'code_insee', 5, '0') AS code_insee
  FROM beneficiaires
  WHERE adresse_allocataire->>'commune' IS NOT NULL
    AND adresse_allocataire->>'code_postal' IS NOT NULL
    AND adresse_allocataire->>'voie' IS NOT NULL
    AND exercice_id = 5
) TO '/csv/adresse_des_beneficiaires_2026.csv' WITH (FORMAT csv, HEADER, DELIMITER ';');
