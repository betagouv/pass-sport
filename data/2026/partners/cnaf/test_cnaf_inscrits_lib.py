"""Unit tests for cnaf_inscrits_lib, the matching behind 25_11_2026_export_cnaf_inscrits.py.

Run from data/: source .venv/bin/activate && pytest 2026/partners/cnaf/test_cnaf_inscrits_lib.py
"""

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
    # the CNAF's own values are exported, not the normalised key
    assert df_output.loc[0, 'PRENOMENF'] == 'Zéphralune '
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
        _child(codorg='7', matricule='9990003', prenom='BRELINOX', origine='AAH'),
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
    assert df_output['CODORG'].tolist() == ['7', '21', '143']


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
        ['21', '9990002', 'MIVALDOZ'], ['143', '9990001', 'QUORVANE']]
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


def test_allocation_gives_one_per_caisse_and_shares_the_rest_in_proportion():
    allocation = lib.allocate_sample(pd.Series({'7': 1, '21': 11, '143': 101}), 12)

    assert allocation.to_dict() == {'7': 1, '21': 2, '143': 9}


def test_allocation_never_exceeds_a_caisse_size():
    counts = pd.Series({'7': 2, '21': 3, '143': 95})

    allocation = lib.allocate_sample(counts, 99)

    assert allocation.sum() == 99
    assert (allocation <= counts).all() and (allocation >= 1).all()


def test_allocation_keeps_everything_when_the_population_is_small_enough():
    counts = pd.Series({'7': 2, '21': 3})

    assert lib.allocate_sample(counts, 10).to_dict() == counts.to_dict()


def test_allocation_refuses_fewer_places_than_caisses():
    with pytest.raises(ValueError):
        lib.allocate_sample(pd.Series({'7': 2, '21': 3, '143': 4}), 2)


def test_sample_has_the_requested_size_every_caisse_and_the_export_sort():
    df_export = _export_rows({'143': 40, '7': 1, '21': 25, '1000': 3})

    df_sample = lib.sample_output(df_export, n=20)

    assert len(df_sample) == 20
    assert list(df_sample.columns) == lib.OUTPUT_COLUMNS
    assert df_sample['CODORG'].unique().tolist() == ['7', '21', '143', '1000']
    assert not df_sample.duplicated().any()


def test_same_seed_gives_the_same_sample():
    df_export = _export_rows({'7': 30, '21': 30})

    first = lib.sample_output(df_export, n=10, seed=1)

    assert first.equals(lib.sample_output(df_export, n=10, seed=1))
    assert not first.equals(lib.sample_output(df_export, n=10, seed=2))



def _inscrit_sans(beneficiaire_id, **overrides):
    """An inscrit without a matricule, as extraction_inscrits.sql gives it."""
    return {
        'inscription_id': beneficiaire_id, 'beneficiaire_id': beneficiaire_id,
        'id_psp': f"26-ZZZZ-{int(beneficiaire_id):04d}", 'nom': 'VORTAPIX',
        'prenom': f"QUORVANE{beneficiaire_id}", 'date_naissance': '2012-02-03', 'genre': 'M',
        'situation': 'jeune', 'allocataire_matricule': '', 'allocataire_qualite': 'Mme',
        'allocataire_nom': 'KLUMEDOR', 'allocataire_prenom': 'TRASPELINE',
        'allocataire_date_naissance': '1984-07-14', 'allocataire_telephone': '',
        'allocataire_courriel': 'traspeline@exemple.invalid', 'adresse_allocataire_voie': '',
        'adresse_allocataire_cplt_adresse': '', 'adresse_allocataire_code_postal': '',
        'adresse_allocataire_commune': '', 'adresse_allocataire_code_insee': '',
        'allocataire_json': '{"nom": "KLUMEDOR", "code_insee_commune_naissance": "14047", '
                            '"code_pays_naissance": "99100"}',
    } | overrides


def _unmatched(*motifs):
    """cnaf-non-retrouves rows: (beneficiaire_id, motif)."""
    return pd.DataFrame([{'inscription_id': b, 'beneficiaire_id': b, 'id_psp': '', 'situation': 'jeune',
                          'motif': motif} for b, motif in motifs], columns=lib.UNMATCHED_COLUMNS)


def _foyers(*rows):
    """What the CAF's quotient_familial answer gave, by code (lib.FOYER_COLUMNS)."""
    return pd.DataFrame([{column: '' for column in lib.FOYER_COLUMNS} | row for row in rows],
                        columns=lib.FOYER_COLUMNS)


def test_non_retrouves_rows_keep_the_inscrits_without_matricule_as_raw_rows():
    df_inscrits = _inscrits(
        _inscrit_sans('1'),
        _inscrit_sans('1', inscription_id='11'),
        _inscrit_sans('2', allocataire_matricule='9990002'),
        _inscrit_sans('3'),
        _inscrit_sans('4'),
    )
    df_unmatched = _unmatched(('1', 'aucun'), ('2', lib.MOTIF_NOT_FOUND), ('4', 'ambigu'))

    df_rows = lib.non_retrouves_rows(df_inscrits, df_unmatched, _foyers())

    assert df_rows['PRENOMENF'].tolist() == ['QUORVANE1', 'QUORVANE4']
    assert df_rows['motif'].tolist() == ['aucun', 'ambigu']
    assert df_rows.iloc[0].to_dict() == {
        'CODORG': '', 'MATRICULE': '', 'RESPDOS': '', 'NOMNAIDOS': 'KLUMEDOR',
        'PRENOMDOS': 'TRASPELINE', 'DTNAIDOS': '14/07/1984', 'SEXDOS': 'F', 'NOMENF': 'VORTAPIX',
        'PRENOMENF': 'QUORVANE1', 'DTNAIENF': '03/02/2012', 'SEXENF': 'M', 'QUALDOS': 'Mme',
        'COMMUNENAIDOS': '14047', 'PAYSNAIDOS': '99100', 'ADRMAIL': 'traspeline@exemple.invalid',
        'NUMTEL': '', 'ADRESSE_VOIE': '', 'ADRESSE_CPLT': '', 'ADRESSE_CODE_POSTAL': '',
        'ADRESSE_COMMUNE': '', 'NUMINSEE': '', 'CONJ_QUALDOS': '', 'CONJ_RESPDOS': '',
        'CONJ_NOMNAIDOS': '', 'CONJ_PRENOMDOS': '', 'CONJ_DTNAIDOS': '', 'CONJ_SEXDOS': '',
        'motif': 'aucun',
    }


def test_non_retrouves_rows_carry_the_usage_name_and_conjoint_of_the_caf_answer():
    df_inscrits = _inscrits(_inscrit_sans('1'), _inscrit_sans('2', id_psp=''))
    df_foyers = _foyers(
        {'id_psp': '26-ZZZZ-0001', 'match-allocataire_nom_usage': 'VORTAPIX',
         'match-conjoint_nom_naissance': 'VORTAPIX', 'match-conjoint_prenom': 'GALMIREN',
         'match-conjoint_date_naissance': '1982-11-17', 'match-conjoint_qualite': 'M',
         'match-conjoint_genre': 'male'},
        {'id_psp': '', 'match-allocataire_nom_usage': 'TRELUNDOR'},
    )

    df_rows = lib.non_retrouves_rows(df_inscrits, _unmatched(('1', 'aucun'), ('2', 'aucun')), df_foyers)

    assert df_rows[['RESPDOS', 'CONJ_NOMNAIDOS', 'CONJ_PRENOMDOS', 'CONJ_DTNAIDOS',
                    'CONJ_QUALDOS', 'CONJ_SEXDOS']].values.tolist() == [
        ['VORTAPIX', 'VORTAPIX', 'GALMIREN', '17/11/1982', 'M', 'M'],
        ['', '', '', '', '', ''],
    ]


def test_non_retrouves_rows_leave_an_unparsable_date_empty_and_write_one_identity_once():
    df_inscrits = _inscrits(
        _inscrit_sans('1', prenom='QUORVANE', allocataire_date_naissance=''),
        _inscrit_sans('2', prenom='QUORVANE', allocataire_date_naissance='', id_psp='26-ZZZZ-0001'),
    )

    df_rows = lib.non_retrouves_rows(df_inscrits, _unmatched(('1', 'aucun'), ('2', 'aucun')), _foyers())

    assert len(df_rows) == 1
    assert df_rows.loc[0, 'DTNAIDOS'] == ''


def test_non_retrouves_sample_has_the_export_columns_then_the_others_and_every_motif():
    df_inscrits = _inscrits(*[_inscrit_sans(str(b)) for b in range(1, 41)])
    motifs = ['aucun'] * 30 + ['ambigu'] * 8 + [lib.MOTIF_OTHER_ALLOCATAIRE, lib.MOTIF_NOT_IN_FC_EXPORT]
    df_rows = lib.non_retrouves_rows(
        df_inscrits, _unmatched(*[(str(b), m) for b, m in enumerate(motifs, start=1)]), _foyers())

    df_sample = lib.sample_non_retrouves(df_rows, n=10)

    assert len(df_sample) == 10
    assert list(df_sample.columns) == lib.NON_RETROUVES_COLUMNS
    assert lib.NON_RETROUVES_COLUMNS[:len(lib.OUTPUT_COLUMNS)] == lib.OUTPUT_COLUMNS
    drawn = df_sample.merge(df_rows.rename(columns={'NOMENF': 'NOM_BENEF'}), on=lib.NON_RETROUVES_COLUMNS)
    assert set(drawn['motif']) == set(motifs)
    assert df_sample.equals(lib.sample_non_retrouves(df_rows, n=10))
