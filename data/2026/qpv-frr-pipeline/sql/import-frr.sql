-- Fills table zrr from frr_brut: the "Data" sheet of latest-frr/frr-2026.xlsx (ANCT),
-- loaded as is by ogr2ogr (field1 = codgeo, field2 = libgeo, field3 = codefrr).
-- Business rule: communes with codefrr 1 (FRR bénéficiaire), 4 (FRR socle), 5 (FRR+).
-- Replaces the content of zrr; nothing changes on error.
-- Usage: cd scripts && pnpm import:frr
BEGIN;

TRUNCATE zrr;

INSERT INTO zrr (code_insee, commune, zonage)
SELECT field1, field2, field3::integer
FROM frr_brut
WHERE field1 ~ '^[0-9][0-9AB][0-9]{3}$'  -- commune rows only (skips the file's titles and headers)
  AND field3 IN ('1', '4', '5');

-- Guard: nothing imported means the file layout changed, roll everything back
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM zrr) THEN
    RAISE EXCEPTION 'Aucune commune FRR importée : vérifier la structure du fichier xlsx (feuille Data, colonnes codgeo, libgeo, codefrr)';
  END IF;
END $$;

DROP TABLE frr_brut;

COMMIT;

SELECT zonage, count(*) AS communes FROM zrr GROUP BY zonage ORDER BY zonage;
