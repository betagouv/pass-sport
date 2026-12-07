-- Summary printed at the end of scripts/traitement.sh
SELECT (SELECT count(*) FROM qpv)                  AS qpv_referentiel,
       (SELECT count(*) FROM zrr)                  AS communes_frr,
       count(*)                                    AS adresses,
       count(*) FILTER (WHERE result_score > 0.8)  AS score_sup_0_8,
       count(*) FILTER (WHERE longitude IS NULL)   AS non_geocodees,
       count(*) FILTER (WHERE qpv)                 AS en_qpv,
       count(*) FILTER (WHERE zrr)                 AS en_zrr,
       count(*) FILTER (WHERE qpv AND zrr)         AS en_qpv_et_zrr
FROM adresse;
