-- What the FranceConnect worker database knows of each pass Sport code in :codes, for the sample of
-- the CAF inscrits without a matricule found nowhere (08_12_2026_echantillon_cnaf_non_retrouves.py,
-- through run_echantillon_cnaf_non_retrouves.sh). Read-only.
--
-- The caller sets :codes, a text array literal ('{26-ABCD-EFGH,...}'), on psql's stdin, so the
-- codes never show in the process list.
--
-- One row per code found, its latest eligibility_results row:
--   fc_*           the identity the parent FranceConnected with (allocataire_identite)
--   qf_*, adresse_*, allocataire_1_*, allocataire_2_*
--                  the CAF's last successful quotient_familial answer of the same job, as
--                  cnaf_conjoints_fc_export.sql picks it; empty without one. Column names and
--                  JSON paths are those of franceconnect/export_fc_qf_flat.sql. Birthdates are
--                  left as the caisse wrote them (JJ/MM/AAAA or ISO): Python normalises them.
--   enfant_nom, enfant_prenom, enfant_date_naissance, qf_enfants
--                  the code's child (empty on a 'self' code) and the answer's enfants list, for
--                  Python to pick the child's entry as the FranceConnect pipeline does.

\set ON_ERROR_STOP on

COPY (
  with code as (
    select distinct on (pass_sport_code)
           pass_sport_code, job_id, source, allocataire_identite, enfant_identite
    from eligibility_results
    where pass_sport_code = any(:'codes'::text[])
    order by pass_sport_code, created_at desc
  )
  select
    c.pass_sport_code                                    as id_psp,
    c.source,
    c.enfant_identite ->> 'family_name'                  as enfant_nom,
    c.enfant_identite ->> 'given_name'                   as enfant_prenom,
    c.enfant_identite ->> 'birthdate'                    as enfant_date_naissance,
    qf.data -> 'enfants'                                 as qf_enfants,

    c.allocataire_identite ->> 'family_name'             as fc_nom_naissance,
    c.allocataire_identite ->> 'preferred_username'      as fc_nom_usage,
    c.allocataire_identite ->> 'given_name'              as fc_prenoms,
    c.allocataire_identite ->> 'birthdate'               as fc_date_naissance,
    c.allocataire_identite ->> 'gender'                  as fc_genre,
    c.allocataire_identite ->> 'birthplace'              as fc_code_insee_naissance,
    c.allocataire_identite ->> 'birthcountry'            as fc_code_pays_naissance,
    c.allocataire_identite ->> 'email'                   as fc_courriel,

    qf.data -> 'quotient_familial' ->> 'fournisseur'     as qf_fournisseur,
    qf.data -> 'quotient_familial' ->> 'valeur'          as qf_valeur,
    qf.data -> 'quotient_familial' ->> 'annee'           as qf_annee,
    qf.data -> 'quotient_familial' ->> 'mois'            as qf_mois,

    qf.data -> 'adresse' ->> 'destinataire'                        as adresse_destinataire,
    qf.data -> 'adresse' ->> 'complement_information'              as adresse_complement_information,
    qf.data -> 'adresse' ->> 'complement_information_geographique' as adresse_complement_information_geographique,
    qf.data -> 'adresse' ->> 'numero_libelle_voie'                 as adresse_numero_libelle_voie,
    qf.data -> 'adresse' ->> 'lieu_dit'                            as adresse_lieu_dit,
    -- '<code postal> <ville>', one field in the answer
    qf.data -> 'adresse' ->> 'code_postal_ville'                   as adresse_code_postal_ville,
    qf.data -> 'adresse' ->> 'pays'                                as adresse_pays,

    qf.data -> 'allocataires' -> 0 ->> 'nom_naissance'   as allocataire_1_nom_naissance,
    qf.data -> 'allocataires' -> 0 ->> 'nom_usage'       as allocataire_1_nom_usage,
    qf.data -> 'allocataires' -> 0 ->> 'prenoms'         as allocataire_1_prenoms,
    qf.data -> 'allocataires' -> 0 ->> 'date_naissance'  as allocataire_1_date_naissance,
    qf.data -> 'allocataires' -> 0 ->> 'sexe'            as allocataire_1_sexe,
    qf.data -> 'allocataires' -> 1 ->> 'nom_naissance'   as allocataire_2_nom_naissance,
    qf.data -> 'allocataires' -> 1 ->> 'nom_usage'       as allocataire_2_nom_usage,
    qf.data -> 'allocataires' -> 1 ->> 'prenoms'         as allocataire_2_prenoms,
    qf.data -> 'allocataires' -> 1 ->> 'date_naissance'  as allocataire_2_date_naissance,
    qf.data -> 'allocataires' -> 1 ->> 'sexe'            as allocataire_2_sexe
  from code c
  left join lateral (
    select h.response_payload -> 'data' as data
    from eligibility_history h
    where h.job_id = c.job_id
      and h.actor = 'api_particulier' and h.status = 'success'
      and h.action in ('dss.quotient_familial_identite', 'dss.quotient_familial')
      and coalesce(h.subject, 'self') <> 'enfant'
      and jsonb_typeof(h.response_payload -> 'data') = 'object'
    order by h.created_at desc
    limit 1
  ) qf on true
  order by c.pass_sport_code
) TO STDOUT WITH (format csv, header);
