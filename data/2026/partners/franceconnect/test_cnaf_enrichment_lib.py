"""Unit tests for cnaf_enrichment_lib, the CNAF completion of the FranceConnect codes.

Run from data/: source .venv/bin/activate && pytest 2026/partners/franceconnect/test_cnaf_enrichment_lib.py
"""

import json

import pandas as pd
import pytest

import clean_fc_lib
import cnaf_enrichment_lib as lib
import cnaf_inscrits_lib as inscrits

ALLOCATAIRE_FC = json.dumps({'qualite': 'Mme', 'nom': 'KLUMEDOR', 'prenom': 'TRASPELINE ODA',
                             'courriel': 'traspeline@exemple.test',
                             'date_naissance': '1984-07-14'})


def _psp(eligibility_result_id='r1', organisme='CAF', situation='jeune', **overrides):
    """A row of the cleaned FranceConnect CSV, as split-matched writes it."""
    return {
        'eligibility_result_id': eligibility_result_id, 'nom': 'VORTAPIX', 'prenom': 'QUORVANE ELI',
        'date_naissance': '2012-02-03', 'genre': 'M', 'organisme': organisme,
        'situation': situation, 'allocataire': ALLOCATAIRE_FC, 'adresse_allocataire': '{}',
    } | overrides


def _candidate(eligibility_result_id='r1', situation='jeune', **overrides):
    """Its match candidate (clean_fc_lib.MATCH_COLUMNS): the mother connected, birth name KLUMEDOR."""
    row = dict.fromkeys(clean_fc_lib.MATCH_COLUMNS, '') | {
        'eligibility_result_id': eligibility_result_id, 'situation': situation, 'organisme': 'CAF',
        'allocataire_nom': 'KLUMEDOR', 'allocataire_nom_usage': 'VORTAPIX',
        'allocataire_prenom': 'TRASPELINE ODA', 'allocataire_date_naissance': '1984-07-14',
        'allocataire_qualite': 'Mme', 'allocataire_genre': 'female',
        'beneficiaire_nom': 'VORTAPIX', 'beneficiaire_prenom': 'QUORVANE ELI',
        'beneficiaire_date_naissance': '2012-02-03', 'beneficiaire_genre': 'M',
    }
    return row | overrides


def _cnaf(fichier='1', origine='ARS', matricule='9990001', **overrides):
    """A row of export_cnaf_candidats.sql's output, all strings: the same household."""
    return {
        'fichier': fichier, 'origine_selection': origine, 'allocataire_matricule': matricule,
        'allocataire_code_organisme': '143', 'allocataire_qualite': 'Mme',
        'allocataire_nom': 'VORTAPIX', 'allocataire_nom_naissance': 'KLUMEDOR',
        'allocataire_prenom': 'TRASPELINE', 'allocataire_date_naissance': '',
        'allocataire_courriel': 'traspeline@exemple.test', 'nom': 'VORTAPIX', 'prenom': 'QUORVANE', 'date_naissance': '2012-02-03', 'genre': 'M',
        'adresse_voie': '12 RUE DES GLORANTES', 'adresse_cplt_adresse': '',
        'adresse_code_postal': '14400', 'adresse_commune': 'PLOVENTIN', 'adresse_code_insee': '14047',
        'deja_en_base': 'f', 'id_psp_en_base': '',
    } | overrides


def _enrich(psp_rows, candidate_rows, cnaf_rows):
    df_out, report = lib.enrich(pd.DataFrame(psp_rows), pd.DataFrame(candidate_rows),
                                pd.DataFrame(cnaf_rows, columns=list(_cnaf())))
    return df_out.set_index('eligibility_result_id'), report.set_index('eligibility_result_id')


def test_unique_child_gets_matricule_code_organisme_and_address():
    df, report = _enrich([_psp()], [_candidate()], [_cnaf()])

    allocataire = json.loads(df.loc['r1', 'allocataire'])
    assert allocataire == json.loads(ALLOCATAIRE_FC) | {'matricule': '9990001', 'code_organisme': '143'}
    assert json.loads(df.loc['r1', 'adresse_allocataire']) == {
        'voie': '12 RUE DES GLORANTES', 'code_postal': '14400', 'commune': 'PLOVENTIN',
        'code_insee': '14047'}
    assert report.loc['r1', 'verdict'] == 'unique'
    assert not report.loc['r1', 'via_conjoint']
    # FranceConnect's identity is kept: match_beneficiaires.sql finds the code again with it
    assert df.loc['r1', 'nom'] == 'VORTAPIX'
    assert allocataire['nom'] == 'KLUMEDOR'


def test_ambiguous_child_is_left_unchanged():
    df, report = _enrich([_psp()], [_candidate()], [_cnaf(), _cnaf(matricule='9990002')])

    assert report.loc['r1', 'verdict'] == 'ambigu'
    assert df.loc['r1', 'allocataire'] == ALLOCATAIRE_FC
    assert df.loc['r1', 'adresse_allocataire'] == '{}'
    assert pd.isna(report.loc['r1', 'matricule'])


def test_child_absent_from_the_cnaf_files_is_left_unchanged():
    df, report = _enrich([_psp()], [_candidate()], [_cnaf(prenom='BRELINOX')])

    assert report.loc['r1', 'verdict'] == 'aucun'
    assert df.loc['r1', 'allocataire'] == ALLOCATAIRE_FC


def test_no_cnaf_row_at_all_gives_aucun():
    df, report = _enrich([_psp()], [_candidate()], [])

    assert report.loc['r1', 'verdict'] == 'aucun'
    assert df.loc['r1', 'adresse_allocataire'] == '{}'


def test_msa_and_boursier_rows_are_not_tried():
    df, report = _enrich(
        [_psp('r1', organisme='MSA'), _psp('r2', organisme='cnous', situation='boursier')],
        [_candidate('r1'), _candidate('r2', situation='boursier')], [_cnaf()])

    assert report.empty
    assert df['allocataire'].eq(ALLOCATAIRE_FC).all()


def test_child_found_through_its_usage_name():
    _, report = _enrich([_psp(nom='KLUMEDOR VORTAPIX')],
                        [_candidate(beneficiaire_nom='KLUMEDOR VORTAPIX',
                                    beneficiaire_nom_usage='VORTAPIX')], [_cnaf()])

    assert report.loc['r1', 'verdict'] == 'unique'


def test_allocataire_found_through_its_birth_name_only():
    _, report = _enrich([_psp()], [_candidate(allocataire_nom_usage='')],
                        [_cnaf(allocataire_nom='PELUVAN')])

    assert report.loc['r1', 'verdict'] == 'unique'


def _father(eligibility_result_id='r1', **overrides):
    """The father connected: the CNAF's responsable du dossier, the mother, is his conjoint."""
    return _candidate(eligibility_result_id, allocataire_nom='VORTAPIX', allocataire_nom_usage='',
                      allocataire_prenom='ORBELIN', allocataire_date_naissance='1982-01-01',
                      allocataire_qualite='M', conjoint_nom='KLUMEDOR',
                      conjoint_nom_usage='VORTAPIX', conjoint_prenom='TRASPELINE',
                      conjoint_date_naissance='1984-07-14', conjoint_qualite='Mme', **overrides)


def test_child_found_through_the_conjoint_is_not_completed():
    # The matricule is the mother's: the father's nom and prénom, sent to the CAF, would not match it
    df, report = _enrich([_psp()], [_father()], [_cnaf()])

    assert report.loc['r1', 'verdict'] == 'unique'
    assert report.loc['r1', 'via_conjoint']
    assert df.loc['r1', 'allocataire'] == ALLOCATAIRE_FC
    assert df.loc['r1', 'adresse_allocataire'] == '{}'


def test_other_parent_without_conjoint_is_counted_as_child_only():
    father = _candidate(allocataire_nom='VORTAPIX', allocataire_nom_usage='',
                        allocataire_prenom='ORBELIN', allocataire_qualite='M')

    _, report = _enrich([_psp()], [father], [_cnaf()])

    assert report.loc['r1', 'verdict'] == 'aucun'
    assert report.loc['r1', 'enfant_seul_matricules'] == 1


def test_contradicting_allocataire_birthdate_rejects_the_pair():
    _, report = _enrich([_psp()], [_candidate()], [_cnaf(allocataire_date_naissance='1979-11-30')])

    assert report.loc['r1', 'verdict'] == 'aucun'


def test_aah_adult_is_found_on_the_allocataire_columns():
    adult = dict(nom='KLUMEDOR', prenom='TRASPELINE ODA', date_naissance='1984-07-14', genre='F')
    candidate = _candidate(situation='AAH', beneficiaire_nom='KLUMEDOR',
                           beneficiaire_nom_usage='VORTAPIX', beneficiaire_prenom='TRASPELINE ODA',
                           beneficiaire_date_naissance='1984-07-14', beneficiaire_genre='F')
    cnaf_row = _cnaf(origine='AAH', nom='VORTAPIX', prenom='TRASPELINE',
                     date_naissance='1984-07-14', genre='F')

    df, report = _enrich([_psp(situation='AAH', **adult)], [candidate], [cnaf_row])

    assert report.loc['r1', 'verdict'] == 'unique'
    assert json.loads(df.loc['r1', 'allocataire'])['code_organisme'] == '143'


def test_aeeh_child_keeps_the_aeeh_row_and_its_address():
    df, report = _enrich([_psp(situation='AEEH')], [_candidate(situation='AEEH')], [
        _cnaf(fichier='1', origine='ARS', adresse_commune='PLOVENTIN'),
        _cnaf(fichier='2', origine='AEEH', matricule='0099883', allocataire_code_organisme='221',
              adresse_code_postal='61000', adresse_commune='MURSAVIN'),
    ])

    # two matricules, so ambiguous, unless they are one household: same matricule here
    assert report.loc['r1', 'verdict'] == 'ambigu'

    df, report = _enrich([_psp(situation='AEEH')], [_candidate(situation='AEEH')], [
        _cnaf(fichier='1', origine='ARS', adresse_commune='PLOVENTIN'),
        _cnaf(fichier='2', origine='AEEH', allocataire_code_organisme='221',
              adresse_code_postal='61000', adresse_commune='MURSAVIN'),
    ])

    assert report.loc['r1', 'fichier'] == 2
    assert report.loc['r1', 'code_organisme'] == '221'
    assert json.loads(df.loc['r1', 'adresse_allocataire'])['commune'] == 'MURSAVIN'


def test_child_already_coded_under_the_matricule_gets_its_oldest_code_back():
    _, report = _enrich([_psp()], [_candidate()],
                        [_cnaf(deja_en_base='t', id_psp_en_base='PSP-1|PSP-2')])

    assert report.loc['r1', 'deja_en_base']
    assert lib.existing_codes(report.reset_index()).to_dict('records') == [
        {'eligibility_result_id': 'r1', 'id_psp': 'PSP-1'}]
    assert lib.summarize(report.reset_index())['codes_redonnes'] == 1


def test_only_a_unique_child_gets_an_existing_code_back():
    _, report = _enrich(
        [_psp('r1'), _psp('r2', prenom='BRELINOX')],
        [_candidate('r1'), _candidate('r2', beneficiaire_prenom='BRELINOX')],
        [_cnaf(deja_en_base='t', id_psp_en_base='PSP-1'),
         _cnaf(matricule='9990002', deja_en_base='t', id_psp_en_base='PSP-2'),
         _cnaf(prenom='BRELINOX', deja_en_base='f')])

    assert report.loc['r1', 'verdict'] == 'ambigu'
    assert report.loc['r2', 'verdict'] == 'unique'
    assert lib.existing_codes(report.reset_index()).empty


@pytest.mark.parametrize('psp, cnaf_rows', [
    (_psp(), [_cnaf(nom='BRELINOX', prenom='ORBELIN', date_naissance='2010-09-09')]),
    (_psp(), []),
    (_psp(organisme='MSA'), [_cnaf()]),
], ids=['no pair', 'no cnaf row', 'no caf row'])
def test_no_cnaf_pair_gives_no_existing_code(psp, cnaf_rows):
    _, report = _enrich([psp], [_candidate()], cnaf_rows)
    report = report.reset_index()

    codes = lib.existing_codes(report)
    assert codes.empty
    assert list(codes.columns) == lib.CONFIRMED_COLUMNS
    assert lib.summarize(report)['codes_redonnes'] == 0


def test_summarize_counts_each_verdict():
    _, report = _enrich(
        [_psp('r1'), _psp('r2', prenom='BRELINOX'), _psp('r3', organisme='MSA')],
        [_candidate('r1'), _candidate('r2', beneficiaire_prenom='BRELINOX'), _candidate('r3')],
        [_cnaf()])

    assert lib.summarize(report.reset_index()) == {
        'candidats_caf': 2, 'completes': 1, 'ambigus': 0, 'aucun': 1,
        'enfant_seul_allocataire_different': 0, 'non_completes_via_conjoint': 0,
        'codes_redonnes': 0,
    }


def test_summarize_does_not_count_a_conjoint_match_as_completed():
    _, report = _enrich([_psp('r1'), _psp('r2')], [_candidate('r1'), _father('r2')], [_cnaf()])

    stats = lib.summarize(report.reset_index())
    assert stats['completes'] == 1
    assert stats['non_completes_via_conjoint'] == 1


def test_enrich_does_not_mutate_its_input():
    df_psp = pd.DataFrame([_psp()])
    before = df_psp.copy()

    lib.enrich(df_psp, pd.DataFrame([_candidate()]), pd.DataFrame([_cnaf()]))

    pd.testing.assert_frame_equal(df_psp, before)


def test_cnaf_table_round_trip_keeps_what_the_matching_reads():
    df_first = pd.DataFrame([{c: '' for c in inscrits.cnaf.CNAF_RAW_COLUMNS} | {
        'CODORG': '143', 'MATRICULE': '9990001', 'RESPDOS': 'VORTAPIX', 'NOMNAIDOS': 'KLUMEDOR',
        'PRENOMDOS': 'TRASPELINE', 'NOMENF': 'VORTAPIX', 'PRENOMENF': 'QUORVANE',
        'DTNAIENF': '03/02/2012', 'SEXENF': 'M', 'ORIGINESELECTION': 'ARS',
        'ADRLIG5DESTDOS': '14400 PLOVENTIN'}])
    df_aeeh = pd.DataFrame(columns=inscrits.cnaf.CNAF_RAW_COLUMNS_10_06_2026)

    table, _ = inscrits.to_cnaf_table(inscrits.build_fc_candidates(df_first, df_aeeh))
    as_read = table.astype(str).assign(deja_en_base='f', id_psp_en_base='')

    _, report = _enrich([_psp()], [_candidate()], as_read.to_dict('records'))
    assert report.loc['r1', 'verdict'] == 'unique'
    assert report.loc['r1', 'matricule'] == '9990001'


def test_match_cnaf_shows_both_identities_of_the_pair_kept():
    report = lib.match_cnaf(pd.DataFrame([_candidate()]),
                            pd.DataFrame([_cnaf()])).set_index('eligibility_result_id')

    assert report.loc['r1', ['fc_prenom', 'cnaf_prenom']].tolist() == ['QUORVANE ELI', 'QUORVANE']
    assert report.loc['r1', ['fc_allocataire_nom', 'cnaf_allocataire_nom_naissance']].tolist() == [
        'KLUMEDOR', 'KLUMEDOR']


# --- Repair of the codes already minted -------------------------------------------

CODES = pd.DataFrame({'eligibility_result_id': ['r1', 'r2', 'r3', 'r4'],
                      'id_psp': ['PSP-R1', 'PSP-R2', 'PSP-R3', 'PSP-R4']})


def _repair(psp_rows, candidate_rows, cnaf_rows, codes=CODES):
    df_out, report = lib.enrich(pd.DataFrame(psp_rows), pd.DataFrame(candidate_rows),
                                pd.DataFrame(cnaf_rows, columns=list(_cnaf())))
    report = lib.without_own_code(report, codes)
    rows, duplicates = lib.repair_rows(codes, df_out, report)
    return rows.set_index('id_psp'), duplicates, report


def test_repair_completes_a_unique_code_and_leaves_the_others_empty():
    # r1 unique, r2 absent from the CNAF files, r3 MSA, r4 left out by clean
    rows, duplicates, _ = _repair(
        [_psp('r1'), _psp('r2', prenom='BRELINOX'), _psp('r3', organisme='MSA')],
        [_candidate('r1'), _candidate('r2', beneficiaire_prenom='BRELINOX'), _candidate('r3')],
        [_cnaf()])

    assert list(rows.reset_index().columns) == lib.REPAIR_COLUMNS
    assert rows.loc['PSP-R1', 'matricule'] == '9990001'
    assert rows.loc['PSP-R1', 'code_organisme'] == '143'
    assert json.loads(rows.loc['PSP-R1', 'adresse_allocataire']) == {
        'voie': '12 RUE DES GLORANTES', 'code_postal': '14400', 'commune': 'PLOVENTIN',
        'code_insee': '14047'}
    for id_psp in ('PSP-R2', 'PSP-R3', 'PSP-R4'):
        assert rows.loc[id_psp].tolist() == ['', '', '']
    assert duplicates.empty


def test_repair_does_not_take_a_code_for_its_own_duplicate():
    rows, duplicates, report = _repair(
        [_psp()], [_candidate()], [_cnaf(deja_en_base='t', id_psp_en_base='PSP-R1')])

    assert rows.loc['PSP-R1', 'matricule'] == '9990001'
    assert duplicates.empty
    assert not report.set_index('eligibility_result_id').loc['r1', 'deja_en_base']


def test_repair_completes_and_lists_a_child_holding_another_code():
    rows, duplicates, _ = _repair(
        [_psp()], [_candidate()],
        [_cnaf(deja_en_base='t', id_psp_en_base='PSP-ANCIEN|PSP-R1')])

    assert rows.loc['PSP-R1', 'matricule'] == '9990001'
    assert list(duplicates.columns) == lib.DUPLICATE_COLUMNS
    assert duplicates[['id_psp', 'id_psp_en_base', 'matricule', 'complete']].to_dict('records') == [
        {'id_psp': 'PSP-R1', 'id_psp_en_base': 'PSP-ANCIEN', 'matricule': '9990001',
         'complete': True}]


def test_repair_leaves_a_conjoint_match_empty_and_lists_its_duplicate():
    # r1 reached through the conjoint and already holding a code, r2 through the connected mother
    rows, duplicates, _ = _repair(
        [_psp('r1'), _psp('r2')], [_father('r1'), _candidate('r2')],
        [_cnaf(deja_en_base='t', id_psp_en_base='PSP-ANCIEN')])

    assert rows.loc['PSP-R1'].tolist() == ['', '', '']
    assert rows.loc['PSP-R2', 'matricule'] == '9990001'
    assert duplicates.set_index('id_psp')['complete'].to_dict() == {
        'PSP-R1': False, 'PSP-R2': True}


def test_repair_leaves_an_ambiguous_code_empty():
    rows, _, _ = _repair([_psp()], [_candidate()], [_cnaf(), _cnaf(matricule='9990002')])

    assert rows.loc['PSP-R1'].tolist() == ['', '', '']
