"""Unit tests for clean_cnaf_lib, the CNAF-specific logic of the two clean_cnaf notebooks
(clean_cnaf_1_before_qf_batch.ipynb and clean_cnaf_2_after_qf_batch.ipynb).

Everything the CNAF shares with the other partners is tested one folder up, in
../test_partners_lib.py.

Run from data/: source .venv/bin/activate && pytest 2026/partners/cnaf/test_clean_cnaf_lib.py
"""

import pandas as pd

import clean_cnaf_lib as lib


def _cnaf_csv_row(**overrides):
    values = {column: '' for column in lib.CNAF_RAW_COLUMNS}
    values.update(overrides)
    return ';'.join(values[column] for column in lib.CNAF_RAW_COLUMNS)


def _write_cnaf_csv(path, header, row):
    path.write_text(
        "PASSPORT;143;20260906;160036;;;;;;;;;;;;;;;;;;;;;\r\n"
        f"{header}\r\n"
        f"{row}\r\n",
        newline='',
    )


def test_read_raw_cnaf_csv_reads_columns_positionally(tmp_path):
    csv_file = tmp_path / "cnaf.csv"
    header = ';'.join(lib.CNAF_RAW_COLUMNS)
    row = _cnaf_csv_row(NUMINSEE='14047', ORIGINESELECTION='ARS')
    _write_cnaf_csv(csv_file, header, row)

    result = lib.read_raw_cnaf_csv(str(csv_file))

    assert list(result.columns) == lib.CNAF_RAW_COLUMNS
    assert result['NUMINSEE'].tolist() == ['14047']
    assert result['ORIGINESELECTION'].tolist() == ['ARS']


def test_read_raw_cnaf_csv_ignores_a_truncated_header_row(tmp_path):
    # CNAF's concatenation step has shipped this header line truncated to 200 of its 268
    # characters, dropping NUMINSEE onward. Columns must still land correctly since they
    # are read positionally rather than parsed from this row.
    csv_file = tmp_path / "cnaf_truncated_header.csv"
    header = ';'.join(lib.CNAF_RAW_COLUMNS)
    truncated_header = header[:200]
    row = _cnaf_csv_row(NUMINSEE='14047', ORIGINESELECTION='ARS')
    _write_cnaf_csv(csv_file, truncated_header, row)

    result = lib.read_raw_cnaf_csv(str(csv_file))

    assert list(result.columns) == lib.CNAF_RAW_COLUMNS
    assert result['NUMINSEE'].tolist() == ['14047']
    assert result['ORIGINESELECTION'].tolist() == ['ARS']


def test_clean_raw_cnaf_drops_last_row_and_strips_every_column():
    df = pd.DataFrame({
        'NOMENF': ['  DUPONT  ', ' MARTIN', 'trailing garbage'],
        'PRENOMENF': ['Jean ', '  Marie ', 'x'],
    })

    result = lib.clean_raw_cnaf(df)

    assert len(result) == 2
    assert result['NOMENF'].tolist() == ['DUPONT', 'MARTIN']
    assert result['PRENOMENF'].tolist() == ['Jean', 'Marie']


def test_clean_raw_cnaf_does_not_mutate_its_input():
    df = pd.DataFrame({'NOMENF': ['  DUPONT  ', 'garbage']})

    lib.clean_raw_cnaf(df)

    assert df['NOMENF'].tolist() == ['  DUPONT  ', 'garbage']


def test_split_postal_code_and_commune():
    df = pd.DataFrame({'ADRLIG5DESTDOS': ['75001 PARIS', '97400 SAINT DENIS']})

    result = lib.split_postal_code_and_commune(df)

    assert result['CODE_POSTAL'].tolist() == ['75001', '97400']
    # a commune made of several words must not be truncated
    assert result['COMMUNE'].tolist() == ['PARIS', 'SAINT DENIS']


def test_split_postal_code_and_commune_strips_extra_spaces():
    df = pd.DataFrame({'ADRLIG5DESTDOS': ['75001  PARIS ']})

    result = lib.split_postal_code_and_commune(df)

    assert result['CODE_POSTAL'].tolist() == ['75001']
    assert result['COMMUNE'].tolist() == ['PARIS']


def test_split_postal_code_and_commune_without_any_space_leaves_the_commune_empty():
    df = pd.DataFrame({'ADRLIG5DESTDOS': ['14400', '']})

    result = lib.split_postal_code_and_commune(df)

    assert result['CODE_POSTAL'].tolist() == ['14400', '']
    assert result['COMMUNE'].isna().all()


def _address_lines(**overrides):
    return {'ADRLIG1DESTDOS': 'CHEZ MME TRUVELIN', 'ADRLIG2DESTDOS': '',
            'ADRLIG3DESTDOS': '12 RUE DES', 'ADRLIG4DESTDOS': 'GLORANTES',
            'ADRLIG5DESTDOS': '14400 PLOVENTIN'} | overrides


def test_allocataire_address_of_the_first_file():
    df = pd.DataFrame([_address_lines(NUMINSEE='14047', NOMENF='VORTAPIX')], index=[7])

    result = lib.allocataire_address(df)

    assert list(result.columns) == lib.ADDRESS_COLUMNS
    assert result.index.tolist() == [7]
    assert result.iloc[0].tolist() == ['12 RUE DES GLORANTES', 'CHEZ MME TRUVELIN', '14400',
                                       'PLOVENTIN', '14047']


def test_allocataire_address_of_the_10_06_2026_file_reads_numin():
    df = pd.DataFrame([_address_lines(NUMIN='14047')])

    result = lib.allocataire_address(df, lib.CNAF_COLUMN_MAPPING_10_06_2026)

    assert result['adresse_allocataire-code_insee'].tolist() == ['14047']
    assert result['adresse_allocataire-commune'].tolist() == ['PLOVENTIN']


def test_normalize_full_name_spacing_collapses_repeated_whitespace():
    df = pd.DataFrame({'NOMCOMPLET': ['DUPONT   Jean', 'MARTIN Marie']})

    result = lib.normalize_full_name_spacing(df)

    assert result['NOMCOMPLET'].tolist() == ['DUPONT Jean', 'MARTIN Marie']


def test_map_cnaf_columns_renames_to_psp_schema():
    df = pd.DataFrame({
        'MATRICULE': ['123'],
        'CODORG': ['456'],
        'ORIGINESELECTION': ['ARS'],
        'NOMENF': ['DUPONT'],
        'UNKNOWN_COLUMN': ['kept as is'],
    })

    result = lib.map_cnaf_columns(df)

    assert 'allocataire-matricule' in result.columns
    assert 'allocataire-code_organisme' in result.columns
    assert 'situation_origine' in result.columns
    assert 'nom' in result.columns
    assert 'MATRICULE' not in result.columns
    # a column outside the mapping is left untouched
    assert 'UNKNOWN_COLUMN' in result.columns


def test_build_allocataire_address_fields_concatenates_raw_lines():
    df = pd.DataFrame({
        'ADRLIG1DESTDOS': ['CHEZ MME X', ''],
        'ADRLIG2DESTDOS': ['BAT A', ''],
        'ADRLIG3DESTDOS': ['12 RUE', 'RESIDENCE'],
        'ADRLIG4DESTDOS': ['DES FLEURS', ''],
    })

    result = lib.build_allocataire_address_fields(df)

    assert result['adresse_allocataire-cplt_adresse'].tolist() == ['CHEZ MME X BAT A', '']
    # a trailing empty line must not leave a dangling space
    assert result['adresse_allocataire-voie'].tolist() == ['12 RUE DES FLEURS', 'RESIDENCE']


def test_set_organisme_and_situation_maps_cnaf_origin():
    df = pd.DataFrame({'situation_origine': ['ARS', 'AAH', 'AEEH', 'UNKNOWN']})

    result = lib.set_organisme_and_situation(df)

    assert result['organisme'].tolist() == ['CAF'] * 4
    assert result['situation'].tolist()[:3] == ['jeune', 'AAH', 'AEEH']
    assert pd.isna(result['situation'].iloc[3])


def test_drop_raw_columns():
    df = pd.DataFrame({column: ['x'] for column in lib.RAW_COLUMNS_TO_DROP})
    df['nom'] = ['DUPONT']

    result = lib.drop_raw_columns(df)

    assert result.columns.tolist() == ['nom']


def test_read_raw_cnaf_csv_10_06_2026_format(tmp_path):
    # No PASSPORT row, and a header repeating 'presta' (once per AEEH/ARS block)
    csv_file = tmp_path / "cnaf_10_06_2026.csv"
    columns = lib.CNAF_RAW_COLUMNS_10_06_2026
    header = ';'.join(column.removesuffix('_aeeh').removesuffix('_ars') for column in columns)
    values = {column: '' for column in columns} | {'NUMIN': '14047', 'DRT': 'AEEH'}
    csv_file.write_text(f"{header}\r\n{';'.join(values[column] for column in columns)}\r\n", newline='')

    result = lib.read_raw_cnaf_csv(str(csv_file), columns=columns, skiprows=1)

    assert list(result.columns) == columns
    assert result['NUMIN'].tolist() == ['14047']
    assert result['DRT'].tolist() == ['AEEH']


def test_map_cnaf_columns_10_06_2026():
    df = pd.DataFrame({'matricul': ['123'], 'DRT': ['ARS'], 'NUMIN': ['14047'], 'nomenf': ['DUPONT']})

    result = lib.map_cnaf_columns(df, lib.CNAF_COLUMN_MAPPING_10_06_2026)

    assert result.columns.tolist() == [
        'allocataire-matricule', 'situation_origine', 'adresse_allocataire-code_insee', 'nom']


def test_drop_raw_columns_10_06_2026():
    df = pd.DataFrame({column: ['x'] for column in lib.RAW_COLUMNS_TO_DROP_10_06_2026})
    df['nom'] = ['DUPONT']

    result = lib.drop_raw_columns(df, lib.RAW_COLUMNS_TO_DROP_10_06_2026)

    assert result.columns.tolist() == ['nom']
