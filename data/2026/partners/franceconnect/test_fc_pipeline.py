"""Tests de fc_pipeline, l'enchaînement des étapes Python de la source FranceConnect.

Les règles métier qu'il enchaîne sont testées ailleurs — test_clean_fc_lib.py pour ce qui est
propre à cette source, ../test_partners_lib.py pour ce qui est partagé. Ce qui est vérifié
ici, c'est le contrat de bout en bout : ce que le CSV d'entrée devient, et surtout ce que la
cron dépose en production.

Lancer depuis data/ : source .venv/bin/activate && pytest 2026/partners/franceconnect/test_fc_pipeline.py
"""

import csv
import json

import pandas as pd
import pytest

import fc_pipeline as pipeline

# Le schéma exact que l'étape 3 attend en entrée.
COLONNES_PSP = {
    'eligibility_result_id', 'nom', 'prenom', 'date_naissance', 'genre',
    'organisme', 'situation', 'allocataire', 'adresse_allocataire',
}


# --- Constructeurs de lignes ------------------------------------------------------
# L'export SQL sort une vingtaine de colonnes, toutes en texte : COPY ... force_quote *
# écrit un NULL en chaîne vide, et le nettoyage lit avec keep_default_na=False.

def export_row(**overrides) -> dict:
    row = {
        'eligibility_result_id': '11111111-1111-1111-1111-111111111111',
        'source': 'enfant',
        'created_at': '2026-08-01 09:00:00+00',
        'allocataire_fc_sub': 'sub-A',
        'allocataire-nom_naissance': 'MARTIN',
        'allocataire-nom_usage': '',
        'allocataire-prenom': 'Claire',
        'allocataire-date_naissance': '1985-03-02',
        'allocataire-genre': 'female',
        'allocataire-code_insee_naissance': '75056',
        'allocataire-code_pays_naissance': '99100',
        'allocataire-courriel': 'Claire@Example.org',
        'enfant_nom': 'MARTIN',
        'enfant_prenom': 'Lea',
        'enfant_date_naissance': '2015-06-01',
        'enfant_nom_usage': '',
        'qf_valeur': '650',
        'qf_fournisseur': 'CNAF',
        'qf_enfants': json.dumps([{
            'nom_naissance': 'MARTIN', 'prenoms': 'Lea',
            'date_naissance': '2015-06-01', 'sexe': 'F',
        }]),
        'qf_allocataires': '',
        'aah_est_beneficiaire': '',
        'crous_est_boursier': '',
    }
    row.update(overrides)
    return row


# The household's address as the QF answer carries it (data.adresse).
ADRESSE_QF = json.dumps({
    'destinataire': 'MADAME VORLINE TASMIRAK', 'complement_information': '',
    'complement_information_geographique': 'RESIDENCE DES BRALUNES',
    'numero_libelle_voie': '7 RUE DES QUENTAVES', 'lieu_dit': '',
    'code_postal_ville': '14400 PLOVENTIN', 'pays': 'FRANCE',
})
ADRESSE_QF_PSP = {
    'voie': '7 RUE DES QUENTAVES', 'code_postal': '14400', 'commune': 'PLOVENTIN',
    'cplt_adresse': 'RESIDENCE DES BRALUNES', 'nom_adresse_postale': 'MADAME VORLINE TASMIRAK',
}


def write_export(tmp_path, rows) -> str:
    """Écrit l'export brut comme psql le fait : virgule, tout entre guillemets."""
    filepath = tmp_path / 'fc_2026_eligible_pending.csv'
    pd.DataFrame(rows).to_csv(
        filepath, sep=',', index=False, encoding='utf-8', quoting=csv.QUOTE_ALL)
    return str(filepath)


def read_psp(filepath) -> pd.DataFrame:
    return pd.read_csv(
        filepath, sep=';', encoding='utf-8', dtype=str, keep_default_na=False,
        quoting=csv.QUOTE_ALL,
    )


# --- Étape 2 : clean --------------------------------------------------------------

def test_clean_produit_le_schema_psp(tmp_path):
    input_filepath = write_export(tmp_path, [export_row()])
    output_filepath = tmp_path / 'FC_2026.csv'

    stats = pipeline.clean(input_filepath, output_filepath)

    df = read_psp(output_filepath)
    assert set(df.columns) == COLONNES_PSP
    assert stats['beneficiaires'] == 1
    assert df.loc[0, 'nom'] == 'MARTIN'
    assert df.loc[0, 'prenom'] == 'LEA'
    assert df.loc[0, 'genre'] == 'F'
    assert df.loc[0, 'situation'] == 'jeune'
    assert df.loc[0, 'organisme'] == 'CAF'
    # l'identité de l'allocataire est repliée dans la colonne JSON
    assert json.loads(df.loc[0, 'allocataire'])['prenom'] == 'CLAIRE'
    # what tells a code minted here from one injected from a partner file
    assert json.loads(df.loc[0, 'allocataire'])['origine'] == 'FC'


def test_clean_conserve_la_cle_du_writeback(tmp_path):
    """Sans elle, l'étape 4 ne saurait pas quelles lignes marquer en base."""
    input_filepath = write_export(tmp_path, [export_row()])
    output_filepath = tmp_path / 'FC_2026.csv'

    pipeline.clean(input_filepath, output_filepath)

    df = read_psp(output_filepath)
    assert df.loc[0, 'eligibility_result_id'] == '11111111-1111-1111-1111-111111111111'
    # pas encore de code : c'est l'étape 3 qui les fabrique
    assert 'id_psp' not in df.columns


def test_clean_deduplique_un_enfant_remonte_par_ses_deux_parents(tmp_path):
    """Deux subs, deux lignes, un seul bénéficiaire — sinon deux codes pour un enfant."""
    autre_parent = export_row(
        eligibility_result_id='22222222-2222-2222-2222-222222222222',
        allocataire_fc_sub='sub-B',
        allocataire_prenom='Marc',
        **{'allocataire-courriel': 'marc@example.org'},
    )
    autre_parent.pop('allocataire_prenom')
    input_filepath = write_export(tmp_path, [export_row(), autre_parent])
    output_filepath = tmp_path / 'FC_2026.csv'

    stats = pipeline.clean(input_filepath, output_filepath)

    assert stats['doublons_retires'] == 1
    assert stats['beneficiaires'] == 1


def test_clean_ecarte_une_ligne_sans_situation(tmp_path):
    # 21 ans au 31/12/2026 : hors fenêtre QF comme hors fenêtre AEEH, donc aucune route
    # ne s'ouvre quel que soit le quotient.
    orphelin = export_row(
        eligibility_result_id='33333333-3333-3333-3333-333333333333',
        qf_valeur='1200', enfant_prenom='Paul', enfant_date_naissance='2005-02-02',
        qf_enfants=json.dumps([{
            'nom_naissance': 'MARTIN', 'prenoms': 'Paul',
            'date_naissance': '2005-02-02', 'sexe': 'M',
        }]),
    )
    input_filepath = write_export(tmp_path, [export_row(), orphelin])
    output_filepath = tmp_path / 'FC_2026.csv'

    stats = pipeline.clean(input_filepath, output_filepath)

    assert stats['sans_situation'] == 1
    assert stats['lignes_ecartees'] == 1
    assert stats['beneficiaires'] == 1


def test_clean_ecrit_les_champs_cnaf_a_part_du_schema_psp(tmp_path):
    input_filepath = write_export(tmp_path, [export_row()])
    output_filepath = tmp_path / 'FC_2026.csv'
    cnaf_extra_filepath = tmp_path / 'fc_2026_cnaf_extra_field.csv'

    pipeline.clean(input_filepath, output_filepath, cnaf_extra_filepath=cnaf_extra_filepath)

    extra = pd.read_csv(cnaf_extra_filepath, sep=';', dtype=str, keep_default_na=False)
    assert list(extra.columns) == \
        ['eligibility_result_id'] + pipeline.fc.CNAF_EXTRA_FIELD_COLUMNS
    assert extra.loc[0, 'eligibility_result_id'] == '11111111-1111-1111-1111-111111111111'
    assert extra.loc[0, 'cnaf_allocataire_nom_naissance'] == 'MARTIN'
    assert extra.loc[0, 'cnaf_allocataire_date_naissance'] == '1985-03-02'
    assert extra.loc[0, 'cnaf_allocataire_genre'] == 'female'
    # The cleaned CSV is what production eventually receives: it keeps exactly the PSP schema.
    assert set(read_psp(output_filepath).columns) == COLONNES_PSP


# --- Étape 4a : split_writeback ---------------------------------------------------

def write_with_codes(tmp_path, rows: int = 2) -> str:
    """Le fichier daté tel que l'étape 3 le laisse : le CSV nettoyé plus ses colonnes."""
    filepath = tmp_path / '2026-08-12-fc-with-codes.csv'
    pd.DataFrame({
        'eligibility_result_id': [f"1111111{i}-1111-1111-1111-111111111111" for i in range(rows)],
        'nom': ['MARTIN'] * rows,
        'prenom': ['LEA'] * rows,
        'genre': ['F'] * rows,
        'organisme': ['CAF'] * rows,
        'situation': ['jeune'] * rows,
        'exercice_id': [5] * rows,
        'id_psp': [f"26-AAAA-AAA{i}" for i in range(rows)],
    }).to_csv(filepath, sep=';', index=False, encoding='utf-8')
    return str(filepath)


def test_split_writeback(tmp_path):
    with_codes = write_with_codes(tmp_path, rows=3)
    writeback_filepath = tmp_path / 'fc_2026_writeback.csv'
    prod_filepath = tmp_path / '2026-08-12-fc-prod.csv'

    stats = pipeline.split_writeback(with_codes, writeback_filepath, prod_filepath)

    # le couple attendu par writeback_verdict.sql : deux colonnes, séparateur ';'
    df_writeback = pd.read_csv(writeback_filepath, sep=';', dtype=str)
    assert list(df_writeback.columns) == ['eligibility_result_id', 'id_psp']
    assert len(df_writeback) == 3

    # le CSV de prod, sans la colonne technique qui n'a rien à faire en base
    df_prod = read_psp(prod_filepath)
    assert 'eligibility_result_id' not in df_prod.columns
    assert df_prod['id_psp'].is_unique
    assert stats['beneficiaires'] == 3


def test_split_writeback_refuse_un_fichier_sans_code(tmp_path):
    """Un id_psp vide écrirait un code vide en base."""
    filepath = tmp_path / '2026-08-12-fc-with-codes.csv'
    pd.DataFrame({
        'eligibility_result_id': ['11111111-1111-1111-1111-111111111111'],
        'id_psp': [''],
    }).to_csv(filepath, sep=';', index=False, encoding='utf-8')

    with pytest.raises(AssertionError):
        pipeline.split_writeback(filepath, tmp_path / 'w.csv', tmp_path / 'p.csv')


def test_split_writeback_refuse_un_fichier_sans_cle(tmp_path):
    """Sans eligibility_result_id, le CSV ne vient pas de cette source."""
    filepath = tmp_path / '2026-08-12-fc-with-codes.csv'
    pd.DataFrame({'nom': ['MARTIN'], 'id_psp': ['26-AAAA-AAAA']}).to_csv(
        filepath, sep=';', index=False, encoding='utf-8')

    with pytest.raises(AssertionError):
        pipeline.split_writeback(filepath, tmp_path / 'w.csv', tmp_path / 'p.csv')


def write_cnaf_extra(tmp_path, rows: int = 2) -> str:
    """The side file clean writes: one beneficiaire_cnaf_extra_field row per result id."""
    filepath = tmp_path / 'fc_2026_cnaf_extra_field.csv'
    pd.DataFrame({
        'eligibility_result_id': [f"1111111{i}-1111-1111-1111-111111111111" for i in range(rows)],
        'cnaf_allocataire_nom_naissance': ['BOLIMEK'] * rows,
        'cnaf_allocataire_date_naissance': ['1985-03-02'] * rows,
        'cnaf_allocataire_genre': ['female'] * rows,
    }).to_csv(filepath, sep=';', index=False, encoding='utf-8')
    return str(filepath)


def test_split_writeback_ecrit_le_csv_lamp01(tmp_path):
    # One side row more than coded rows: the beneficiary matched at step 3 got no code.
    with_codes = write_with_codes(tmp_path, rows=3)
    prod_filepath = tmp_path / '2026-08-12-fc-prod.csv'
    lamp_filepath = tmp_path / 'fc-lamp01.csv'

    stats = pipeline.split_writeback(
        with_codes, tmp_path / 'fc_2026_writeback.csv', prod_filepath,
        write_cnaf_extra(tmp_path, rows=4), lamp_filepath)

    df_prod = read_psp(prod_filepath)
    df_lamp = read_psp(lamp_filepath)
    # The production drop injector refuses any column beneficiaires lacks.
    assert not [colonne for colonne in df_prod.columns if colonne.startswith('cnaf_')]
    assert list(df_lamp.columns) == \
        list(df_prod.columns) + pipeline.fc.CNAF_EXTRA_FIELD_COLUMNS
    assert list(df_lamp['id_psp']) == list(df_prod['id_psp'])
    assert (df_lamp['cnaf_allocataire_nom_naissance'] == 'BOLIMEK').all()
    assert stats['lamp01'] == str(lamp_filepath)
    assert stats['champs_cnaf_remplis'] == 3


def test_split_writeback_refuse_un_code_sans_ligne_de_champs_cnaf(tmp_path):
    """Injected without its side row, a CAF code could never be matched again."""
    with pytest.raises(AssertionError):
        pipeline.split_writeback(
            write_with_codes(tmp_path, rows=3), tmp_path / 'w.csv', tmp_path / 'p.csv',
            write_cnaf_extra(tmp_path, rows=2), tmp_path / 'l.csv')

    assert not (tmp_path / 'p.csv').exists()


def test_split_writeback_refuse_le_csv_lamp01_sans_fichier_de_champs_cnaf(tmp_path):
    with pytest.raises(AssertionError):
        pipeline.split_writeback(
            write_with_codes(tmp_path), tmp_path / 'w.csv', tmp_path / 'p.csv',
            lamp_filepath=tmp_path / 'l.csv')


def test_prod_filepath_for():
    assert pipeline.prod_filepath_for('/tmp/2026-08-12-fc-with-codes.csv') == \
        '/tmp/2026-08-12-fc-prod.csv'


# --- Bout en bout : les 3 étapes Python enchaînées --------------------------------

def test_les_trois_etapes_enchainees(tmp_path):
    """Ce que run_fc_pipeline.sh exécute entre les deux passages psql."""
    input_filepath = write_export(tmp_path, [export_row()])
    cleaned_filepath = tmp_path / 'FC_2026.csv'
    cnaf_extra_filepath = tmp_path / 'fc_2026_cnaf_extra_field.csv'
    with_codes_filepath = tmp_path / '2026-08-12-fc-with-codes.csv'
    prod_filepath = tmp_path / '2026-08-12-fc-prod.csv'
    lamp_filepath = tmp_path / 'fc-lamp01.csv'

    pipeline.clean(input_filepath, cleaned_filepath, cnaf_extra_filepath=cnaf_extra_filepath)
    pipeline.codes.generate_codes_for_file(
        cleaned_filepath, with_codes_filepath, tmp_path / 'codes.csv')
    pipeline.split_writeback(
        with_codes_filepath, tmp_path / 'fc_2026_writeback.csv', prod_filepath,
        cnaf_extra_filepath, lamp_filepath)

    # lamp01 receives the same code, with the side row its CAF strategies read
    df_lamp = read_psp(lamp_filepath)
    assert list(df_lamp['id_psp']) == list(read_psp(prod_filepath)['id_psp'])
    assert df_lamp.loc[0, 'cnaf_allocataire_nom_naissance'] == 'MARTIN'

    df_prod = read_psp(prod_filepath)
    df_writeback = pd.read_csv(tmp_path / 'fc_2026_writeback.csv', sep=';', dtype=str)

    # le fichier déposé pour la production porte allocataire, bénéficiaire et code
    assert {'allocataire', 'nom', 'prenom', 'id_psp'} <= set(df_prod.columns)
    assert 'eligibility_result_id' not in df_prod.columns
    assert df_prod.loc[0, 'id_psp'].startswith('26-')
    # et le code parti en production est bien celui que le SQL va écrire en base
    assert df_writeback.loc[0, 'id_psp'] == df_prod.loc[0, 'id_psp']
    assert df_writeback.loc[0, 'eligibility_result_id'] == \
        '11111111-1111-1111-1111-111111111111'


def test_l_adresse_qf_part_en_production_et_dans_lamp01(tmp_path):
    input_filepath = write_export(tmp_path, [export_row(qf_adresse=ADRESSE_QF)])
    cleaned_filepath = tmp_path / 'FC_2026.csv'
    cnaf_extra_filepath = tmp_path / 'fc_2026_cnaf_extra_field.csv'
    with_codes_filepath = tmp_path / 'fc-with-codes.csv'
    prod_filepath = tmp_path / 'fc-prod.csv'
    lamp_filepath = tmp_path / 'fc-lamp01.csv'

    pipeline.clean(input_filepath, cleaned_filepath, cnaf_extra_filepath=cnaf_extra_filepath)
    pipeline.codes.generate_codes_for_file(
        cleaned_filepath, with_codes_filepath, tmp_path / 'codes.csv')
    pipeline.split_writeback(with_codes_filepath, tmp_path / 'fc_2026_writeback.csv',
                             prod_filepath, cnaf_extra_filepath, lamp_filepath)

    for filepath in (prod_filepath, lamp_filepath):
        assert json.loads(read_psp(filepath).loc[0, 'adresse_allocataire']) == ADRESSE_QF_PSP


def write_cnaf_candidats(tmp_path, **overrides) -> str:
    """export_cnaf_candidats.sql's output: the CNAF row of export_row()'s household."""
    filepath = tmp_path / 'fc_2026_cnaf_candidats.csv'
    row = {
        'fichier': '1', 'origine_selection': 'ARS', 'allocataire_matricule': '9990007',
        'allocataire_code_organisme': '143', 'allocataire_qualite': 'Mme',
        'allocataire_nom': 'MARTIN', 'allocataire_nom_naissance': 'MARTIN',
        'allocataire_prenom': 'CLAIRE', 'allocataire_date_naissance': '1985-03-02',
        'allocataire_courriel': '', 'nom': 'MARTIN', 'prenom': 'LEA', 'date_naissance': '2015-06-01', 'genre': 'F',
        'adresse_voie': '3 ALLEE DES TRUVELINES', 'adresse_cplt_adresse': '',
        'adresse_code_postal': '14400', 'adresse_commune': 'PLOVENTIN',
        'adresse_code_insee': '14047', 'deja_en_base': 'f', 'id_psp_en_base': '',
    } | overrides
    pd.DataFrame([row]).to_csv(filepath, sep=';', index=False, encoding='utf-8')
    return str(filepath)


def test_enrich_cnaf_puis_codes_part_en_production_et_dans_lamp01(tmp_path):
    """The run with the CNAF completion: clean, enrich-cnaf, codes, writeback. The CNAF
    address replaces the QF one."""
    input_filepath = write_export(tmp_path, [export_row(qf_adresse=ADRESSE_QF)])
    cleaned_filepath = tmp_path / 'fc_2026_non_apparies.csv'
    match_filepath = tmp_path / 'fc_2026_match_candidates.csv'
    cnaf_extra_filepath = tmp_path / 'fc_2026_cnaf_extra_field.csv'
    enriched_filepath = tmp_path / 'fc_2026_non_apparies_cnaf.csv'
    report_filepath = tmp_path / 'fc_2026_cnaf_enrichissement.csv'
    with_codes_filepath = tmp_path / 'fc-with-codes.csv'
    prod_filepath = tmp_path / 'fc-prod.csv'
    lamp_filepath = tmp_path / 'fc-lamp01.csv'

    pipeline.clean(input_filepath, cleaned_filepath, match_filepath, cnaf_extra_filepath)
    stats = pipeline.enrich_cnaf(cleaned_filepath, match_filepath, write_cnaf_candidats(tmp_path),
                                 enriched_filepath, report_filepath, tmp_path / 'confirmed.csv')
    pipeline.codes.generate_codes_for_file(
        enriched_filepath, with_codes_filepath, tmp_path / 'codes.csv')
    pipeline.split_writeback(with_codes_filepath, tmp_path / 'fc_2026_writeback.csv',
                             prod_filepath, cnaf_extra_filepath, lamp_filepath)

    assert stats['candidats_caf'] == 1
    assert stats['completes'] == 1
    assert set(read_psp(enriched_filepath).columns) == COLONNES_PSP
    for filepath in (prod_filepath, lamp_filepath):
        df = read_psp(filepath)
        allocataire = json.loads(df.loc[0, 'allocataire'])
        assert allocataire['matricule'] == '9990007'
        assert allocataire['code_organisme'] == '143'
        assert json.loads(df.loc[0, 'adresse_allocataire']) == {
            'voie': '3 ALLEE DES TRUVELINES', 'code_postal': '14400', 'commune': 'PLOVENTIN',
            'code_insee': '14047'}
    rapport = pd.read_csv(report_filepath, sep=';', dtype=str, keep_default_na=False)
    assert list(rapport.columns) == pipeline.enrichment.REPORT_COLUMNS
    assert rapport.loc[0, 'verdict'] == 'unique'


def test_enrich_cnaf_laisse_intacte_une_ligne_sans_ligne_cnaf(tmp_path):
    input_filepath = write_export(tmp_path, [export_row(qf_adresse=ADRESSE_QF)])
    cleaned_filepath = tmp_path / 'fc_2026_non_apparies.csv'
    match_filepath = tmp_path / 'fc_2026_match_candidates.csv'
    enriched_filepath = tmp_path / 'fc_2026_non_apparies_cnaf.csv'

    pipeline.clean(input_filepath, cleaned_filepath, match_filepath)
    stats = pipeline.enrich_cnaf(
        cleaned_filepath, match_filepath, write_cnaf_candidats(tmp_path, prenom='OSKANE'),
        enriched_filepath, tmp_path / 'rapport.csv', tmp_path / 'confirmed.csv')

    assert stats['aucun'] == 1
    pd.testing.assert_frame_equal(read_psp(enriched_filepath), read_psp(cleaned_filepath))
    assert json.loads(read_psp(enriched_filepath).loc[0, 'adresse_allocataire']) == ADRESSE_QF_PSP


def test_enrich_cnaf_redonne_le_code_existant_au_lieu_d_en_fabriquer_un(tmp_path):
    input_filepath = write_export(tmp_path, [export_row()])
    cleaned_filepath = tmp_path / 'fc_2026_non_apparies.csv'
    match_filepath = tmp_path / 'fc_2026_match_candidates.csv'
    enriched_filepath = tmp_path / 'fc_2026_non_apparies_cnaf.csv'
    confirmed_filepath = tmp_path / 'cnaf' / 'fc_2026_confirmed.csv'
    confirmed_filepath.parent.mkdir()

    pipeline.clean(input_filepath, cleaned_filepath, match_filepath)
    stats = pipeline.enrich_cnaf(
        cleaned_filepath, match_filepath,
        write_cnaf_candidats(tmp_path, deja_en_base='t', id_psp_en_base='26-AAAA|26-BBBB'),
        enriched_filepath, tmp_path / 'rapport.csv', confirmed_filepath)

    assert stats['codes_redonnes'] == 1
    assert stats['a_coder'] == 0
    assert read_psp(enriched_filepath).empty
    # writeback_confirmed.sql's input: the same format as match_beneficiaires.sql's
    assert confirmed_filepath.read_text(encoding='utf-8').splitlines() == [
        'eligibility_result_id;id_psp', '11111111-1111-1111-1111-111111111111;26-AAAA']


def test_clean_ecrit_les_noms_d_usage_dans_les_candidats_au_rapprochement(tmp_path):
    input_filepath = write_export(tmp_path, [export_row(
        enfant_nom_usage='Bravenne', **{'allocataire-nom_usage': 'Vorsalde'})])
    output_filepath = tmp_path / 'FC_2026.csv'
    match_filepath = tmp_path / 'candidats.csv'

    stats = pipeline.clean(input_filepath, output_filepath, match_filepath)

    candidats = pd.read_csv(match_filepath, sep=';', dtype=str, keep_default_na=False)
    # L'en-tête exact que le `header match` de match_beneficiaires.sql exige.
    assert list(candidats.columns) == pipeline.fc.MATCH_COLUMNS
    # Le couple qui choisit la stratégie de rapprochement.
    assert candidats.loc[0, 'situation'] == 'jeune'
    assert candidats.loc[0, 'organisme'] == 'CAF'
    assert candidats.loc[0, 'allocataire_genre'] == 'female'
    assert candidats.loc[0, 'allocataire_nom_usage'] == 'Vorsalde'
    assert candidats.loc[0, 'beneficiaire_nom_usage'] == 'Bravenne'
    assert stats['allocataires_avec_nom_usage'] == 1
    assert stats['beneficiaires_avec_nom_usage'] == 1
    # Les noms d'usage vivent dans le fichier de rapprochement, jamais dans le CSV de
    # production, qui garde exactement le schéma PSP.
    assert set(read_psp(output_filepath).columns) == COLONNES_PSP


def test_clean_ecrit_le_conjoint_dans_les_candidats_au_rapprochement(tmp_path):
    couple = json.dumps([
        {'nom_naissance': 'BOLIMEK', 'nom_usage': 'MARTIN', 'prenoms': 'Claire Ysolde',
         'date_naissance': '02/03/1985', 'sexe': 'F'},
        {'nom_naissance': 'VOKTARIMENDO', 'prenoms': 'Tarnu',
         'date_naissance': '17/11/1982', 'sexe': 'M'},
    ])
    input_filepath = write_export(tmp_path, [export_row(qf_allocataires=couple)])
    output_filepath = tmp_path / 'FC_2026.csv'
    match_filepath = tmp_path / 'candidats.csv'

    stats = pipeline.clean(input_filepath, output_filepath, match_filepath)

    candidats = pd.read_csv(match_filepath, sep=';', dtype=str, keep_default_na=False)
    assert list(candidats.columns) == pipeline.fc.MATCH_COLUMNS
    assert candidats.loc[0, 'conjoint_nom'] == 'VOKTARIMENDO'
    assert candidats.loc[0, 'conjoint_date_naissance'] == '1982-11-17'
    assert candidats.loc[0, 'conjoint_qualite'] == 'M'
    assert candidats.loc[0, 'conjoint_genre'] == 'male'
    assert stats['conjoints_identifies'] == 1
    assert stats['candidats_avec_conjoint'] == 1
    # Le conjoint vit dans le fichier de rapprochement, jamais dans le CSV de production.
    assert set(read_psp(output_filepath).columns) == COLONNES_PSP


def test_split_matched_ne_garde_que_les_non_apparies(tmp_path):
    cleaned = tmp_path / 'cleaned.csv'
    pd.DataFrame([
        {'eligibility_result_id': 'c1', 'nom': 'VOKTARIMENDO', 'prenom': 'ZUPRALIN'},
        {'eligibility_result_id': 'c2', 'nom': 'KEDOSAVERIL', 'prenom': 'TARNU'},
        {'eligibility_result_id': 'c3', 'nom': 'PLUNDARIS', 'prenom': 'OSVAREK'},
    ]).to_csv(cleaned, sep=';', index=False, quoting=csv.QUOTE_ALL)

    ids = tmp_path / 'non_apparies.csv'
    pd.DataFrame([{'eligibility_result_id': 'c2'}]).to_csv(ids, sep=';', index=False)

    sortie = tmp_path / 'restants.csv'
    stats = pipeline.split_matched(cleaned, ids, sortie)

    assert stats == {'lus': 3, 'apparies_ecartes': 2, 'restants': 1, 'sortie': str(sortie)}

    restant = pd.read_csv(sortie, sep=';', dtype=str, keep_default_na=False)
    assert list(restant['eligibility_result_id']) == ['c2']


def test_split_matched_refuse_un_fichier_qui_ne_vient_pas_du_rapprochement(tmp_path):
    cleaned = tmp_path / 'cleaned.csv'
    pd.DataFrame([{'eligibility_result_id': 'c1'}]).to_csv(
        cleaned, sep=';', index=False, quoting=csv.QUOTE_ALL)

    ids = tmp_path / 'autre.csv'
    pd.DataFrame([{'autre_colonne': 'c1'}]).to_csv(ids, sep=';', index=False)

    with pytest.raises(AssertionError):
        pipeline.split_matched(cleaned, ids, tmp_path / 'out.csv')


# --- Réparation : adresses-qf ---------------------------------------------------------

def test_adresses_qf_ecrit_l_adresse_de_chaque_code_comme_clean(tmp_path):
    worker_filepath = tmp_path / 'adresses_qf_worker.csv'
    pd.DataFrame([
        {'id_psp': '26-QVRT-ZMLK', 'qf_adresse': ADRESSE_QF},
        {'id_psp': '26-BRNX-TPLW', 'qf_adresse': json.dumps({'pays': 'FRANCE'})},
    ]).to_csv(worker_filepath, sep=',', index=False, encoding='utf-8', quoting=csv.QUOTE_ALL)
    output_filepath = tmp_path / pipeline.ADRESSES_QF_FILENAME

    stats = pipeline.adresses_qf(worker_filepath, output_filepath)

    df = read_psp(output_filepath)
    assert list(df.columns) == ['id_psp', 'adresse_allocataire']
    assert list(df['id_psp']) == ['26-QVRT-ZMLK']
    assert json.loads(df.loc[0, 'adresse_allocataire']) == ADRESSE_QF_PSP
    assert stats['codes_lus'] == 2
    assert stats['adresses_vides'] == 1
    assert stats['adresses'] == 1


def test_adresses_qf_sur_un_export_vide(tmp_path):
    worker_filepath = tmp_path / 'adresses_qf_worker.csv'
    worker_filepath.write_text('id_psp,qf_adresse\n', encoding='utf-8')
    output_filepath = tmp_path / pipeline.ADRESSES_QF_FILENAME

    stats = pipeline.adresses_qf(worker_filepath, output_filepath)

    assert stats['adresses'] == 0
    assert output_filepath.read_text(encoding='utf-8').strip() == '"id_psp";"adresse_allocataire"'


# --- Réparation : origine et matricule CNAF des codes déjà fabriqués ---------------

def _code_fabrique(eligibility_result_id, code, prenom, date_naissance, **overrides) -> dict:
    """A row of export_codes_fabriques.sql: export_eligible_pending.sql's, plus its code."""
    return export_row(
        eligibility_result_id=eligibility_result_id, enfant_nom='TASMIRAK', enfant_prenom=prenom,
        enfant_date_naissance=date_naissance, **{
            'allocataire-nom_naissance': 'TASMIRAK', 'allocataire-prenom': 'Vorline',
            'allocataire-courriel': 'vorline@exemple.test'},
        qf_enfants=json.dumps([{'nom_naissance': 'TASMIRAK', 'prenoms': prenom,
                                'date_naissance': date_naissance, 'sexe': 'F'}]),
        **overrides) | {'pass_sport_code': code}


def test_reparation_complete_le_code_unique_et_garde_une_ligne_par_code(tmp_path, capsys):
    lignes = [
        _code_fabrique('r-unique', '26-UNIQ-UEAA', 'Quessa', '2015-06-01'),
        _code_fabrique('r-aucun', '26-AUCU-NBBB', 'Ilvane', '2016-07-02'),
        _code_fabrique('r-msa', '26-MSAM-SACC', 'Orlimbe', '2014-08-03', qf_fournisseur='MSA'),
        # 21 at the end of 2026: no situation, left out by clean
        _code_fabrique('r-ecarte', '26-ECAR-TEDD', 'Tharvel', '2005-02-02', qf_valeur='1200'),
    ]
    worker_filepath = tmp_path / 'codes_fabriques_worker.csv'
    pd.DataFrame(lignes).to_csv(worker_filepath, sep=',', index=False, encoding='utf-8',
                                quoting=csv.QUOTE_ALL)
    dossier = tmp_path

    assert pipeline.main(['matricules-cnaf-prepare', '--input', str(worker_filepath),
                          '--dir', str(dossier)]) == 0
    non_apparies = read_psp(dossier / pipeline.NON_APPARIES_FILENAME)
    # what export_cnaf_candidats.sql reads: the CAF rows only, in its header order
    assert list(non_apparies.columns) == pipeline.enrichment.CNAF_EXPORT_INPUT_COLUMNS
    assert set(non_apparies['eligibility_result_id']) == {'r-unique', 'r-aucun'}

    cnaf_candidats = write_cnaf_candidats(
        tmp_path, allocataire_nom='TASMIRAK', allocataire_nom_naissance='TASMIRAK',
        allocataire_prenom='VORLINE', nom='TASMIRAK', prenom='QUESSA',
        deja_en_base='t', id_psp_en_base='26-ANCI-ENEE|26-UNIQ-UEAA')
    pipeline.main(['matricules-cnaf-build', '--dir', str(dossier), '--cnaf-candidats', cnaf_candidats])

    codes_fc = pd.read_csv(dossier / pipeline.CODES_FC_FILENAME, sep=';', dtype=str,
                           keep_default_na=False).set_index('id_psp')
    assert list(codes_fc.reset_index().columns) == pipeline.enrichment.REPAIR_COLUMNS
    assert set(codes_fc.index) == {'26-UNIQ-UEAA', '26-AUCU-NBBB', '26-MSAM-SACC', '26-ECAR-TEDD'}
    assert codes_fc.loc['26-UNIQ-UEAA', ['matricule', 'code_organisme']].tolist() == ['9990007', '143']
    assert json.loads(codes_fc.loc['26-UNIQ-UEAA', 'adresse_allocataire'])['code_insee'] == '14047'
    for code in ('26-AUCU-NBBB', '26-MSAM-SACC', '26-ECAR-TEDD'):
        assert codes_fc.loc[code].tolist() == ['', '', '']

    doublons = pd.read_csv(dossier / 'doublons_cnaf.csv', sep=';', dtype=str, keep_default_na=False)
    assert doublons[['id_psp', 'id_psp_en_base', 'complete']].to_dict('records') == [
        {'id_psp': '26-UNIQ-UEAA', 'id_psp_en_base': '26-ANCI-ENEE', 'complete': 'True'}]
    assert 'doublons_completes : 1' in capsys.readouterr().out
