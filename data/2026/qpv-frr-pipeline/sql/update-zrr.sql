-- Sets adresse.zrr: true when the address INSEE code is an FRR commune (table zrr).
-- Rerunnable: every row is recomputed.
-- Usage: cd scripts && pnpm update:zrr
BEGIN;

UPDATE adresse a
SET zrr = EXISTS (
  SELECT 1
  FROM zrr z
  WHERE z.code_insee = a.code_insee
);

COMMIT;

SELECT count(*) FILTER (WHERE zrr) AS adresses_en_zrr, count(*) AS total FROM adresse;
