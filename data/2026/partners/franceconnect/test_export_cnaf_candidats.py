"""Integration tests for lamp01/load_cnaf_fichiers_bruts.sql and export_cnaf_candidats.sql.

Same throwaway lamp01 container as test_match_beneficiaires.py (conftest.pg); docker missing
or down skips the module.

Run from data/ : source .venv/bin/activate && pytest 2026/partners/franceconnect/test_export_cnaf_candidats.py
"""

import csv
import io
import subprocess
import uuid
from pathlib import Path

import pytest

import cnaf_enrichment_lib  # also puts the cnaf folder on sys.path
import cnaf_inscrits_lib as inscrits
from test_match_beneficiaires import executer_sql, ligne_base, _lit

FC_DIR = Path(__file__).resolve().parent
LAMP01_DIR = FC_DIR.parents[3] / 'lamp01'

TABLE_COLUMNS = list(inscrits.CNAF_TABLE_COLUMNS.values())
PSP_COLUMNS = cnaf_enrichment_lib.CNAF_EXPORT_INPUT_COLUMNS


def ligne_cnaf(**overrides) -> dict:
    row = dict.fromkeys(TABLE_COLUMNS, '') | {
        'fichier': '1', 'origine_selection': 'ARS', 'allocataire_matricule': '9990001',
        'allocataire_code_organisme': '143', 'allocataire_courriel': 'traspeline@exemple.test',
        'allocataire_nom': 'VORTAPIX',
        'allocataire_prenom': 'TRASPELINE', 'nom': 'VORTAPIX', 'prenom': 'QUORVANE',
        'date_naissance': '2012-02-03', 'genre': 'M', 'adresse_code_postal': '14400',
    }
    return row | overrides


def non_apparie(eligibility_result_id='r1', **overrides) -> dict:
    row = {'eligibility_result_id': eligibility_result_id, 'nom': 'VORTAPIX',
           'prenom': 'QUORVANE', 'date_naissance': '2012-02-03', 'genre': 'M',
           'organisme': 'CAF', 'situation': 'jeune', 'allocataire': '{}',
           'adresse_allocataire': '{}'}
    return row | overrides


def _csv(rows, columns, quoting=csv.QUOTE_MINIMAL) -> str:
    tampon = io.StringIO()
    plume = csv.DictWriter(tampon, fieldnames=columns, delimiter=';', quoting=quoting)
    plume.writeheader()
    plume.writerows(rows)
    return tampon.getvalue()


def _dossier(pg) -> str:
    dossier = f'/tmp/cnaf-{uuid.uuid4().hex[:8]}'
    subprocess.run(['docker', 'exec', pg, 'mkdir', '-p', f'{dossier}/db-init'], check=True)
    return dossier


def _copier(pg, contenu: str, chemin: str) -> None:
    subprocess.run(['docker', 'exec', '-i', pg, 'sh', '-c', f'cat > {chemin}'],
                   input=contenu, text=True, check=True)


def charger(pg, rows, entree=None) -> subprocess.CompletedProcess:
    """Run load_cnaf_fichiers_bruts.sql as the README says, the CSV (or entree) on its stdin."""
    dossier = _dossier(pg)
    _copier(pg, (LAMP01_DIR / 'load_cnaf_fichiers_bruts.sql').read_text(),
            f'{dossier}/load_cnaf_fichiers_bruts.sql')
    _copier(pg, (LAMP01_DIR / 'db-init' / '02-cnaf-fichiers-bruts.sql').read_text(),
            f'{dossier}/db-init/02-cnaf-fichiers-bruts.sql')
    return subprocess.run(
        ['docker', 'exec', '-i', pg, 'psql', '-U', 'u_passsport', '-d', 'passsport', '-1',
         '-v', 'ON_ERROR_STOP=1', '-q', '-A', '-t', '-f', f'{dossier}/load_cnaf_fichiers_bruts.sql'],
        input=_csv(rows, TABLE_COLUMNS) if entree is None else entree,
        capture_output=True, text=True)


def exporter(pg, cnaf=(), non_apparies=(), base=()) -> list[dict]:
    """Seed the tables, run export_cnaf_candidats.sql from its run folder, return its rows."""
    graine = ['truncate table public.cnaf_fichiers_bruts, public.beneficiaire_cnaf_extra_field,'
              ' public.beneficiaires;']
    for row in base:
        graine.append('insert into public.beneficiaires ({}) values ({});'.format(
            ', '.join(row), ', '.join(_lit(v) for v in row.values())))
    semis = executer_sql(pg, '\n'.join(graine))
    assert semis.returncode == 0, semis.stderr
    if cnaf:
        chargement = charger(pg, cnaf)
        assert chargement.returncode == 0, chargement.stderr

    dossier = _dossier(pg)
    _copier(pg, _csv(non_apparies, PSP_COLUMNS, csv.QUOTE_ALL), f'{dossier}/fc_2026_non_apparies.csv')
    _copier(pg, (FC_DIR / 'export_cnaf_candidats.sql').read_text(),
            f'{dossier}/export_cnaf_candidats.sql')
    passage = subprocess.run(
        ['docker', 'exec', '-w', dossier, pg, 'psql', '-U', 'u_passsport', '-d', 'passsport',
         '-v', 'ON_ERROR_STOP=1', '-v', 'out=fc_2026_cnaf_candidats.csv', '-q', '-A', '-t',
         '-f', 'export_cnaf_candidats.sql'],
        capture_output=True, text=True)
    if passage.returncode != 0:
        raise RuntimeError(passage.stderr)
    contenu = subprocess.run(['docker', 'exec', pg, 'cat', f'{dossier}/fc_2026_cnaf_candidats.csv'],
                             capture_output=True, text=True, check=True).stdout
    return list(csv.DictReader(io.StringIO(contenu), delimiter=';'))


def test_psp_columns_are_those_clean_writes(tmp_path):
    import fc_pipeline
    from test_fc_pipeline import export_row, write_export

    fc_pipeline.clean(write_export(tmp_path, [export_row()]), tmp_path / 'clean.csv')

    assert (tmp_path / 'clean.csv').read_text().splitlines()[0].replace('"', '').split(';') == PSP_COLUMNS


def test_load_replaces_the_previous_rows_and_counts_them_by_file(pg):
    charger(pg, [ligne_cnaf()] * 3)
    chargement = charger(pg, [ligne_cnaf(), ligne_cnaf(fichier='2', origine_selection='AEEH')])

    assert chargement.returncode == 0, chargement.stderr
    assert chargement.stdout.splitlines()[:2] == ['1|ARS|1', '2|AEEH|1']
    assert chargement.stdout.splitlines()[2].startswith('taille|')


def test_load_stores_an_empty_value_as_null(pg):
    charger(pg, [ligne_cnaf(adresse_voie='', allocataire_date_naissance='1984-07-14')])

    resultat = executer_sql(pg, "select count(*) from public.cnaf_fichiers_bruts"
                                " where adresse_voie is null and adresse_commune is null"
                                " and allocataire_date_naissance = '1984-07-14';")

    assert resultat.returncode == 0, resultat.stderr
    assert resultat.stdout.split()[-3] == '1'


@pytest.mark.parametrize('entree', [None, ''], ids=['en-tete_seul', 'rien'])
def test_load_without_rows_fails_and_keeps_the_previous_rows(pg, entree):
    charger(pg, [ligne_cnaf()])

    chargement = charger(pg, [], entree)
    resultat = executer_sql(pg, 'select count(*) from public.cnaf_fichiers_bruts;')

    assert chargement.returncode != 0
    assert resultat.stdout.split()[-3] == '1'


def test_export_keeps_the_rows_born_on_a_caf_candidate_birthdate(pg):
    rows = exporter(
        pg,
        cnaf=[ligne_cnaf(), ligne_cnaf(prenom='BRELINOX', allocataire_matricule='9990002'),
              ligne_cnaf(date_naissance='2013-05-06'), ligne_cnaf(date_naissance='2010-01-01')],
        non_apparies=[non_apparie('r1'),
                      non_apparie('r2', organisme='MSA', date_naissance='2013-05-06'),
                      non_apparie('r3', situation='boursier', date_naissance='2010-01-01')])

    assert list(rows[0]) == TABLE_COLUMNS + ['deja_en_base', 'id_psp_en_base']
    assert rows[0]['allocataire_courriel'] == 'traspeline@exemple.test'
    # the homonym comes along: the verdict must see it
    assert sorted(row['allocataire_matricule'] for row in rows) == ['9990001', '9990002']
    assert {row['date_naissance'] for row in rows} == {'2012-02-03'}


def test_child_already_coded_under_the_unpadded_matricule_is_flagged(pg):
    rows = exporter(
        pg,
        cnaf=[ligne_cnaf(allocataire_matricule='0099883'),
              ligne_cnaf(allocataire_matricule='0099883', prenom='BRELINOX')],
        non_apparies=[non_apparie()],
        base=[ligne_base(nom='VORTAPIX', prenom='QUORVANE', date_naissance='2012-02-03 04:00:00',
                         allocataire_matricule='99883', genre='M', id_psp='PSP-2',
                         created_at='2026-10-02'),
              ligne_base(nom='VORTAPIX', prenom='QUORVANE', date_naissance='2012-02-03 04:00:00',
                         allocataire_matricule='0099883', genre='M', id_psp='PSP-1',
                         created_at='2026-09-01')])

    assert {row['prenom']: (row['deja_en_base'], row['id_psp_en_base']) for row in rows} == {
        'QUORVANE': ('t', 'PSP-1|PSP-2'), 'BRELINOX': ('f', '')}


def test_empty_table_fails_the_run(pg):
    with pytest.raises(RuntimeError, match='cnaf_fichiers_bruts est vide'):
        exporter(pg, non_apparies=[non_apparie()])


def test_diagnostic_codes_sql_reads_the_listed_codes(pg):
    import diagnostic_cnaf_faux_positifs as diag

    semis = executer_sql(pg, '\n'.join([
        'truncate table public.beneficiaire_cnaf_extra_field, public.beneficiaires;',
        *("insert into public.beneficiaires ({}) values ({});".format(
            ', '.join(row), ', '.join(_lit(v) for v in row.values())) for row in [
            ligne_base(id_psp='PSP-1', nom='VORTAPIX', prenom='QUORVANE',
                       date_naissance='2012-02-03 04:00:00', created_at='2026-09-01 10:00:00+02'),
            ligne_base(id_psp='PSP-2', nom='TALMORIX')]),
    ]))
    assert semis.returncode == 0, semis.stderr
    dossier = _dossier(pg)
    _copier(pg, 'id_psp\nPSP-1\nPSP-9\n', f'{dossier}/codes.csv')

    passage = subprocess.run(
        ['docker', 'exec', '-i', '-w', dossier, pg, 'psql', '-U', 'u_passsport', '-d', 'passsport',
         '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-v', 'out=codes_beneficiaires.csv', '-f', '-'],
        input=diag.CODES_SQL, capture_output=True, text=True)
    assert passage.returncode == 0, passage.stderr
    contenu = subprocess.run(['docker', 'exec', pg, 'cat', f'{dossier}/codes_beneficiaires.csv'],
                             capture_output=True, text=True, check=True).stdout

    assert list(csv.DictReader(io.StringIO(contenu), delimiter=';')) == [
        {'id_psp': 'PSP-1', 'nom': 'VORTAPIX', 'prenom': 'QUORVANE', 'date_naissance': '2012-02-03',
         'created_at_utc': '2026-09-01T08:00:00'}]
