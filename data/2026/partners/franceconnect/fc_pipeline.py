"""Les étapes Python de la source FranceConnect, en bibliothèque et en ligne de commande.

Le processus complet est décrit par README.md. Ses étapes Python vivent ici, derrière une
CLI à huit sous-commandes :

    python fc_pipeline.py clean          # étape 2 — export brut -> schéma PSP
    python fc_pipeline.py split-matched  # étape 2b — écarter les bénéficiaires déjà en base
    python fc_pipeline.py enrich-cnaf    # étape 2c — matricule, caisse et adresse CNAF
    python fc_pipeline.py codes          # étape 3 — un code par bénéficiaire
    python fc_pipeline.py writeback      # étape 4a — CSV de prod + couples pour le SQL
    python fc_pipeline.py campagne       # « ouverte » ou « fermee », pour les scripts shell
    python fc_pipeline.py adresses-qf    # réparation — adresse QF des codes déjà fabriqués
    python fc_pipeline.py matricules-cnaf-prepare  # réparation — origine et matricule CNAF,
    python fc_pipeline.py matricules-cnaf-build    # avant puis après export_cnaf_candidats.sql

Ce module est le seul endroit où ces enchaînements existent : les notebooks du dossier
l'appellent, et run_fc_pipeline.sh — le point d'entrée de la cron — aussi. Un passage
automatique et un passage à la main font donc exactement la même chose.

Chaque fonction renvoie un dict de comptes plutôt que de les afficher : le notebook les
imprime, la cron les journalise, un test s'appuie dessus.

La logique métier, elle, n'est pas ici : le nettoyage appelle clean_fc_lib.py et
partners_lib.py, la génération de codes appelle ../generate_codes_lib.py.

Voir test_fc_pipeline.py pour les tests unitaires.
"""

import argparse
import csv
import os
import sys
from pathlib import Path

import pandas as pd

# Les modules appelés vivent à trois niveaux différents de data/ : ce fichier est aussi un
# script, lançable depuis n'importe quel dossier, il rend donc ces trois racines importables
# avant de les importer. Les notebooks font la même chose depuis leur propre dossier.
FC_DIR = Path(__file__).resolve().parent
PARTNERS_DIR = FC_DIR.parent
DATA_DIR = PARTNERS_DIR.parent.parent

for _root in (DATA_DIR, PARTNERS_DIR, FC_DIR):
    if str(_root) not in sys.path:
        sys.path.insert(0, str(_root))

import clean_fc_lib as fc  # noqa: E402
import cnaf_enrichment_lib as enrichment  # noqa: E402
import generate_codes_lib as codes  # noqa: E402
import partners_lib as partners  # noqa: E402

# Nom FIGÉ, attendu tel quel par writeback_verdict.sql et check_writeback.sql : \copy est la
# seule commande psql qui n'interpole aucune variable dans ses arguments, le chemin ne peut
# donc pas lui être passé. Il est écrit à côté des .sql, c'est-à-dire dans ce dossier.
WRITEBACK_FILENAME = 'fc_2026_writeback.csv'

# Ce que l'identité pivot FranceConnect donne en plus du tronc commun des fichiers
# partenaires : ni la CNAF ni le CNOUS n'exportent la date et le lieu de naissance de
# l'allocataire. Plus `origine`, qui distingue un code fabriqué ici d'un code de fichier.
ALLOCATAIRE_EXTRA_FIELDS = {
    'date_naissance': 'allocataire-date_naissance',
    'code_insee_commune_naissance': 'allocataire-code_insee_naissance',
    'code_pays_naissance': 'allocataire-code_pays_naissance',
    'origine': 'allocataire-origine',
}

SOURCE = 'FC'


# --- Étape 2 : nettoyage ----------------------------------------------------------

def clean(input_filepath, output_filepath, match_filepath=None, cnaf_extra_filepath=None) -> dict:
    """Transforme l'export brut de eligibility_results en CSV au schéma de production.

    L'export SQL sort en CSV standard (séparateur virgule). dtype=str et
    keep_default_na=False pour que rien ne soit deviné : les codes INSEE gardent leur zéro de
    tête et une chaîne "NA" reste une chaîne.

    `match_filepath` reçoit, en plus, les colonnes que le rapprochement avec la base
    bénéficiaires interroge (fc.MATCH_COLUMNS) — un second fichier plutôt que des colonnes de
    plus dans le premier, pour que le CSV de production garde exactement le schéma PSP.

    `cnaf_extra_filepath` receives the beneficiaire_cnaf_extra_field row of every beneficiary
    (fc.build_cnaf_extra_field_rows), in a side file for the same reason: split_writeback joins
    it to the coded rows to build the CSV injected into lamp01, never into production.
    """
    df = pd.read_csv(
        input_filepath, sep=',', encoding='utf-8', dtype=str, keep_default_na=False,
    )
    lignes_lues = len(df)

    # Genre des enfants : `enfant_identite` ne le porte pas, il est retrouvé par appariement
    # sur (nom, prénoms, date de naissance) dans le tableau `enfants` de la réponse quotient
    # familial. Un compte non nul mérite un coup d'œil : il signale un décalage entre
    # l'identité persistée et la réponse d'origine.
    df, genres_non_resolus = fc.resolve_enfant_genre(df)

    # Identité de l'allocataire dans le vocabulaire de la CAF/MSA : ce que le rapprochement
    # avec la base bénéficiaires interroge (match_beneficiaires.sql). Un compte non nul
    # d'allocataires non résolus n'est pas une anomalie — la route AAH n'appelle pas
    # quotient_familial et n'a donc aucun tableau `allocataires`.
    df, allocataires_non_resolus = fc.resolve_allocataire_caf(df)

    # Le second allocataire du couple, quand la réponse quotient_familial en identifie un :
    # les stratégies AEEH/QF du rapprochement apparient si au moins un des deux allocataires
    # du foyer correspond.
    df, conjoints_identifies = fc.resolve_allocataire_conjoint(df)

    # Nom d'usage du bénéficiaire, seconde variante de la clé de rapprochement : celui que le
    # worker stocke dans enfant_identite, sinon celui de qf_enfants pour les lignes plus
    # anciennes ; sur une ligne 'self', celui de l'allocataire — d'où l'ordre, après
    # resolve_allocataire_caf.
    df = fc.resolve_beneficiaire_nom_usage(df)

    # Projection vers le schéma PSP : le bénéficiaire est l'enfant sur les lignes 'enfant',
    # l'allocataire connecté lui-même sur les lignes 'self'. Crée aussi la charpente
    # allocataire-* / adresse_allocataire-* que les sérialiseurs JSON consomment plus bas.
    df = fc.build_psp_columns(df)

    # Situation : quelle aide ouvre le droit. Reconstruite depuis les réponses brutes d'API
    # Particulier, en rejouant les règles de worker/src/eligibility/candidates.ts (fenêtres de
    # naissance et seuil de quotient compris). Puis l'organisme : la caisse d'où vient le
    # droit.
    df, sans_situation = fc.resolve_situation(df)
    df = fc.resolve_organisme(df)

    # Sérialisation des deux colonnes JSON du schéma de production. À faire AVANT le filtre
    # des lignes incomplètes : celui-ci supprime au passage les colonnes entièrement nulles,
    # et sur cette source une partie de la charpente l'est (ni code organisme, ni téléphone —
    # FranceConnect n'en fournit aucun ; ni adresse sans réponse quotient_familial).
    df = partners.add_allocataire_json_column(df, extra_fields=ALLOCATAIRE_EXTRA_FIELDS)
    df = partners.add_adresse_allocataire_json_column(df, extra_fields=fc.ADRESSE_EXTRA_FIELDS)

    # Retrait des colonnes de travail et de la charpente, désormais repliées dans les deux
    # colonnes JSON. eligibility_result_id survit : c'est la clé du write-back de l'étape 4.
    df = fc.drop_intermediate_columns(df)

    # Lignes inexploitables : sans l'une de ces valeurs on ne peut pas générer de code. On
    # ajoute `situation` aux colonnes obligatoires habituelles — une ligne sans route
    # identifiée n'a rien à faire en base.
    df_valid = partners.filter_rows_missing_required_fields(
        df, required_columns=partners.NECESSARY_COLUMNS + ['situation'])
    lignes_ecartees = len(df) - len(df_valid)

    # Mise en forme finale, identique aux autres sources.
    df_valid = partners.normalize_identity_casing(df_valid)
    if 'allocataire-courriel' in df_valid.columns:
        df_valid = partners.normalize_email_casing(df_valid)
    df_valid = partners.shift_birthdate_by_hours(df_valid)

    # Déduplication sur l'identité seule (voir fc.FC_DEDUPLICATION_KEY_COLUMNS) : un même
    # enfant peut être remonté par ses DEUX parents, chacun avec son propre sub. Garder le
    # sub ou le courriel dans la clé laisserait passer deux lignes, donc deux codes, pour un
    # seul bénéficiaire.
    df_final, doublons = partners.drop_duplicate_beneficiaries(
        df_valid, subset_columns=fc.FC_DEDUPLICATION_KEY_COLUMNS)

    # Puis sur l'INE : l'étudiant et son parent remontent le même boursier sous deux identités
    # que la clé ci-dessus ne réunit pas.
    df_final, doublons_ine = fc.drop_duplicate_ine(df_final)

    # Garde-fous avant écriture : le CSV doit porter une clé de write-back par ligne, et pas
    # encore de code — c'est l'étape 3 qui les fabrique.
    assert df_final['eligibility_result_id'].notna().all()
    assert df_final['eligibility_result_id'].is_unique
    assert 'id_psp' not in df_final.columns

    # Les candidats au rapprochement, tirés du DataFrame FINAL pour qu'ils soient exactement
    # les lignes qui continuent. Écrit avant le retrait des colonnes `match-*`, qui n'ont
    # rien à faire dans le CSV de production.
    candidats = fc.build_match_candidates(df_final)
    if match_filepath is not None:
        candidats.to_csv(match_filepath, sep=';', index=False, encoding='utf-8')

    if cnaf_extra_filepath is not None:
        fc.build_cnaf_extra_field_rows(df_final).to_csv(
            cnaf_extra_filepath, sep=';', index=False, encoding='utf-8')

    df_final = df_final.drop(
        columns=[c for c in df_final.columns if c.startswith('match-')])

    # QUOTE_ALL et sep=';' : le format exact que relit l'étape 3.
    df_final.to_csv(
        output_filepath, sep=';', index=False, encoding='utf-8', quoting=csv.QUOTE_ALL)

    return {
        'lignes_lues': lignes_lues,
        'genres_non_resolus': genres_non_resolus,
        'allocataires_caf_non_resolus': allocataires_non_resolus,
        'sans_situation': sans_situation,
        'lignes_ecartees': lignes_ecartees,
        'doublons_retires': doublons,
        'doublons_ine_retires': doublons_ine,
        'beneficiaires': len(df_final),
        'genre_M': len(df_final[df_final['genre'] == 'M']),
        'genre_F': len(df_final[df_final['genre'] == 'F']),
        'par_organisme_situation': df_final[['organisme', 'situation']].value_counts(),
        'avec_ine': int((candidats['ine'] != '').sum()),
        # La part des gens qui ont un nom d'usage distinct : c'est elle qui dit ce que la
        # seconde variante de la clé rapporte réellement.
        'allocataires_avec_nom_usage': int((candidats['allocataire_nom_usage'] != '').sum()),
        'beneficiaires_avec_nom_usage': int((candidats['beneficiaire_nom_usage'] != '').sum()),
        # Ce que l'élargissement aux deux allocataires du foyer apporte réellement au
        # rapprochement : les lignes lues avec conjoint identifié, puis les candidats finaux
        # qui le portent encore.
        'conjoints_identifies': conjoints_identifies,
        'candidats_avec_conjoint': int(
            ((candidats['conjoint_nom'] != '') | (candidats['conjoint_nom_usage'] != '')).sum()),
        'sortie': str(output_filepath),
        'candidats_rapprochement': str(match_filepath) if match_filepath else '(non écrit)',
        'champs_cnaf': str(cnaf_extra_filepath) if cnaf_extra_filepath else '(non écrit)',
    }


# --- Étape 2b : mise à l'écart des bénéficiaires déjà connus de la base ------------

def split_matched(cleaned_filepath, unmatched_ids_filepath, output_filepath) -> dict:
    """Ne garde du CSV nettoyé que les lignes que match_beneficiaires.sql n'a pas retrouvées.

    Ce sont elles, et elles seules, qui continuent vers la génération de codes : les
    appariées ont déjà un id_psp en base, leur en fabriquer un second est exactement ce que
    le rapprochement existe pour empêcher.
    """
    df = pd.read_csv(
        cleaned_filepath, sep=';', encoding='utf-8', dtype=str, keep_default_na=False,
        quoting=csv.QUOTE_ALL,
    )
    non_apparies = pd.read_csv(
        unmatched_ids_filepath, sep=';', encoding='utf-8', dtype=str, keep_default_na=False,
    )

    assert 'eligibility_result_id' in non_apparies.columns, \
        "le fichier des non-appariés ne vient pas de match_beneficiaires.sql"

    a_garder = df['eligibility_result_id'].isin(set(non_apparies['eligibility_result_id']))
    df_restant = df[a_garder]

    df_restant.to_csv(
        output_filepath, sep=';', index=False, encoding='utf-8', quoting=csv.QUOTE_ALL)

    return {
        'lus': len(df),
        'apparies_ecartes': len(df) - len(df_restant),
        'restants': len(df_restant),
        'sortie': str(output_filepath),
    }


# --- Étape 2c : complément CNAF des non-appariés CAF --------------------------------

def enrich_cnaf(unmatched_filepath, match_filepath, cnaf_candidats_filepath, output_filepath,
                report_filepath, confirmed_filepath) -> dict:
    """Complete the non-matched CAF rows with the CNAF's matricule, code organisme and address.

    Reads the CSV split_matched wrote, the match candidates clean wrote, and the CNAF rows
    export_cnaf_candidats.sql exported from lamp01 (cnaf_enrichment_lib). Writes:
    - the rows still needing a code, the 'unique' ones completed, which `codes` then reads;
    - the 'unique' rows whose child already holds a code, with that code, in
      writeback_confirmed.sql's format: they get it back instead of a second one;
    - the report of every CAF row tried.
    """
    df = pd.read_csv(
        unmatched_filepath, sep=';', encoding='utf-8', dtype=str, keep_default_na=False,
        quoting=csv.QUOTE_ALL,
    )
    candidats = pd.read_csv(
        match_filepath, sep=';', encoding='utf-8', dtype=str, keep_default_na=False)
    cnaf_candidats = pd.read_csv(
        cnaf_candidats_filepath, sep=';', encoding='utf-8', dtype=str, keep_default_na=False)

    df_complete, rapport = enrichment.enrich(df, candidats, cnaf_candidats)
    redonnes = enrichment.existing_codes(rapport)
    df_a_coder = df_complete[~df_complete['eligibility_result_id'].isin(
        redonnes['eligibility_result_id'])]
    assert len(df_a_coder) + len(redonnes) == len(df)

    df_a_coder.to_csv(
        output_filepath, sep=';', index=False, encoding='utf-8', quoting=csv.QUOTE_ALL)
    redonnes.to_csv(confirmed_filepath, sep=';', index=False, encoding='utf-8')
    rapport.to_csv(report_filepath, sep=';', index=False, encoding='utf-8')

    return {
        'lus': len(df),
        **enrichment.summarize(rapport),
        'a_coder': len(df_a_coder),
        'lignes_cnaf_lues': len(cnaf_candidats),
        'sortie': str(output_filepath),
        'codes_redonnes_sortie': str(confirmed_filepath),
        'rapport': str(report_filepath),
    }


# --- Étape 4a : découpage du fichier daté -----------------------------------------

def split_writeback(with_codes_filepath, writeback_filepath, prod_filepath,
                    cnaf_extra_filepath=None, lamp_filepath=None) -> dict:
    """Sépare le fichier daté en couples pour le SQL et CSV de production.

    L'étape 3 recopie toutes les colonnes d'entrée et ne fait qu'en ajouter : le CSV qu'elle
    produit porte donc à la fois `eligibility_result_id` (venu de l'export SQL) et le
    `id_psp` fraîchement fabriqué. D'où deux fichiers :

      - `fc_2026_writeback.csv`, deux colonnes, entrée de writeback_verdict.sql ;
      - le CSV de prod, débarrassé de la colonne technique, qui n'existe que pour le
        write-back et n'a rien à faire dans la table des bénéficiaires.

    With `cnaf_extra_filepath` and `lamp_filepath`, a third file for lamp01: the production CSV
    joined to the beneficiaire_cnaf_extra_field columns clean wrote, which the production drop
    injector would refuse. Every check runs before any file is written.
    """
    assert (cnaf_extra_filepath is None) == (lamp_filepath is None), \
        "le fichier des champs CNAF et le CSV lamp01 vont ensemble"

    df = pd.read_csv(
        with_codes_filepath, sep=';', encoding='utf-8', dtype=str, keep_default_na=False,
        quoting=csv.QUOTE_ALL,
    )

    # Garde-fous : sans ces deux colonnes le write-back n'a aucun sens, et un id_psp manquant
    # écrirait un code vide en base.
    assert 'eligibility_result_id' in df.columns, "colonne absente — le CSV ne vient pas de la source FC"
    assert 'id_psp' in df.columns, "colonne absente — l'étape 3 n'a pas tourné"
    assert df['eligibility_result_id'].ne('').all()
    assert df['id_psp'].ne('').all()
    assert df['eligibility_result_id'].is_unique
    assert df['id_psp'].is_unique

    prod = df.drop(columns=['eligibility_result_id'])
    assert not [colonne for colonne in prod.columns if colonne.startswith('cnaf_')], \
        "colonnes cnaf_* dans le CSV de prod — l'injecteur de production les refuserait"

    lamp = None if lamp_filepath is None else _join_cnaf_extra_fields(df, cnaf_extra_filepath)

    # Le couple que writeback_verdict.sql attend, en-tête compris, séparateur ';'.
    df[['eligibility_result_id', 'id_psp']].to_csv(
        writeback_filepath, sep=';', index=False, encoding='utf-8')

    prod.to_csv(prod_filepath, sep=';', index=False, encoding='utf-8', quoting=csv.QUOTE_ALL)

    stats = {
        'beneficiaires': len(df),
        'writeback': str(writeback_filepath),
        'prod': str(prod_filepath),
    }

    if lamp is not None:
        lamp.to_csv(lamp_filepath, sep=';', index=False, encoding='utf-8', quoting=csv.QUOTE_ALL)
        stats['lamp01'] = str(lamp_filepath)
        stats['champs_cnaf_remplis'] = int((lamp['cnaf_allocataire_nom_naissance'] != '').sum())

    return stats


def _join_cnaf_extra_fields(with_codes: pd.DataFrame, cnaf_extra_filepath) -> pd.DataFrame:
    """The coded rows plus their beneficiaire_cnaf_extra_field columns, without the result id.

    A coded row missing from the side file would inject a CAF code no CAF strategy can match
    again, so it fails the step instead.
    """
    cnaf_extra = pd.read_csv(
        cnaf_extra_filepath, sep=';', encoding='utf-8', dtype=str, keep_default_na=False)

    lamp = with_codes.merge(
        cnaf_extra, on='eligibility_result_id', how='left', validate='1:1', indicator=True)
    assert lamp['_merge'].eq('both').all(), \
        "des bénéficiaires codés n'ont aucune ligne dans le fichier des champs CNAF"

    return lamp.drop(columns=['eligibility_result_id', '_merge'])


def prod_filepath_for(with_codes_filepath) -> str:
    """`AAAA-MM-JJ-fc-with-codes.csv` -> `AAAA-MM-JJ-fc-prod.csv`, au même endroit."""
    return str(with_codes_filepath).replace('-with-codes.csv', '-prod.csv')


# --- Réparation : adresse QF des codes déjà fabriqués ------------------------------

# Nom FIGÉ, attendu tel quel par reparation_adresse_qf_lamp01.sql et
# reparation_adresse_qf_lca.sql, pour la même raison que WRITEBACK_FILENAME.
ADRESSES_QF_FILENAME = 'fc_2026_adresses_qf.csv'


def adresses_qf(worker_export_filepath, output_filepath) -> dict:
    """The `id_psp;adresse_allocataire` couples of the codes this pipeline minted.

    Reads export_adresses_qf.sql's output (CSV, comma) and builds each address exactly as
    clean does for a new code. Codes whose answer yields an empty address are left out: there
    is nothing to write for them.
    """
    df = pd.read_csv(worker_export_filepath, sep=',', encoding='utf-8', dtype=str,
                     keep_default_na=False)
    adresses = [
        partners.to_json_adresse_without_null(fc.qf_adresse_columns(adresse),
                                              extra_fields=fc.ADRESSE_EXTRA_FIELDS)
        for adresse in df['qf_adresse']]
    couples = pd.DataFrame({'id_psp': df['id_psp'], 'adresse_allocataire': adresses},
                           columns=['id_psp', 'adresse_allocataire'], dtype=str)
    vides = couples['adresse_allocataire'] == '{}'
    couples = couples[~vides]

    assert couples['id_psp'].is_unique
    couples.to_csv(output_filepath, sep=';', index=False, encoding='utf-8', quoting=csv.QUOTE_ALL)

    return {
        'codes_lus': len(df),
        'adresses_vides': int(vides.sum()),
        'adresses': len(couples),
        'avec_code_postal': sum('"code_postal"' in a for a in couples['adresse_allocataire']),
        'sortie': str(output_filepath),
    }


# --- Réparation : origine, matricule et adresse CNAF des codes déjà fabriqués -------

# Noms FIGÉS : export_cnaf_candidats.sql lit le premier, reparation_codes_fc_lamp01.sql et
# reparation_codes_fc_lca.sql le second, pour la même raison que WRITEBACK_FILENAME.
NON_APPARIES_FILENAME = 'fc_2026_non_apparies.csv'
CODES_FC_FILENAME = 'fc_2026_codes_fc.csv'


def _read_semicolon_csv(filepath) -> pd.DataFrame:
    return pd.read_csv(filepath, sep=';', encoding='utf-8', dtype=str, keep_default_na=False)


def matricules_cnaf_prepare(worker_export_filepath, codes_filepath, export_filepath,
                            cleaned_filepath, match_filepath, unmatched_filepath) -> dict:
    """Cleans the codes export_codes_fabriques.sql exported, as clean does for new ones.

    Writes the eligibility_result_id;id_psp of every code, the export without its code (clean
    refuses one), clean's two outputs, and its CAF rows in the shape export_cnaf_candidats.sql
    reads, for matricules_cnaf_build once lamp01 has answered.
    """
    df = pd.read_csv(worker_export_filepath, sep=',', encoding='utf-8', dtype=str,
                     keep_default_na=False)
    fabriques = df[['eligibility_result_id', 'pass_sport_code']].rename(
        columns={'pass_sport_code': 'id_psp'})
    assert fabriques['id_psp'].is_unique
    assert fabriques['eligibility_result_id'].is_unique, "deux codes pour une même ligne du worker"
    fabriques.to_csv(codes_filepath, sep=';', index=False, encoding='utf-8')
    df.drop(columns='pass_sport_code').to_csv(
        export_filepath, index=False, encoding='utf-8', quoting=csv.QUOTE_ALL)

    stats_clean = clean(export_filepath, cleaned_filepath, match_filepath)

    cleaned = pd.read_csv(cleaned_filepath, sep=';', encoding='utf-8', dtype=str,
                          keep_default_na=False, quoting=csv.QUOTE_ALL)
    caf = cleaned[enrichment.select_caf(cleaned)]
    caf[enrichment.CNAF_EXPORT_INPUT_COLUMNS].to_csv(
        unmatched_filepath, sep=';', index=False, encoding='utf-8', quoting=csv.QUOTE_ALL)

    return {
        'codes': len(fabriques),
        'nettoyes': len(cleaned),
        'ecartes_par_clean': len(fabriques) - len(cleaned),
        'candidats_caf': len(caf),
        'par_organisme_situation': stats_clean['par_organisme_situation'],
        'sortie': str(unmatched_filepath),
    }


def matricules_cnaf_build(codes_filepath, cleaned_filepath, match_filepath,
                          cnaf_candidats_filepath, output_filepath, duplicates_filepath,
                          report_filepath) -> dict:
    """The row reparation_codes_fc_*.sql writes for each code, after the CNAF matching.

    Runs enrich, the cron's CNAF complement, on the CAF codes matricules_cnaf_prepare kept.
    Every code gets a row, for its origine; only a 'unique' one the connected allocataire
    reached carries the CNAF matricule, code organisme and address. A 'unique' child already
    holding another CAF code under that matricule follows the same rule, and is listed.
    """
    fabriques = _read_semicolon_csv(codes_filepath)
    cleaned = pd.read_csv(cleaned_filepath, sep=';', encoding='utf-8', dtype=str,
                          keep_default_na=False, quoting=csv.QUOTE_ALL)
    candidats = _read_semicolon_csv(match_filepath)
    cnaf_candidats = _read_semicolon_csv(cnaf_candidats_filepath)

    df_complete, rapport = enrichment.enrich(cleaned, candidats, cnaf_candidats)
    rapport = enrichment.without_own_code(rapport, fabriques)
    lignes, doublons = enrichment.repair_rows(fabriques, df_complete, rapport)
    assert len(lignes) == len(fabriques)

    lignes.to_csv(output_filepath, sep=';', index=False, encoding='utf-8', quoting=csv.QUOTE_ALL)
    doublons.to_csv(duplicates_filepath, sep=';', index=False, encoding='utf-8')
    rapport.to_csv(report_filepath, sep=';', index=False, encoding='utf-8')

    resume = enrichment.summarize(rapport)
    del resume['codes_redonnes']
    return {
        'codes': len(fabriques),
        **resume,
        'doublons': len(doublons),
        'doublons_completes': int(doublons['complete'].sum()),
        'lignes_cnaf_lues': len(cnaf_candidats),
        'sortie': str(output_filepath),
        'doublons_sortie': str(duplicates_filepath),
        'rapport': str(report_filepath),
    }


# --- CLI ---------------------------------------------------------------------------

def print_stats(stats: dict) -> None:
    """Affiche les comptes d'une étape — les notebooks s'en servent aussi."""
    for key, value in stats.items():
        if isinstance(value, pd.Series):
            print(f"{key} :\n{value.to_string()}")
        else:
            print(f"{key} : {value}")


def _required_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise SystemExit(f"variable d'environnement manquante : {name}")
    return value


def _cmd_clean(args) -> dict:
    return clean(
        args.input or _required_env('FC_EXPORT_PATHFILE_2026'),
        args.output or _required_env('DB_FC_EXPORT_2026'),
        args.match_out,
        args.cnaf_extra_out,
    )


def _cmd_split_matched(args) -> dict:
    return split_matched(
        args.input or _required_env('DB_FC_EXPORT_2026'),
        args.unmatched_ids,
        args.output,
    )


def _cmd_enrich_cnaf(args) -> dict:
    return enrich_cnaf(args.input, args.match_candidates, args.cnaf_candidats, args.output,
                       args.report, args.confirmed_out)


def _cmd_codes(args) -> dict:
    input_filepath = args.input or _required_env('DB_FC_EXPORT_2026')

    return codes.generate_codes_for_file(
        input_filepath,
        args.output or codes.dated_output_path(input_filepath, SOURCE),
        args.existing_codes or _required_env('EXISTING_CODES_PATHFILE_2026'),
    )


def _cmd_campagne(_args) -> dict:
    return {'campagne': 'fermee' if codes.campaign_closed() else 'ouverte'}


def _cmd_writeback(args) -> dict:
    with_codes = args.with_codes or os.environ.get('FC_WITH_CODES_PATHFILE_2026')
    if not with_codes:
        # Par défaut, le fichier que `codes` vient d'écrire aujourd'hui.
        with_codes = codes.dated_output_path(_required_env('DB_FC_EXPORT_2026'), SOURCE)

    return split_writeback(
        with_codes,
        args.writeback_out or str(FC_DIR / WRITEBACK_FILENAME),
        args.prod_out or prod_filepath_for(with_codes),
        args.cnaf_extra,
        args.lamp_out,
    )


def _cmd_adresses_qf(args) -> dict:
    return adresses_qf(args.input, args.output)


def _cmd_matricules_cnaf_prepare(args) -> dict:
    out = Path(args.dir)
    return matricules_cnaf_prepare(
        args.input, out / 'codes.csv', out / 'codes_fabriques_sans_code.csv',
        out / 'fc_2026_clean.csv', out / 'fc_2026_match_candidates.csv',
        out / NON_APPARIES_FILENAME)


def _cmd_matricules_cnaf_build(args) -> dict:
    out = Path(args.dir)
    return matricules_cnaf_build(
        out / 'codes.csv', out / 'fc_2026_clean.csv', out / 'fc_2026_match_candidates.csv',
        args.cnaf_candidats, out / CODES_FC_FILENAME, out / 'doublons_cnaf.csv',
        out / 'rapport_matricules_cnaf.csv')


def main(argv=None) -> int:
    # Les chemins vivent dans data/.env, comme pour les notebooks ; les options de ligne de
    # commande sont là pour les surcharger, notamment le chemin daté que le shell calcule.
    try:
        from dotenv import load_dotenv
        load_dotenv(DATA_DIR / '.env')
    except ImportError:
        pass

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    subparsers = parser.add_subparsers(dest='command', required=True)

    clean_parser = subparsers.add_parser('clean', help="étape 2 — export brut -> schéma PSP")
    clean_parser.add_argument('--input', help="défaut : $FC_EXPORT_PATHFILE_2026")
    clean_parser.add_argument('--output', help="défaut : $DB_FC_EXPORT_2026")
    clean_parser.add_argument(
        '--match-out', help="candidats au rapprochement ; sans lui, aucun n'est écrit")
    clean_parser.add_argument(
        '--cnaf-extra-out',
        help="lignes beneficiaire_cnaf_extra_field des codes CAF ; sans lui, aucune n'est écrite")
    clean_parser.set_defaults(func=_cmd_clean)

    split_parser = subparsers.add_parser(
        'split-matched',
        help="étape 2b — ne garder que les bénéficiaires que la base ne connaît pas")
    split_parser.add_argument('--input', help="défaut : $DB_FC_EXPORT_2026")
    split_parser.add_argument(
        '--unmatched-ids', required=True, help="sortie non-appariés de match_beneficiaires.sql")
    split_parser.add_argument('--output', required=True, help="CSV réduit aux non-appariés")
    split_parser.set_defaults(func=_cmd_split_matched)

    enrich_parser = subparsers.add_parser(
        'enrich-cnaf',
        help="étape 2c — matricule, code organisme et adresse CNAF des non-appariés CAF")
    enrich_parser.add_argument('--input', required=True, help="sortie de split-matched")
    enrich_parser.add_argument(
        '--match-candidates', required=True, help="candidats écrits par clean --match-out")
    enrich_parser.add_argument(
        '--cnaf-candidats', required=True, help="sortie de export_cnaf_candidats.sql")
    enrich_parser.add_argument(
        '--output', required=True, help="CSV complété sans les codes redonnés, entrée de codes")
    enrich_parser.add_argument(
        '--confirmed-out', required=True,
        help="codes redonnés, entrée de writeback_confirmed.sql (nom figé fc_2026_confirmed.csv)")
    enrich_parser.add_argument('--report', required=True, help="verdict de chaque ligne CAF")
    enrich_parser.set_defaults(func=_cmd_enrich_cnaf)

    codes_parser = subparsers.add_parser('codes', help="étape 3 — un code par bénéficiaire")
    codes_parser.add_argument('--input', help="défaut : $DB_FC_EXPORT_2026")
    codes_parser.add_argument('--output', help="défaut : <entrée>/AAAA-MM-JJ-fc-with-codes.csv")
    codes_parser.add_argument('--existing-codes', help="défaut : $EXISTING_CODES_PATHFILE_2026")
    codes_parser.set_defaults(func=_cmd_codes)

    campagne_parser = subparsers.add_parser(
        'campagne', help=f"ouverte ou fermee (forçable : {codes.CLOSURE_OVERRIDE_ENV_VAR}=yes|no)")
    campagne_parser.set_defaults(func=_cmd_campagne)

    writeback_parser = subparsers.add_parser(
        'writeback', help="étape 4a — CSV de prod + couples pour writeback_verdict.sql")
    writeback_parser.add_argument('--with-codes', help="défaut : $FC_WITH_CODES_PATHFILE_2026")
    writeback_parser.add_argument(
        '--writeback-out', help=f"défaut : {WRITEBACK_FILENAME} dans ce dossier (nom figé)")
    writeback_parser.add_argument('--prod-out', help="défaut : <fichier daté>-fc-prod.csv")
    writeback_parser.add_argument(
        '--cnaf-extra', help="lignes écrites par clean --cnaf-extra-out ; exige --lamp-out")
    writeback_parser.add_argument(
        '--lamp-out', help="CSV de prod + colonnes cnaf_*, pour lamp01 ; exige --cnaf-extra")
    writeback_parser.set_defaults(func=_cmd_writeback)

    adresses_parser = subparsers.add_parser(
        'adresses-qf', help="réparation — adresse QF des codes déjà fabriqués")
    adresses_parser.add_argument('--input', required=True, help="sortie de export_adresses_qf.sql")
    adresses_parser.add_argument(
        '--output', required=True, help=f"couples id_psp;adresse_allocataire ({ADRESSES_QF_FILENAME})")
    adresses_parser.set_defaults(func=_cmd_adresses_qf)

    prepare_parser = subparsers.add_parser(
        'matricules-cnaf-prepare',
        help="réparation — nettoie les codes déjà fabriqués avant la recherche CNAF")
    prepare_parser.add_argument('--input', required=True, help="sortie de export_codes_fabriques.sql")
    prepare_parser.add_argument('--dir', required=True, help="dossier de la réparation")
    prepare_parser.set_defaults(func=_cmd_matricules_cnaf_prepare)

    build_parser = subparsers.add_parser(
        'matricules-cnaf-build',
        help=f"réparation — origine et matricule CNAF de chaque code ({CODES_FC_FILENAME})")
    build_parser.add_argument('--dir', required=True, help="dossier de matricules-cnaf-prepare")
    build_parser.add_argument(
        '--cnaf-candidats', required=True, help="sortie de export_cnaf_candidats.sql")
    build_parser.set_defaults(func=_cmd_matricules_cnaf_build)

    args = parser.parse_args(argv)
    if args.command == 'writeback' and (args.cnaf_extra is None) != (args.lamp_out is None):
        writeback_parser.error("--cnaf-extra et --lamp-out vont ensemble")
    print_stats(args.func(args))

    return 0


if __name__ == '__main__':
    raise SystemExit(main())
