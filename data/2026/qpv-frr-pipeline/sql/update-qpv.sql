-- Sets adresse.qpv: true when the geocoded address (score > 0.8) lies in a QPV.
-- Rerunnable: every row is recomputed.
-- Usage: cd scripts && pnpm update:qpv
BEGIN;

UPDATE adresse a
SET qpv = COALESCE(a.result_score > 0.8, false)
      AND EXISTS (
        SELECT 1
        FROM qpv q
        WHERE ST_Covers(q.wkb_geometry, ST_SetSRID(ST_MakePoint(a.longitude, a.latitude), 4326))
      );

COMMIT;

SELECT count(*) FILTER (WHERE qpv) AS adresses_en_qpv, count(*) AS total FROM adresse;
