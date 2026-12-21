"""Unit tests for cnous_pipeline_december_2026: the 38-column export and who gets a code.

The cleaning itself is tested in ../test_clean_cnous_lib.py, the matching SQL in
../../franceconnect/test_match_beneficiaires.py, the whole run in
test_run_cnous_december_2026.py.

All data are invented syllable by syllable so no fixture can collide with a real beneficiary.

Run from data/: source .venv/bin/activate && pytest 2026/partners/cnous/2026-12-21-cnous
"""

import json

import pandas as pd
import pytest

import cnous_pipeline_december_2026 as pipeline

COG_PAYS_CSV = pipeline.PARTNERS_DIR / 'v_pays_territoire_2026.csv'

BOURSIER = {
    'INE': '999990001ZZ',
    'Nom de naissance': 'Vornidél',
    'Prénom': 'Kalisse',
    'Date de naissance': '14/05/2003',
    'Lieu de naissance': 'Morbélac',
    'Civilité': 'MME',
    'Email': 'Kalisse.Vornidel@example.org',
    'Statut du boursier': 'Actif',
    'Boursier': 'Oui',
    'Radiation': 'N',
    'Code postal lieu de résidence': '1600',
    'Code COG lieu de résidence': '1427',
    'Code COG lieu naissance': '54395',
    'Lieu de résidence': 'Vardèle-les-Morbin',
}

OTHER = {
    'INE': '999990002YY',
    'Nom de naissance': 'TRAMBOZI',
    'Prénom': 'Ultan',
    'Date de naissance': '02/11/2001',
    'Civilité': 'M',
    'Email': 'ultan.trambozi@example.org',
    'Radiation': 'N',
}


def write_export(path, *rows, header=pipeline.EXPORT_COLUMNS, encoding='iso-8859-1'):
    lines = [header, *([row.get(column, '') for column in header] for row in rows)]
    path.write_bytes('\n'.join(';'.join(line) for line in lines).encode(encoding))
    return path


def read(path) -> pd.DataFrame:
    return pd.read_csv(path, sep=';', dtype=str, keep_default_na=False)


def run_clean(tmp_path, *rows):
    paths = {name: tmp_path / f'{name}.csv' for name in ('clean', 'candidates', 'rejects')}
    stats = pipeline.clean(write_export(tmp_path / 'export.csv', *rows), COG_PAYS_CSV,
                           paths['clean'], paths['candidates'], paths['rejects'])
    return stats, *(read(path) for path in paths.values())


# --- Reading the export -----------------------------------------------------------

def test_export_has_38_columns():
    assert len(pipeline.EXPORT_COLUMNS) == len(set(pipeline.EXPORT_COLUMNS)) == 38


def test_read_export_decodes_iso_8859_1_by_column_name(tmp_path):
    shuffled = pipeline.EXPORT_COLUMNS[::-1]
    export = pipeline.read_export(write_export(tmp_path / 'e.csv', BOURSIER, header=shuffled))

    assert export.loc[2, 'Nom de naissance'] == 'Vornidél'
    assert export.loc[2, 'Lieu de résidence'] == 'Vardèle-les-Morbin'
    assert pd.isna(export.loc[2, "Nom d'usage"])


def test_read_export_keeps_a_boursier_named_na(tmp_path):
    export = pipeline.read_export(
        write_export(tmp_path / 'e.csv', BOURSIER | {'Nom de naissance': 'NA'}))

    assert export.loc[2, 'Nom de naissance'] == 'NA'


def test_read_export_refuses_another_header(tmp_path):
    header = ['Courriel' if name == 'Email' else name for name in pipeline.EXPORT_COLUMNS]

    with pytest.raises(pipeline.ExportError, match=r"manquantes : \['Email'\].*en trop : \['Courriel'\]"):
        pipeline.read_export(write_export(tmp_path / 'e.csv', header=header))


def test_read_export_refuses_a_utf_8_file(tmp_path):
    with pytest.raises(pipeline.ExportError, match='en-tête inattendu'):
        pipeline.read_export(write_export(tmp_path / 'e.csv', BOURSIER, encoding='utf-8'))


def test_read_export_refuses_a_shifted_row(tmp_path):
    path = write_export(tmp_path / 'e.csv', BOURSIER, OTHER | {'Commentaire': 'un;de trop'})

    with pytest.raises(pipeline.ExportError, match=r'1 ligne\(s\).*\[3\]'):
        pipeline.read_export(path)


# --- Mapping ----------------------------------------------------------------------

@pytest.mark.parametrize('civilite, genre', [
    ('M', 'M'), ('M.', 'M'), ('Mr', 'M'), ('Monsieur', 'M'),
    ('MME', 'F'), ('Mme', 'F'), ('Mlle', 'F'), ('Madame', 'F'),
])
def test_parse_genre(civilite, genre):
    assert pipeline.parse_genre(pd.Series([civilite], name='Civilité')).tolist() == [genre]


def test_an_unknown_civilite_stops_the_run(tmp_path):
    with pytest.raises(pipeline.ExportError, match=r"Civilité.*'Dr' \(ligne 3\)"):
        run_clean(tmp_path, BOURSIER, OTHER | {'Civilité': 'Dr'})


@pytest.mark.parametrize('birthdate', ['2003-05-14', '31/02/2003', '14/05/03'])
def test_an_unreadable_birthdate_stops_the_run(tmp_path, birthdate):
    with pytest.raises(pipeline.ExportError, match='Date de naissance.*JJ/MM/AAAA attendu.*ligne 2'):
        run_clean(tmp_path, BOURSIER | {'Date de naissance': birthdate})


@pytest.mark.parametrize('prenom, expected', [
    ('Kalisse', 'Kalisse'), ('Kalisse Maud', 'Kalisse'), ('Kalisse, Maud', 'Kalisse'),
    ('Kalisse\xa0Maud', 'Kalisse'), ('Kalisse-Maud Orsika', 'Kalisse-Maud'),
])
def test_first_prenom(prenom, expected):
    assert pipeline.first_prenom(pd.Series([prenom])).tolist() == [expected]


# --- clean ------------------------------------------------------------------------

def test_clean_writes_a_boursier_as_the_cnous_notebook_does(tmp_path):
    _, cleaned, candidates, rejects = run_clean(tmp_path, BOURSIER | {"Nom d'usage": 'Drabelune'})

    row = cleaned.iloc[0]
    assert (row['nom'], row['prenom'], row['genre']) == ('VORNIDEL', 'KALISSE', 'F')
    assert row['date_naissance'] == '2003-05-14 04:00:00'
    assert (row['organisme'], row['situation']) == ('cnous', 'boursier')
    assert json.loads(row['allocataire']) == {
        'qualite': 'Mme', 'matricule': '999990001ZZ', 'nom': 'VORNIDEL', 'prenom': 'KALISSE',
        'courriel': 'kalisse.vornidel@example.org', 'date_naissance': '14/05/2003',
        'code_insee_commune_naissance': '54395', 'commune_naissance': 'MORBÉLAC',
        'code_iso_pays_naissance': 'FR', 'pays_naissance': 'FRANCE',
    }
    assert json.loads(row['adresse_allocataire']) == {
        'code_postal': '01600', 'commune': 'VARDELE-LES-MORBIN', 'code_insee': '01427'}

    candidate = candidates.iloc[0]
    assert list(candidates.columns) == pipeline.fc.MATCH_COLUMNS
    assert candidate['eligibility_result_id'] == row['eligibility_result_id']
    assert (candidate['situation'], candidate['ine']) == ('boursier', '999990001ZZ')
    assert (candidate['beneficiaire_nom'], candidate['beneficiaire_nom_usage']) == ('VORNIDEL', 'Drabelune')
    assert candidate['beneficiaire_date_naissance'] == '2003-05-14'
    assert rejects.empty


def test_clean_reads_a_birth_abroad_off_the_cog_code(tmp_path):
    stats, cleaned, _, _ = run_clean(tmp_path, BOURSIER | {
        'Lieu de naissance': '', 'Libellé lieu de naissance (étranger)': 'Zirmoula',
        'Code COG lieu naissance': '99350'})

    allocataire = json.loads(cleaned.loc[0, 'allocataire'])
    assert allocataire['commune_naissance'] == 'ZIRMOULA'
    assert allocataire['code_iso_pays_naissance'] == 'MA'
    assert stats['retenus_nes_a_l_etranger_mis_en_france'] == 0


def test_clean_keeps_every_bourse_status_and_reports_them(tmp_path):
    stats, cleaned, _, _ = run_clean(
        tmp_path, BOURSIER,
        OTHER | {'Boursier': 'Non', 'Statut du boursier': 'Suspendu', 'Date de radiation': '01/10/2026'})

    assert len(cleaned) == 2
    assert stats['« Boursier »'] in ('Oui=1, Non=1', 'Non=1, Oui=1')
    assert stats['« Radiation »'] == 'N=2'
    assert stats['retenus_avec_date_de_radiation'] == 1


@pytest.mark.parametrize('radiation', ['O', 'Non', ''])
def test_clean_only_keeps_radiation_n(tmp_path, radiation):
    # What a dropped row holds elsewhere cannot stop the run.
    _, cleaned, candidates, rejects = run_clean(
        tmp_path, BOURSIER, OTHER | {'Radiation': radiation, 'Civilité': 'Dr'})

    assert cleaned['nom'].tolist() == candidates['beneficiaire_nom'].tolist() == ['VORNIDEL']
    assert rejects[['ligne', 'motif', 'Radiation']].values.tolist() == [
        ['3', 'radiation-autre-que-N', radiation]]


def test_clean_stops_when_no_radiation_is_n(tmp_path):
    with pytest.raises(pipeline.ExportError, match=r"« Radiation » = N, valeurs lues : \{'Non': 2\}"):
        run_clean(tmp_path, BOURSIER | {'Radiation': 'Non'}, OTHER | {'Radiation': 'Non'})


def test_clean_drops_a_boursier_without_a_birthdate(tmp_path):
    _, cleaned, _, rejects = run_clean(tmp_path, BOURSIER, OTHER | {'Date de naissance': ''})

    assert cleaned['nom'].tolist() == ['VORNIDEL']
    assert rejects[['ligne', 'motif']].values.tolist() == [['3', 'champ vide : Date de naissance']]


def test_clean_keeps_boursiers_born_up_to_the_end_of_2010(tmp_path):
    _, cleaned, _, rejects = run_clean(
        tmp_path, BOURSIER | {'Date de naissance': '31/12/2010'},
        OTHER | {'Date de naissance': '01/01/2011'})

    assert cleaned['nom'].tolist() == ['VORNIDEL']
    assert rejects[['ligne', 'motif']].values.tolist() == [['3', 'ne-apres-le-31-12-2010']]


def test_clean_delivers_the_first_prenom_only(tmp_path):
    stats, cleaned, candidates, _ = run_clean(
        tmp_path, BOURSIER | {'Prénom': 'Kalisse Maud', 'Deuxième prénom': 'Maud'}, OTHER)

    assert cleaned['prenom'].tolist() == candidates['beneficiaire_prenom'].tolist() == ['KALISSE', 'ULTAN']
    assert json.loads(cleaned.loc[0, 'allocataire'])['prenom'] == 'KALISSE'
    assert stats['retenus_reduits_au_premier_prenom'] == 1


@pytest.mark.parametrize('email', ['', '   '])
def test_clean_keeps_boursiers_without_an_email(tmp_path, email):
    stats, cleaned, candidates, rejects = run_clean(
        tmp_path, BOURSIER | {'Email': email}, OTHER | {'Email': email})

    assert cleaned['nom'].tolist() == candidates['beneficiaire_nom'].tolist() == ['VORNIDEL', 'TRAMBOZI']
    assert 'courriel' not in json.loads(cleaned.loc[0, 'allocataire'])
    assert rejects.empty
    assert (stats['retenus_sans_email'], stats['retenus_email_sans_arobase']) == (2, 0)


def test_clean_keeps_the_row_with_an_email_when_the_boursier_has_two(tmp_path):
    _, cleaned, _, rejects = run_clean(tmp_path, BOURSIER | {'Email': ''}, OTHER, BOURSIER)

    assert cleaned['allocataire-courriel'].tolist() == [
        'ultan.trambozi@example.org', 'kalisse.vornidel@example.org']
    assert rejects[['ligne', 'motif']].values.tolist() == [['2', 'doublon-ine']]


def test_clean_names_why_each_row_was_dropped(tmp_path):
    stats, cleaned, _, rejects = run_clean(
        tmp_path, BOURSIER,
        OTHER | {'Nom de naissance': '', 'Civilité': ''},
        OTHER | {'Date de naissance': '31/12/1997'},
        OTHER | {'INE': BOURSIER['INE']},
        OTHER | {'Email': BOURSIER['Email'].upper()},
        BOURSIER | {'INE': '999990003XX', 'Email': 'autre@example.org', 'Nom de naissance': 'VORNIDEL'})

    assert len(cleaned) == 1
    assert rejects[['ligne', 'motif']].values.tolist() == [
        ['3', 'champ vide : Nom de naissance, Civilité'], ['4', 'hors-fenetre'],
        ['5', 'doublon-ine'], ['6', 'doublon-courriel'], ['7', 'doublon-identite']]
    assert (stats['lignes_lues'], stats['retenus']) == (6, 1)


def test_clean_leaves_boursiers_without_an_ine_apart(tmp_path):
    _, cleaned, _, _ = run_clean(tmp_path, BOURSIER | {'INE': ''}, OTHER | {'INE': ''})

    assert len(cleaned) == 2


def test_clean_stops_when_nobody_is_left(tmp_path):
    with pytest.raises(pipeline.ExportError, match='aucune ligne exploitable sur 1'):
        run_clean(tmp_path, BOURSIER | {'Date de naissance': '01/01/2011'})


# --- codes ------------------------------------------------------------------------

LAMP_COLUMNS = ['id_psp', 'nom', 'prenom', 'date_naissance', 'genre', 'organisme',
                'allocataire_matricule', 'allocataire_courriel']

SOMEONE_ELSE = ['26-DDDD-DDDD', 'QUERVANO', 'Zolie', '1999-07-08 04:00:00', 'F', 'cnous',
                '999990009WW', 'zolie.quervano@example.org']


@pytest.fixture
def run_codes(tmp_path, monkeypatch):
    """draw_codes over BOURSIER and OTHER, given the SQL's answer for each INE."""
    monkeypatch.setenv('PASS_SPORT_IS_CLOSED', 'no')
    _, cleaned, _, _ = run_clean(tmp_path, BOURSIER, OTHER)
    id_by_ine = dict(zip(cleaned['allocataire-matricule'], cleaned['eligibility_result_id']))
    existing_codes = tmp_path / 'existing.csv'
    existing_codes.write_text('code\n26-AAAA-AAAA\n')

    def write(name, columns, rows):
        path = tmp_path / f'{name}.csv'
        pd.DataFrame(rows, columns=columns).to_csv(path, sep=';', index=False)
        return path

    def run(matched=None, inconclusive=(), lamp=(), unmatched=None):
        matched = matched or {}
        if unmatched is None:
            unmatched = [ine for ine in id_by_ine if ine not in matched]
        outputs = [tmp_path / f'{name}.csv' for name in ('coded', 'known', 'to-review')]
        stats = pipeline.draw_codes(
            tmp_path / 'clean.csv', write('lamp', LAMP_COLUMNS, [SOMEONE_ELSE, *lamp]),
            write('matched', ['eligibility_result_id', 'id_psp'],
                  [(id_by_ine[ine], code) for ine, code in matched.items()]),
            write('unmatched', ['eligibility_result_id'], [id_by_ine[ine] for ine in unmatched]),
            write('inconclusive', ['eligibility_result_id'], [id_by_ine[ine] for ine in inconclusive]),
            existing_codes, *outputs)
        return stats, *(read(path) for path in outputs), read(existing_codes)['code'].tolist()

    return run


def test_codes_draws_one_new_code_per_unknown_boursier(run_codes):
    stats, coded, known, to_review, tracked = run_codes()

    assert list(coded.columns) == pipeline.cnous.CNOUS_OUTPUT_COLUMNS
    assert coded['id_psp'].str.fullmatch(r'26-[A-Z]{4}-[A-Z]{4}').all()
    assert sorted(tracked) == sorted(['26-AAAA-AAAA', *coded['id_psp']])
    assert coded['exercice_id'].tolist() == ['5', '5']
    assert known.empty and to_review.empty
    assert (stats['codes_generes'], stats['codes_sans_email']) == (2, 0)


def test_codes_sets_aside_who_the_sql_matched(run_codes):
    _, coded, known, _, _ = run_codes(matched={'999990001ZZ': '26-BBBB-BBBB'})

    assert coded['nom'].tolist() == ['TRAMBOZI']
    assert known[['motif', 'id_psp_existant', 'nom']].values.tolist() == [
        ['match_beneficiaires', '26-BBBB-BBBB', 'VORNIDEL']]


def test_codes_never_codes_an_inconclusive_boursier(run_codes):
    stats, coded, known, to_review, _ = run_codes(inconclusive=['999990001ZZ'])

    assert coded['nom'].tolist() == ['TRAMBOZI']
    assert known.empty
    assert to_review['nom'].tolist() == ['VORNIDEL']
    assert stats['a_verifier'] == 1


@pytest.mark.parametrize('motif, lamp_row', [
    ('identite', ['26-CCCC-CCCC', 'Vornidel', 'Kalisse', '2003-05-14 04:00:00', 'F', 'cnous', '999999999AA', '']),
    ('identite', ['26-CCCC-CCCC', 'VORNIDEL', 'KALISSE MAUD', '2003-05-14 04:00:00', 'F', 'cnous',
                  '999999999AA', '']),
    ('courriel', ['26-CCCC-CCCC', 'AUTRE', 'NOM', '2000-01-01 04:00:00', 'F', 'cnous', '',
                  'kalisse.vornidel@example.org']),
])
def test_codes_sets_aside_who_the_sql_missed(run_codes, motif, lamp_row):
    _, coded, known, _, _ = run_codes(lamp=[lamp_row])

    assert coded['nom'].tolist() == ['TRAMBOZI']
    assert known[['motif', 'id_psp_existant', 'nom']].values.tolist() == [
        [motif, '26-CCCC-CCCC', 'VORNIDEL']]


def test_codes_writes_an_empty_file_when_everyone_is_known(run_codes):
    stats, coded, known, _, tracked = run_codes(
        matched={'999990001ZZ': '26-BBBB-BBBB', '999990002YY': '26-CCCC-CCCC'})

    assert coded.empty and len(known) == 2
    assert tracked == ['26-AAAA-AAAA']
    assert stats['codes_generes'] == 0


def test_codes_refuses_sql_outputs_of_another_file(run_codes):
    with pytest.raises(AssertionError, match='ne couvrent pas'):
        run_codes(unmatched=['999990001ZZ'])


# --- CLI --------------------------------------------------------------------------

def test_a_relative_path_is_refused(tmp_path, capsys):
    with pytest.raises(SystemExit):
        pipeline.main(['clean', '--input', 'export.csv', '--cog-pays', str(COG_PAYS_CSV),
                       '--output', str(tmp_path / 'o.csv'), '--match-out', str(tmp_path / 'm.csv'),
                       '--rejects-out', str(tmp_path / 'r.csv')])

    assert 'chemin absolu attendu : export.csv' in capsys.readouterr().err
