"""Unit tests for cnaf_inscrits_lib, the matching behind 25_11_2026_export_cnaf_inscrits.py.

Run from data/: source .venv/bin/activate && pytest 2026/partners/cnaf/test_cnaf_inscrits_lib.py
"""

from datetime import datetime

import pandas as pd
import pytest

import clean_cnaf_lib as cnaf
import cnaf_inscrits_lib as lib
import cnaf_matricule_fc_lca_matching as fc


def _first_file(*rows):
    """Raw rows of the first CNAF file, every column blank unless given."""
    return pd.DataFrame([{column: '' for column in cnaf.CNAF_RAW_COLUMNS} | row for row in rows],
                        columns=cnaf.CNAF_RAW_COLUMNS)


def _aeeh_file(*rows):
    """Raw rows of the 2026-10-06 AEEH file, every column blank unless given."""
    return pd.DataFrame(
        [{column: '' for column in cnaf.CNAF_RAW_COLUMNS_10_06_2026} | row for row in rows],
        columns=cnaf.CNAF_RAW_COLUMNS_10_06_2026)


def _child(codorg='143', matricule='9990001', nom='VORTAPIX', prenom='QUORVANE',
           dtnaienf='03/02/2012', origine='ARS', **overrides):
    return {
        'CODORG': codorg, 'MATRICULE': matricule, 'RESPDOS': 'VORTAPIX',
        'NOMNAIDOS': 'KLUMEDOR', 'PRENOMDOS': 'TRASPELINE', 'DTNAIDOS': '14/07/1984',
        'SEXDOS': 'F', 'NOMENF': nom, 'PRENOMENF': prenom, 'DTNAIENF': dtnaienf,
        'SEXENF': 'M', 'ORIGINESELECTION': origine,
    } | overrides


def _aeeh_child(numorg='143', matricul='9990001', nomenf='VORTAPIX', prenomen='QUORVANE',
                dtnaienf='03/02/2012'):
    return {
        'numorg': numorg, 'matricul': matricul, 'RESPDOS': 'VORTAPIX', 'NOMNAIDOS': 'KLUMEDOR',
        'PRENOMDOS': 'TRASPELINE', 'DTNAIDOS': '', 'SEXDOS': '', 'nomenf': nomenf,
        'prenomen': prenomen, 'dtnaienf': dtnaienf, 'sexeenf': 'M',
    }


def _inscrits(*rows):
    defaults = {
        'inscription_id': '1', 'beneficiaire_id': '1', 'id_etat': '1', 'id_psp': '26-ZZZZ-0001',
        'nom': 'VORTAPIX', 'prenom': 'QUORVANE', 'date_naissance': '2012-02-03',
        'organisme': 'CAF', 'situation': 'jeune', 'allocataire_matricule': '9990001',
    }
    return pd.DataFrame([defaults | row for row in rows])


def _lca(**overrides):
    """A row of the LCA export of the beneficiaries without a matricule, matching _child()."""
    return {
        'beneficiaire_id': '1', 'situation': 'jeune', 'genre': 'M', 'nom': 'VORTAPIX',
        'prenom': 'QUORVANE', 'date_naissance': '2012-02-03', 'allocataire_qualite': '',
        'allocataire_nom': 'VORTAPIX', 'allocataire_prenom': 'TRASPELINE',
        'allocataire_date_naissance': '1984-07-14', 'allocataire_code_insee_naissance': '',
    } | overrides


def _conjoint(id_psp='26-ZZZZ-0001', nom_naissance='KLUMEDOR', nom_usage='', prenom='TRASPELINE',
              date_naissance='1984-07-14', qualite='Mme'):
    """The conjoint of the parent who FranceConnected: here the CNAF's responsable du dossier."""
    return dict(zip(lib.CONJOINT_COLUMNS,
                    [id_psp, nom_naissance, nom_usage, prenom, date_naissance, qualite]))


def _other_parent(**overrides):
    """The LCA row when the parent who FranceConnected is not the CNAF's allocataire."""
    return _lca(allocataire_prenom='ORBELIN', allocataire_date_naissance='1982-01-01',
                allocataire_qualite='M', **overrides)


def _export_sans(df_first, df_aeeh, df_inscrits, *lca_rows, conjoints=()):
    return lib.match_inscrits_sans_matricule(
        lib.select_cnaf_inscrits_sans_matricule(df_inscrits),
        pd.DataFrame(lca_rows, columns=fc.LCA_COLUMNS),
        lib.build_fc_candidates(df_first, df_aeeh),
        pd.DataFrame(list(conjoints), columns=lib.CONJOINT_COLUMNS))


def _export(df_first, df_aeeh, df_inscrits):
    df_raw = lib.build_raw_candidates(df_first, df_aeeh)
    df_matched, df_unmatched, several = lib.match_inscrits(
        lib.select_cnaf_inscrits(df_inscrits), df_raw)
    return lib.format_output(df_matched), df_unmatched, several


def test_fc_candidates_carry_file_situation_and_address():
    df_first = _first_file(_child(ADRLIG3DESTDOS='12 RUE DES GLORANTES', ADRLIG5DESTDOS='14400 PLOVENTIN',
                                  NUMINSEE='14047', origine='AAH'))
    df_aeeh = _aeeh_file(_aeeh_child(matricul='99883') | {'ADRLIG5DESTDOS': '61000 MURSAVIN',
                                                          'NUMIN': '61001'})

    result = lib.build_fc_candidates(df_first, df_aeeh)

    assert result['fichier'].tolist() == [1, 2]
    assert result['situation_cnaf'].tolist() == ['AAH', 'AEEH']
    assert result['allocataire-matricule'].tolist() == ['9990001', '0099883']
    assert result['adresse_allocataire-voie'].tolist() == ['12 RUE DES GLORANTES', '']
    assert result['adresse_allocataire-code_postal'].tolist() == ['14400', '61000']
    assert result['adresse_allocataire-commune'].tolist() == ['PLOVENTIN', 'MURSAVIN']
    assert result['adresse_allocataire-code_insee'].tolist() == ['14047', '61001']


def test_cnaf_table_keeps_only_what_can_change_a_verdict_sorted_by_birthdate():
    df_first = _first_file(
        _child(prenom='QUORVANE', dtnaienf='03/02/2012'),
        _child(prenom='BRELINOX', dtnaienf='14/05/2008'),
        _child(prenom='OSKANE', dtnaienf='31/12/1995'),  # before the AAH floor
        _child(prenom='PLUMIRE', dtnaienf='01/01/2021'),  # after the QF / AEEH ceiling
        _child(prenom='ZORMIDAL', dtnaienf='pas une date'),
        _child(prenom='TALMORIX', dtnaienf='01/01/1996', origine='AEEH'),
    )
    # The AEEH file's copy of TALMORIX is the same row but for its file; QUORVANE's is not an
    # AEEH row in the first file, so it stays.
    df_aeeh = _aeeh_file(_aeeh_child(prenomen='TALMORIX', dtnaienf='01/01/1996')
                         | {'DTNAIDOS': '14/07/1984', 'SEXDOS': 'F'},
                         _aeeh_child(prenomen='QUORVANE', dtnaienf='03/02/2012'))

    table, stats = lib.build_fc_candidates(df_first, df_aeeh).pipe(lib.to_cnaf_table)

    assert list(table.columns) == list(lib.CNAF_TABLE_COLUMNS.values())
    assert list(zip(table['prenom'], table['fichier'])) == [
        ('TALMORIX', 1), ('BRELINOX', 1), ('QUORVANE', 1), ('QUORVANE', 2)]
    assert stats == {'lignes': 8, 'hors_fenetre_ou_sans_date': 3,
                     'doublons_entre_fichiers': 1, 'gardees': 4}


def test_cnaf_table_rows_read_back_carry_the_columns_the_matching_reads():
    table, _ = lib.to_cnaf_table(lib.build_fc_candidates(_first_file(_child()), _aeeh_file()))

    back = lib.from_cnaf_table(table.astype(str))

    assert set(fc.CNAF_COLUMNS) <= set(back.columns)
    assert back.loc[0, 'fichier'] == 1
    assert back.loc[0, 'fichier_cnaf'] == 'ars'
    assert back.loc[0, 'situation_cnaf'] == 'jeune'


def test_align_aeeh_export_renames_to_first_file_columns():
    result = lib.align_aeeh_export(_aeeh_file(_aeeh_child()))

    assert list(result.columns) == lib.RAW_COLUMNS
    assert result.loc[0, 'CODORG'] == '143'
    assert result.loc[0, 'MATRICULE'] == '9990001'
    assert result.loc[0, 'NOMENF'] == 'VORTAPIX'
    assert result.loc[0, 'ORIGINESELECTION'] == 'AEEH'


def test_raw_identity_is_normalised_like_the_injected_one():
    df_first = _first_file(_child(nom=' Vortapix ', prenom='Zéphralune ', dtnaienf='03/02/2012'))
    df_inscrits = _inscrits({'prenom': 'ZEPHRALUNE'})

    df_output, df_unmatched, _ = _export(df_first, _aeeh_file(), df_inscrits)

    assert len(df_output) == 1
    assert df_unmatched.empty
    # the CNAF's own values are exported, not the normalised key, only without accents
    assert df_output.loc[0, 'PRENOMENF'] == 'Zephralune '
    assert df_output.loc[0, 'DTNAIENF'] == '03/02/2012'


def test_non_caf_inscrits_and_missing_matricules_are_left_out():
    df_first = _first_file(
        _child(),
        _child(matricule='', prenom='MIVALDOZ'),
    )
    df_inscrits = _inscrits(
        {'beneficiaire_id': '1', 'organisme': 'MSA'},
        {'beneficiaire_id': '2', 'prenom': 'MIVALDOZ', 'allocataire_matricule': ''},
    )

    assert lib.select_cnaf_inscrits(df_inscrits).empty
    assert lib.select_cnaf_inscrits_sans_matricule(df_inscrits)['beneficiaire_id'].tolist() == ['2']
    assert len(lib.build_raw_candidates(df_first, _aeeh_file())) == 1


def test_sibling_without_inscription_is_not_exported():
    df_first = _first_file(_child(prenom='QUORVANE'), _child(prenom='MIVALDOZ'))

    df_output, _, _ = _export(df_first, _aeeh_file(), _inscrits({}))

    assert df_output['PRENOMENF'].tolist() == ['QUORVANE']


def test_child_in_both_files_keeps_the_row_of_its_situation():
    df_first = _first_file(_child(origine='ARS', SEXDOS='F'))
    df_aeeh = _aeeh_file(_aeeh_child())
    df_raw = lib.build_raw_candidates(df_first, df_aeeh)

    df_matched, _, several = lib.match_inscrits(_inscrits({'situation': 'AEEH'}), df_raw)

    assert several == 1
    assert df_matched['fichier'].tolist() == [2]
    assert lib.format_output(df_matched).loc[0, 'SEXDOS'] == ''


def test_first_file_wins_a_situation_tie():
    df_first = _first_file(_child(origine='AEEH', SEXDOS='F'))
    df_raw = lib.build_raw_candidates(df_first, _aeeh_file(_aeeh_child()))

    df_matched, _, _ = lib.match_inscrits(_inscrits({'situation': 'AEEH'}), df_raw)

    assert df_matched['fichier'].tolist() == [1]


def test_exact_raw_duplicates_give_one_row():
    df_first = _first_file(_child(), _child())

    df_output, _, several = _export(df_first, _aeeh_file(), _inscrits({}))

    assert len(df_output) == 1
    assert several == 0


def test_inscrit_not_found_is_returned_with_its_identifiers_only():
    df_inscrits = _inscrits({'beneficiaire_id': '7', 'inscription_id': '70', 'prenom': 'BRELINOX'})

    df_output, df_unmatched, _ = _export(_first_file(_child()), _aeeh_file(), df_inscrits)

    assert df_output.empty
    assert list(df_unmatched.columns) == lib.UNMATCHED_COLUMNS
    assert df_unmatched['beneficiaire_id'].tolist() == ['7']
    assert df_unmatched['motif'].tolist() == [lib.MOTIF_NOT_FOUND]


def test_unparsable_child_birthdate_never_matches():
    df_raw = lib.build_raw_candidates(_first_file(_child(dtnaienf='')), _aeeh_file())

    assert df_raw.empty


def test_output_has_the_requested_columns_sorted_by_codorg_as_a_number():
    df_first = _first_file(
        _child(codorg='143', matricule='9990001'),
        _child(codorg='21', matricule='9990002', prenom='MIVALDOZ'),
        _child(codorg='41', matricule='9990003', prenom='BRELINOX', origine='AAH'),
    )
    df_inscrits = _inscrits(
        {'beneficiaire_id': '1'},
        {'beneficiaire_id': '2', 'prenom': 'MIVALDOZ', 'allocataire_matricule': '9990002'},
        {'beneficiaire_id': '3', 'prenom': 'BRELINOX', 'allocataire_matricule': '9990003',
         'situation': 'AAH'},
    )

    df_output, _, _ = _export(df_first, _aeeh_file(), df_inscrits)

    assert list(df_output.columns) == lib.OUTPUT_COLUMNS
    assert 'NOM_BENEF' in df_output.columns and 'NOMENF' not in df_output.columns
    assert df_output['CODORG'].tolist() == ['021', '041', '143']


def test_output_codorg_always_has_three_digits():
    df_matched = pd.DataFrame([_child(codorg='41', matricule='9990001'),
                               _child(codorg='143', matricule='9990002')])

    df_output = lib.format_output(df_matched)

    assert df_output['CODORG'].tolist() == ['041', '143']
    assert lib.format_output(df_output.rename(columns={'NOM_BENEF': 'NOMENF'})).equals(df_output)


def test_output_has_no_accent_in_any_column():
    df_matched = pd.DataFrame([_child(RESPDOS='DÉVORAX', PRENOMDOS='Cœlina', nom='VORTÄPIX',
                                      prenom='Françoz')])

    df_output = lib.format_output(df_matched)

    assert df_output.loc[0, ['RESPDOS', 'PRENOMDOS', 'NOM_BENEF', 'PRENOMENF']].tolist() == \
        ['DEVORAX', 'Coelina', 'VORTAPIX', 'Francoz']
    assert lib.non_ascii_values(df_output) == []


def _foyer(**overrides):
    """A responsable du dossier block, every column distinct from _child()'s."""
    return {'RESPDOS': 'BRUNDALOX', 'NOMNAIDOS': 'BRUNDALOX', 'PRENOMDOS': 'ORBELIN',
            'DTNAIDOS': '01/01/1982', 'SEXDOS': 'M'} | overrides


def _responsable(df_first, df_aeeh, matricule='0099883'):
    return lib.responsables_dossier(df_first, df_aeeh).loc[matricule].to_dict()


def test_responsable_comes_from_a_non_aah_row_whatever_the_file():
    aah = _child(matricule='0099883', origine='AAH')
    df_aeeh = _aeeh_file(_aeeh_child(matricul='99883') | _foyer())

    assert _responsable(_first_file(aah), df_aeeh) == _foyer() | {'DTNAIDOS': '01/01/1982'}


def test_responsable_comes_from_the_first_file_on_a_tie():
    df_first = _first_file(_child(matricule='0099883') | _foyer())
    df_aeeh = _aeeh_file(_aeeh_child(matricul='99883'))

    assert _responsable(df_first, df_aeeh) == _foyer()


def test_household_with_only_an_aah_row_keeps_its_allocataire():
    df_first = _first_file(_child(matricule='0099883', origine='AAH') | _foyer())

    assert _responsable(df_first, _aeeh_file()) == _foyer()


def test_children_of_one_household_get_the_same_responsable():
    df_first = _first_file(_child(matricule='0099883') | _foyer())
    df_aeeh = _aeeh_file(_aeeh_child(matricul='99883', prenomen='MIVALDOZ'))
    df_inscrits = _inscrits(
        {'beneficiaire_id': '1', 'allocataire_matricule': '0099883'},
        {'beneficiaire_id': '2', 'allocataire_matricule': '0099883', 'prenom': 'MIVALDOZ',
         'situation': 'AEEH'})
    df_matched, _, _ = lib.match_inscrits(lib.select_cnaf_inscrits(df_inscrits),
                                          lib.build_raw_candidates(df_first, df_aeeh))
    assert df_matched['fichier'].tolist() == [1, 2]

    df_matched, counts = lib.reassocier_responsable(
        df_matched, lib.responsables_dossier(df_first, df_aeeh))

    assert df_matched[lib.RESPONSABLE_COLUMNS].to_dict('records') == [_foyer(), _foyer()]
    assert counts == {'aah_completees': 0, 'responsables_changes': 1}


def test_aah_conjoint_moves_to_the_child_columns_under_the_households_responsable():
    df_first = _first_file(
        _child(matricule='0099883') | _foyer(),
        _child(matricule='0099883', origine='AAH', nom='KLUMEDOR', prenom='TRASPELINE',
               dtnaienf='14/07/1984', SEXENF='F'),
    )
    df_matched = df_first.iloc[[1]].assign(fichier=1)

    df_matched, counts = lib.reassocier_responsable(
        df_matched, lib.responsables_dossier(df_first, _aeeh_file()))

    row = lib.format_output(df_matched).loc[0]
    assert row[['NOM_BENEF', 'PRENOMENF', 'DTNAIENF', 'SEXENF']].tolist() == \
        ['VORTAPIX', 'TRASPELINE', '14/07/1984', 'F']
    assert row[lib.RESPONSABLE_COLUMNS].to_dict() == _foyer()
    assert counts == {'aah_completees': 1, 'responsables_changes': 1}


def test_aah_without_allocataire_birthdate_keeps_its_child_one():
    df_first = _first_file(_child(origine='AAH', DTNAIDOS='', SEXDOS='', dtnaienf='14/07/1984',
                                  SEXENF='F'))

    df_matched, _ = lib.reassocier_responsable(df_first.assign(fichier=1),
                                               lib.responsables_dossier(df_first, _aeeh_file()))

    assert df_matched.loc[0, ['NOMENF', 'DTNAIENF', 'SEXENF']].tolist() == ['VORTAPIX', '14/07/1984', 'F']


def test_padded_lca_matricule_finds_the_unpadded_aeeh_row():
    df_aeeh = _aeeh_file(_aeeh_child(matricul='99883'))
    df_inscrits = _inscrits({'allocataire_matricule': '0099883', 'situation': 'AEEH'})

    df_output, df_unmatched, _ = _export(_first_file(), df_aeeh, df_inscrits)

    assert df_unmatched.empty
    assert df_output['MATRICULE'].tolist() == ['99883']


def test_inscrit_without_matricule_is_exported_alike():
    df_first = _first_file(
        _child(codorg='143', matricule='9990001'),
        _child(codorg='21', matricule='9990002', prenom='MIVALDOZ'),
    )
    df_inscrits = _inscrits(
        {'beneficiaire_id': '1'},
        {'beneficiaire_id': '2', 'prenom': 'MIVALDOZ', 'allocataire_matricule': ''},
    )

    df_matched_avec, _, _ = lib.match_inscrits(
        lib.select_cnaf_inscrits(df_inscrits), lib.build_raw_candidates(df_first, _aeeh_file()))
    df_matched_sans, df_unmatched_sans = _export_sans(
        df_first, _aeeh_file(), df_inscrits, _lca(beneficiaire_id='2', prenom='MIVALDOZ'))
    df_output = lib.format_output(pd.concat([df_matched_avec, df_matched_sans]))

    assert df_unmatched_sans.empty
    assert list(df_output.columns) == lib.OUTPUT_COLUMNS
    assert df_output[['CODORG', 'MATRICULE', 'PRENOMENF']].values.tolist() == [
        ['021', '9990002', 'MIVALDOZ'], ['143', '9990001', 'QUORVANE']]
    assert df_output.loc[0, 'RESPDOS'] == 'VORTAPIX'
    assert df_output.loc[0, 'DTNAIDOS'] == '14/07/1984'


def test_inscrit_without_matricule_not_found_gets_its_verdict_as_motif():
    df_first = _first_file(
        _child(matricule='9990001'),
        _child(matricule='9990002'),
        _child(matricule='9990003', prenom='BRELINOX'),
    )
    df_inscrits = _inscrits(
        {'beneficiaire_id': '1', 'allocataire_matricule': ''},
        {'beneficiaire_id': '2', 'prenom': 'BRELINOX', 'allocataire_matricule': ''},
        {'beneficiaire_id': '3', 'prenom': 'ZORMIDAL', 'allocataire_matricule': ''},
        {'beneficiaire_id': '4', 'prenom': 'QUELVANIX', 'allocataire_matricule': ''},
    )

    df_matched, df_unmatched = _export_sans(
        df_first, _aeeh_file(), df_inscrits,
        # two households with the same child and allocataire
        _lca(beneficiaire_id='1'),
        # the child is in the CNAF file, under another allocataire
        _lca(beneficiaire_id='2', prenom='BRELINOX', allocataire_prenom='PLOVERANE'),
        # the child is in no CNAF file; 4 is missing from the LCA export
        _lca(beneficiaire_id='3', prenom='ZORMIDAL'),
    )

    assert df_matched.empty
    assert list(df_unmatched.columns) == lib.UNMATCHED_COLUMNS
    assert dict(zip(df_unmatched['beneficiaire_id'], df_unmatched['motif'])) == {
        '1': 'ambigu', '2': lib.MOTIF_OTHER_ALLOCATAIRE, '3': 'aucun',
        '4': lib.MOTIF_NOT_IN_FC_EXPORT}


def test_inscrit_without_matricule_in_both_files_keeps_the_row_of_its_situation():
    df_first = _first_file(_child(origine='ARS'))
    df_aeeh = _aeeh_file(_aeeh_child(matricul='9990001'))
    df_inscrits = _inscrits({'allocataire_matricule': '', 'situation': 'AEEH'})

    df_matched, _ = _export_sans(df_first, df_aeeh, df_inscrits, _lca(situation='AEEH'))

    # the ARS row scores higher (allocataire birthdate), the situation still wins
    assert df_matched['fichier'].tolist() == [2]
    assert df_matched.loc[0, 'ORIGINESELECTION'] == 'AEEH'


def test_aah_inscrit_without_matricule_is_found_through_the_allocataire_columns():
    df_first = _first_file(_child(origine='AAH', nom='KLUMEDOR', prenom='TRASPELINE',
                                  dtnaienf='14/07/1984', SEXENF='F'))
    df_inscrits = _inscrits({'allocataire_matricule': '', 'situation': 'AAH'})
    lca = _lca(situation='AAH', genre='F', nom='VORTAPIX', prenom='TRASPELINE',
               date_naissance='1984-07-14')

    df_matched, df_unmatched = _export_sans(df_first, _aeeh_file(), df_inscrits, lca)

    assert df_unmatched.empty
    assert lib.format_output(df_matched).loc[0, 'NOM_BENEF'] == 'KLUMEDOR'


def test_child_found_through_the_conjoint_when_the_other_parent_connected():
    df_inscrits = _inscrits({'allocataire_matricule': ''})

    df_matched, df_unmatched = _export_sans(
        _first_file(_child()), _aeeh_file(), df_inscrits, _other_parent(), conjoints=[_conjoint()])

    assert df_unmatched.empty
    assert df_matched['via_conjoint'].tolist() == [True]
    assert df_matched['MATRICULE'].tolist() == ['9990001']
    report = lib.via_conjoint_report(lib.select_cnaf_inscrits_sans_matricule(df_inscrits), df_matched)
    assert list(report.columns) == lib.VIA_CONJOINT_COLUMNS
    assert report[['id_psp', 'MATRICULE', 'CODORG']].values.tolist() == [['26-ZZZZ-0001', '9990001', '143']]


def test_child_found_through_the_connected_parent_is_not_via_conjoint():
    df_matched, _ = _export_sans(
        _first_file(_child()), _aeeh_file(), _inscrits({'allocataire_matricule': ''}), _lca(),
        conjoints=[_conjoint(nom_naissance='VORTAPIX', prenom='ORBELIN', date_naissance='1982-01-01',
                             qualite='M')])

    assert df_matched['via_conjoint'].tolist() == [False]


def test_other_parent_without_known_conjoint_gets_its_own_motif():
    df_matched, df_unmatched = _export_sans(
        _first_file(_child()), _aeeh_file(), _inscrits({'allocataire_matricule': ''}), _other_parent())

    assert df_matched.empty
    assert df_unmatched['motif'].tolist() == [lib.MOTIF_OTHER_ALLOCATAIRE]


def test_conjoint_matching_through_its_usage_name_only():
    conjoint = _conjoint(nom_naissance='PRAVELON', nom_usage='VORTAPIX')

    df_matched, _ = _export_sans(
        _first_file(_child()), _aeeh_file(), _inscrits({'allocataire_matricule': ''}),
        _other_parent(), conjoints=[conjoint])

    assert df_matched['via_conjoint'].tolist() == [True]


def test_conjoint_with_another_birthdate_than_the_cnaf_allocataire_is_rejected():
    df_matched, df_unmatched = _export_sans(
        _first_file(_child()), _aeeh_file(), _inscrits({'allocataire_matricule': ''}),
        _other_parent(), conjoints=[_conjoint(date_naissance='1990-05-05')])

    assert df_matched.empty
    assert df_unmatched['motif'].tolist() == [lib.MOTIF_OTHER_ALLOCATAIRE]


def test_connected_parent_and_conjoint_reaching_two_households_is_ambiguous():
    df_first = _first_file(
        _child(matricule='9990001'),
        _child(matricule='9990002', PRENOMDOS='ORBELIN', NOMNAIDOS='VORTAPIX', DTNAIDOS='01/01/1982'),
    )

    df_matched, df_unmatched = _export_sans(
        df_first, _aeeh_file(), _inscrits({'allocataire_matricule': ''}), _other_parent(),
        conjoints=[_conjoint()])

    assert df_matched.empty
    assert df_unmatched['motif'].tolist() == ['ambigu']


def _export_rows(sizes):
    """A format_output export with sizes[codorg] distinct rows per caisse."""
    return lib.format_output(pd.DataFrame([
        _child(codorg=codorg, matricule=f"{index:07d}")
        for codorg, size in sizes.items() for index in range(size)
    ]))


PROCESSED_AT = datetime(2026, 12, 16, 9, 5, 3)


def _framed_export(sizes):
    """_export_rows, or an empty export when sizes is empty."""
    return _export_rows(sizes) if sizes else pd.DataFrame(columns=lib.OUTPUT_COLUMNS, dtype=str)


def test_framed_csv_has_the_passport_and_fin_lines_and_no_column_names():
    df_export = _export_rows({'41': 2, '21': 1})

    lines = lib.framed_csv(df_export, PROCESSED_AT).splitlines()

    assert lines[0] == 'PASSPORT;16/12/2026;09:05:03'
    assert lines[-1] == 'FIN;3'
    assert lines[1:-1] == df_export.to_csv(sep=';', header=False, index=False).splitlines()
    assert lines[1].startswith('021;0000000;VORTAPIX;')


def test_framed_csv_of_an_empty_export_counts_zero():
    df_export = _framed_export({})

    assert lib.framed_csv(df_export, PROCESSED_AT) == 'PASSPORT;16/12/2026;09:05:03\nFIN;0\n'


@pytest.mark.parametrize('sizes', [{'41': 2, '21': 1}, {}])
def test_read_framed_csv_gives_the_export_back(tmp_path, sizes):
    df_export = _framed_export(sizes)
    filepath = tmp_path / 'cnaf-inscrits.csv'
    filepath.write_text(lib.framed_csv(df_export, PROCESSED_AT), encoding='utf-8')

    df_read = lib.read_framed_csv(filepath)

    assert list(df_read.columns) == lib.OUTPUT_COLUMNS
    assert df_read.values.tolist() == df_export.values.tolist()


@pytest.mark.parametrize('broken', [
    lambda text: text.replace('PASSPORT', 'PASPORT'),
    lambda text: text.replace('FIN;2', 'FIN;3'),
    lambda text: text.replace('\nFIN;2\n', '\n'),
    lambda text: text.split('\n', 1)[1],
])
def test_read_framed_csv_refuses_a_broken_frame(tmp_path, broken):
    filepath = tmp_path / 'cnaf-inscrits.csv'
    filepath.write_text(broken(lib.framed_csv(_export_rows({'41': 2}), PROCESSED_AT)),
                        encoding='utf-8')

    with pytest.raises(ValueError):
        lib.read_framed_csv(filepath)


def test_allocation_gives_one_per_caisse_and_shares_the_rest_in_proportion():
    allocation = lib.allocate_sample(pd.Series({'41': 1, '21': 11, '143': 101}), 12)

    assert allocation.to_dict() == {'41': 1, '21': 2, '143': 9}


def test_allocation_never_exceeds_a_caisse_size():
    counts = pd.Series({'41': 2, '21': 3, '143': 95})

    allocation = lib.allocate_sample(counts, 99)

    assert allocation.sum() == 99
    assert (allocation <= counts).all() and (allocation >= 1).all()


def test_allocation_keeps_everything_when_the_population_is_small_enough():
    counts = pd.Series({'41': 2, '21': 3})

    assert lib.allocate_sample(counts, 10).to_dict() == counts.to_dict()


def test_allocation_refuses_fewer_places_than_caisses():
    with pytest.raises(ValueError):
        lib.allocate_sample(pd.Series({'41': 2, '21': 3, '143': 4}), 2)


def test_sample_has_the_requested_size_every_caisse_and_the_export_sort():
    df_export = _export_rows({'143': 40, '41': 1, '21': 25, '981': 3})

    df_sample = lib.sample_output(df_export, n=20)

    assert len(df_sample) == 20
    assert list(df_sample.columns) == lib.OUTPUT_COLUMNS
    assert df_sample['CODORG'].unique().tolist() == ['021', '041', '143', '981']
    assert not df_sample.duplicated().any()


def test_same_seed_gives_the_same_sample():
    df_export = _export_rows({'41': 30, '21': 30})

    first = lib.sample_output(df_export, n=10, seed=1)

    assert first.equals(lib.sample_output(df_export, n=10, seed=1))
    assert not first.equals(lib.sample_output(df_export, n=10, seed=2))


def _unmatched(*rows):
    """cnaf-non-retrouves rows: (id_psp, motif[, situation]), situation 'jeune' by default."""
    return pd.DataFrame([{'inscription_id': str(i), 'beneficiaire_id': str(i), 'id_psp': row[0],
                          'situation': row[2] if len(row) > 2 else 'jeune', 'motif': row[1]}
                         for i, row in enumerate(rows, start=1)],
                        columns=lib.UNMATCHED_COLUMNS)


ENFANTS_QF = ('[{"nom_naissance": "VORTAPIX", "nom_usage": "", "prenoms": "QUORVANE", '
              '"date_naissance": "03/02/2012", "sexe": "M"}, '
              '{"nom_naissance": "VORTAPIX", "nom_usage": "", "prenoms": "ZELMIRA", '
              '"date_naissance": "2015-09-21", "sexe": "F"}]')


def _worker(id_psp, **overrides):
    """A row of cnaf_non_retrouves_fc_export.sql: a child code with the CAF's answer."""
    return {
        'id_psp': id_psp, 'source': 'enfant', 'enfant_nom': 'VORTAPIX',
        'enfant_prenom': 'QUORVANE', 'enfant_date_naissance': '2012-02-03', 'qf_enfants': ENFANTS_QF,
        'fc_nom_naissance': 'KLUMEDOR', 'fc_nom_usage': 'VORTAPIX', 'fc_prenoms': 'TRASPELINE',
        'fc_date_naissance': '1984-07-14', 'fc_genre': 'female', 'fc_code_insee_naissance': '14047',
        'fc_code_pays_naissance': '99100', 'fc_courriel': 'traspeline@exemple.invalid',
        'qf_fournisseur': 'CNAF', 'qf_valeur': '642', 'qf_annee': '2026', 'qf_mois': '8',
        'adresse_destinataire': 'MME KLUMEDOR TRASPELINE', 'adresse_complement_information': '',
        'adresse_complement_information_geographique': 'RESIDENCE DES ZORBALES',
        'adresse_numero_libelle_voie': '12 RUE DU PLOMANTIN', 'adresse_lieu_dit': '',
        'adresse_code_postal_ville': '75001 VILLEZORAN', 'adresse_pays': 'FRANCE',
        'allocataire_1_nom_naissance': 'KLUMEDOR', 'allocataire_1_nom_usage': 'VORTAPIX',
        'allocataire_1_prenoms': 'TRASPELINE', 'allocataire_1_date_naissance': '14/07/1984',
        'allocataire_1_sexe': 'F', 'allocataire_2_nom_naissance': 'VORTAPIX',
        'allocataire_2_nom_usage': '', 'allocataire_2_prenoms': 'GALMIREN',
        'allocataire_2_date_naissance': '1982-11-17', 'allocataire_2_sexe': 'M',
    } | overrides


def _workers(*rows):
    return pd.DataFrame(list(rows), columns=lib.WORKER_COLUMNS)


def test_non_retrouves_columns_are_the_requested_ones():
    assert len(lib.NON_RETROUVES_COLUMNS) == 36
    assert lib.NON_RETROUVES_COLUMNS[:4] == ['id_psp', 'situation', 'fc_nom_naissance', 'fc_nom_usage']
    assert lib.NON_RETROUVES_COLUMNS[-5:] == [
        'enfant_nom_naissance', 'enfant_nom_usage', 'enfant_prenoms', 'enfant_date_naissance',
        'enfant_sexe']


def test_population_keeps_one_code_per_inscrit_without_matricule():
    df_unmatched = _unmatched(('26-ZZZZ-AAAB', 'aucun'), ('26-ZZZZ-AAAB', 'aucun'),
                              ('26-ZZZZ-AAAC', lib.MOTIF_NOT_FOUND), ('', 'ambigu'),
                              ('26-ZZZZ-AAAD', 'ambigu', 'AEEH'), ('26-ZZZZ-AAAE', 'aucun', 'AAH'))

    df_population = lib.non_retrouves_population(df_unmatched)

    assert df_population.values.tolist() == [
        ['26-ZZZZ-AAAB', 'QF', 'aucun'], ['26-ZZZZ-AAAD', 'AEEH', 'ambigu'],
        ['26-ZZZZ-AAAE', 'AAH', 'aucun'],
    ]


def test_rows_carry_the_worker_fields_and_the_childs_entry_with_iso_dates():
    df_population = lib.non_retrouves_population(_unmatched(('26-ZZZZ-AAAB', 'aucun')))

    df_rows = lib.non_retrouves_rows(df_population, _workers(_worker('26-ZZZZ-AAAB')))

    expected = {'situation': 'QF'} | {column: value for column, value in _worker('26-ZZZZ-AAAB').items()
                                      if column in lib.NON_RETROUVES_COLUMNS} | {
        'allocataire_1_date_naissance': '1984-07-14',
        'enfant_nom_naissance': 'VORTAPIX', 'enfant_nom_usage': '', 'enfant_prenoms': 'QUORVANE',
        'enfant_date_naissance': '2012-02-03', 'enfant_sexe': 'M', 'motif': 'aucun',
    }
    assert list(df_rows.columns) == [*lib.NON_RETROUVES_COLUMNS, 'motif']
    assert df_rows.iloc[0].to_dict() == expected


def test_child_is_found_by_its_usage_name_and_left_empty_without_an_entry_or_on_a_self_code():
    enfants = ('[{"nom_naissance": "KLUMEDOR", "nom_usage": "VORTAPIX", "prenoms": "QUORVANE", '
               '"date_naissance": "2012-02-03", "sexe": "M"}]')
    df_population = lib.non_retrouves_population(_unmatched(
        ('26-ZZZZ-AAAB', 'aucun'), ('26-ZZZZ-AAAC', 'aucun'), ('26-ZZZZ-AAAD', 'aucun'),
        ('26-ZZZZ-AAAE', 'aucun')))
    df_worker = _workers(
        _worker('26-ZZZZ-AAAB', qf_enfants=enfants),
        _worker('26-ZZZZ-AAAC', enfant_prenom='PLINDOVAR', fc_prenoms='B'),
        _worker('26-ZZZZ-AAAD', source='self', enfant_nom='', enfant_prenom='',
                enfant_date_naissance='', fc_prenoms='C'),
        _worker('26-ZZZZ-AAAE', qf_enfants='', qf_fournisseur='', fc_prenoms='D'),
    )

    df_rows = lib.non_retrouves_rows(df_population, df_worker)

    assert df_rows[['enfant_nom_naissance', 'enfant_nom_usage', 'enfant_sexe']].values.tolist() == [
        ['KLUMEDOR', 'VORTAPIX', 'M'], ['', '', ''], ['', '', ''], ['', '', ''],
    ]


def test_codes_unknown_to_the_worker_are_left_out():
    df_population = lib.non_retrouves_population(_unmatched(
        ('26-ZZZZ-AAAB', 'aucun'), ('26-ZZZZ-AAAC', 'aucun'), ('26-ZZZZ-AAAD', 'ambigu')))
    df_worker = _workers(_worker('26-ZZZZ-AAAB'), _worker('26-ZZZZ-AAAC'))

    df_rows = lib.non_retrouves_rows(df_population, df_worker)

    assert df_rows[['id_psp', 'motif']].values.tolist() == [['26-ZZZZ-AAAB', 'aucun'], ['26-ZZZZ-AAAC', 'aucun']]


def test_non_retrouves_sample_has_the_requested_columns_every_motif_and_is_reproducible():
    motifs = ['aucun'] * 30 + ['ambigu'] * 8 + [lib.MOTIF_OTHER_ALLOCATAIRE, lib.MOTIF_NOT_IN_FC_EXPORT]
    codes = [f"26-ZZZZ-{chr(65 + b // 26)}{chr(65 + b % 26)}AA" for b in range(len(motifs))]
    df_rows = lib.non_retrouves_rows(
        lib.non_retrouves_population(_unmatched(*zip(codes, motifs))),
        _workers(*[_worker(code, fc_prenoms=f"TRASPELINE{code[-4:]}") for code in codes]))

    df_sample = lib.sample_non_retrouves(df_rows, n=10)

    assert len(df_sample) == 10
    assert list(df_sample.columns) == lib.NON_RETROUVES_COLUMNS
    assert df_sample['fc_prenoms'].is_monotonic_increasing
    drawn = df_sample.merge(df_rows, on=lib.NON_RETROUVES_COLUMNS)
    assert set(drawn['motif']) == set(motifs)
    assert df_sample.equals(lib.sample_non_retrouves(df_rows, n=10))
