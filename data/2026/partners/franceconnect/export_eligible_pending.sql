-- Extraction des bénéficiaires 'eligible_pending' du parcours FranceConnect, pour leur
-- fabriquer un code pass Sport (voir README.md pour l'enchaînement complet des 4 étapes).
--
-- Un 'eligible_pending' est éligible selon nos règles mais absent de la base LCA : son
-- pass_sport_code est NULL et il n'a reçu qu'un mail « eligible_soon ». C'est exactement la
-- population à qui il faut fabriquer un code.
--
-- Usage, à travers le tunnel Scalingo :
--   psql "$FC_DATABASE_URL" -f export_eligible_pending.sql
--   psql "$FC_DATABASE_URL" -v out=/chemin/autre.csv -f export_eligible_pending.sql
--
-- COPY ... TO STDOUT redirigé par \o, et non \copy : \o accepte une requête sur plusieurs
-- lignes (\copy est une méta-commande psql qui doit tenir sur une seule), et TO STDOUT ne
-- demande aucun droit superuser contrairement à COPY TO '<fichier>'.
--
-- Rejouable : les lignes déjà servies portent 'eligible_confirmed' et un code (posés par
-- writeback_verdict.sql ou writeback_confirmed.sql) et sont écartées par les deux filtres du
-- WHERE final.

\set ON_ERROR_STOP on
\if :{?out}
\else
  \set out 'fc_2026_eligible_pending.csv'
\endif

-- :out et non :'out' — \o prend son argument brut, les guillemets d'une interpolation
-- quotée finiraient dans le nom du fichier.
\o :out

COPY (
  with latest_run as (
    -- Un usager peut resoumettre : ne garder que son dernier run. Même règle que la vue
    -- application_results_by_sub (worker/src/db/schema.ts) — created_at est
    -- transaction-scoped dans Postgres, donc toutes les lignes d'un même batch PHASE 2
    -- portent exactement le même timestamp. coalesce(sub, id) pour que le parcours sans
    -- FranceConnect (sub NULL) survive aussi : chaque ligne y est son propre run.
    select coalesce(allocataire_fc_sub, id::text) as run_key,
           max(created_at) as created_at
    from eligibility_results
    group by coalesce(allocataire_fc_sub, id::text)
  ),
  api as (
    -- Dernier appel API Particulier réussi par (job_id, action). job_id vaut le sub et est
    -- donc identique entre deux resoumissions : c'est l'ordre sur created_at qui isole le
    -- run courant. Les 'action' sont les RESOURCE_META[*].resource du worker
    -- (worker/src/eligibility/client.ts).
    --
    -- Les appels du pivot seuls : le CNOUS est aussi interrogé sur les enfants du foyer, sous la
    -- même action, et la bourse d'un enfant n'a rien à dire du parent. Ce que ces appels-là ont
    -- rendu, le worker l'a écrit sur la ligne de l'enfant (situation, ine).
    select distinct on (job_id, action) job_id, action, response_payload
    from eligibility_history
    where actor = 'api_particulier' and status = 'success'
      and coalesce(subject, 'self') <> 'enfant'
    order by job_id, action, created_at desc
  )
  select
    -- La clé du write-back : portée jusqu'au CSV final pour que writeback_verdict.sql sache
    -- quelles lignes marquer.
    r.id as eligibility_result_id,
    r.source,
    r.created_at,
    r.allocataire_fc_sub,

    -- allocataire_identite = identité pivot FranceConnect, sub exclu (il a sa colonne).
    r.allocataire_identite ->> 'family_name'        as "allocataire-nom_naissance",
    -- Nom d'usage servi par FranceConnect (scope preferred_username), stocké par le worker.
    -- Ne sert qu'au rapprochement : la CNAF range un nom d'usage (RESPDOS) dans le
    -- `allocataire.nom` de la base, la MSA un nom de naissance.
    r.allocataire_identite ->> 'preferred_username' as "allocataire-nom_usage",
    r.allocataire_identite ->> 'given_name'         as "allocataire-prenom",
    r.allocataire_identite ->> 'birthdate'          as "allocataire-date_naissance",
    r.allocataire_identite ->> 'gender'             as "allocataire-genre",
    r.allocataire_identite ->> 'birthplace'         as "allocataire-code_insee_naissance",
    r.allocataire_identite ->> 'birthcountry'       as "allocataire-code_pays_naissance",
    r.allocataire_identite ->> 'email'              as "allocataire-courriel",

    -- enfant_identite ne porte ni genre ni sexe : il est récupéré côté pandas dans qf_enfants,
    -- le tableau brut de la réponse quotient_familial (clean_fc_lib.resolve_enfant_genre).
    r.enfant_identite ->> 'family_name' as enfant_nom,
    r.enfant_identite ->> 'given_name'  as enfant_prenom,
    r.enfant_identite ->> 'birthdate'   as enfant_date_naissance,
    -- Nom d'usage de l'enfant, que le worker reprend de qf_enfants[].nom_usage et stocke sans
    -- jamais nommer l'enfant par lui. Absent des lignes écrites avant ce stockage :
    -- clean_fc_lib.resolve_beneficiaire_nom_usage le retrouve alors dans qf_enfants.
    r.enfant_identite ->> 'preferred_username' as enfant_nom_usage,

    -- eligibility_results ne mémorise pas QUELLE aide a rendu la personne éligible. Ces
    -- payloads sont ce qui permet de reconstruire la route (jeune/AEEH/AAH/boursier) dans
    -- clean_fc_lib.resolve_situation, et l'organisme dans resolve_organisme.
    qf.response_payload -> 'data' -> 'quotient_familial' ->> 'valeur'        as qf_valeur,
    qf.response_payload -> 'data' -> 'quotient_familial' ->> 'fournisseur'   as qf_fournisseur,
    qf.response_payload -> 'data' -> 'enfants'                               as qf_enfants,
    -- Adresse du foyer telle que la caisse la tient : devient adresse_allocataire
    -- (clean_fc_lib.qf_adresse_columns), sauf si le complément CNAF en trouve une.
    qf.response_payload -> 'data' -> 'adresse'                               as qf_adresse,
    aah.response_payload   -> 'data' ->> 'est_beneficiaire'                  as aah_est_beneficiaire,
    -- Sur une ligne 'enfant', la bourse est celle de l'enfant, interrogé depuis la connexion du
    -- parent : le worker l'a tranchée dans `situation`.
    case when r.source = 'enfant'
         then (r.situation = 'boursier')::text
         else crous.response_payload -> 'data' -> 'statut_boursier' ->> 'est_boursier'
    end as crous_est_boursier,

    -- Ce qui sert au RAPPROCHEMENT avec la base bénéficiaires (match_beneficiaires.sql),
    -- et à rien d'autre : ces deux colonnes ne survivent pas au nettoyage.
    --
    -- `allocataires` est l'allocataire tel que la CAF ou la MSA l'écrit — nom de naissance
    -- ET nom d'usage, prénoms, sexe — c'est-à-dire dans le vocabulaire même du fichier
    -- partenaire qu'on cherche à retrouver. Le pivot FranceConnect, lui, donne l'état civil ;
    -- son nom d'usage (preferred_username, plus haut) ne sert que de repli quand cette
    -- réponse n'en porte pas : apparier CAF contre CAF d'abord évite la divergence.
    qf.response_payload -> 'data' -> 'allocataires'                          as qf_allocataires,

    -- L'INE, jointure EXACTE avec beneficiaires.allocataire_matricule sur les lignes CNOUS, qui y
    -- rangent l'INE du boursier. La réponse quotient_familial, elle, ne porte aucun
    -- identifiant de foyer : il n'existe pas d'équivalent pour CNAF et MSA.
    --
    -- Le même INE, que l'étudiant se connecte ou que son parent le fasse, est ce qui leur sert le
    -- même code. `r.ine` d'abord ; la réponse du pivot pour les lignes 'self' antérieures à la
    -- colonne. Jamais celle du pivot sur une ligne 'enfant'.
    case when r.source = 'enfant'
         then r.ine
         else coalesce(r.ine, crous.response_payload -> 'data' ->> 'ine')
    end as crous_ine

  from eligibility_results r

  join latest_run l
    on l.run_key = coalesce(r.allocataire_fc_sub, r.id::text)
   and l.created_at = r.created_at

  -- dss.allocation_enfant_handicape_identite n'est volontairement PAS joint : ses lignes
  -- d'historique ne portent pas le childIndex (action identique pour tous les enfants d'un
  -- même job), elles ne sont donc rattachables à aucun enfant en particulier. La route AEEH
  -- se redéduit sans elles — quotient + fenêtre de naissance suffisent, exactement comme
  -- dans worker/src/eligibility/candidates.ts.
  left join api qf
    on qf.job_id = r.job_id
   and qf.action = 'dss.quotient_familial_identite'
  left join api aah
    on aah.job_id = r.job_id
   and aah.action = 'dss.allocation_adulte_handicape_identite'
  left join api crous
    on crous.job_id = r.job_id
   and crous.action = 'cnous.etudiant_boursier_identite'

  where r.verdict = 'eligible_pending'
    -- Second garde-fou, complémentaire du filtre ci-dessus : une resoumission crée des
    -- lignes NEUVES en 'eligible_pending' pour quelqu'un déjà servi lors d'un run précédent,
    -- et latest_run les retiendrait. On écarte donc tout bénéficiaire (même sub, même
    -- source, même identité enfant) portant déjà un 'eligible_confirmed' avec un code.
    and not exists (
      select 1
      from eligibility_results prev
      where prev.verdict = 'eligible_confirmed'
        and prev.pass_sport_code is not null
        and prev.allocataire_fc_sub = r.allocataire_fc_sub
        and prev.source = r.source
        and coalesce(prev.enfant_identite ->> 'given_name',  '') = coalesce(r.enfant_identite ->> 'given_name',  '')
        and coalesce(prev.enfant_identite ->> 'family_name', '') = coalesce(r.enfant_identite ->> 'family_name', '')
        and coalesce(prev.enfant_identite ->> 'birthdate',   '') = coalesce(r.enfant_identite ->> 'birthdate',   '')
    )

  order by r.created_at, r.id
) TO STDOUT WITH (format csv, header, force_quote *);

\o

\echo 'export terminé ->' :out
