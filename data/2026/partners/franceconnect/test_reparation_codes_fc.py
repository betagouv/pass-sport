"""Integration tests of the origine marker and of the repair of the codes already minted:
lamp01/inject_csv.sh on a cron CSV carrying the marker, export_codes_fabriques.sql on a
minimal worker schema, reparation_codes_fc_lamp01.sql on the lamp01 schema,
reparation_codes_fc_lca.sql on the frozen production DDL, and the whole chain from the worker
export to lamp01 through export_cnaf_candidats.sql.

Same throwaway container as the other SQL tests (conftest.pg); docker missing or down skips the
module. Without the production DDL, kept out of the repository (CI), the LCA tests are skipped.

Run from data/ : source .venv/bin/activate && pytest 2026/partners/franceconnect/test_reparation_codes_fc.py
"""

import csv
import io
import json
import os
import shutil
import subprocess
import uuid

import pandas as pd
import pytest

import fc_pipeline as pipeline
from test_fc_pipeline import _code_fabrique
from test_match_beneficiaires import _lit
from test_reparation_adresse_qf import FC_DIR, LCA_DDL, _base, _copier, _dossier, _ok, psql

WORKER_DDL = """
create table eligibility_results (
  id uuid primary key,
  job_id text,
  source text not null,
  created_at timestamptz not null default now(),
  allocataire_fc_sub text,
  allocataire_identite jsonb,
  enfant_identite jsonb,
  situation text,
  ine text,
  pass_sport_code text,
  verdict text not null
);
create table eligibility_history (
  id uuid primary key default gen_random_uuid(),
  job_id text,
  actor text not null,
  action text not null,
  status text not null,
  subject text,
  response_payload jsonb,
  created_at timestamptz not null default now()
);
"""

ADRESSE_CNAF = {'voie': '3 ALLEE DES TRUVELINES', 'code_postal': '14400',
                'commune': 'PLOVENTIN', 'code_insee': '14047'}
ADRESSE_QF = {'voie': '18 IMPASSE DES VORNELLES', 'code_postal': '61000', 'commune': 'MURSAVIN',
              'nom_adresse_postale': 'MADAME VORLINE TASMIRAK'}


@pytest.fixture(scope='module')
def worker(pg):
    return _base(pg, 'worker_reparation_codes', WORKER_DDL)


@pytest.fixture(scope='module')
def lca(pg):
    if not LCA_DDL.is_file():
        pytest.skip(f'production DDL is kept out of the repository: {LCA_DDL} missing')
    return _base(pg, 'lca_reparation_codes', LCA_DDL.read_text(encoding='utf-8'))


def _csv(lignes) -> str:
    """fc_2026_codes_fc.csv as matricules-cnaf-build writes it."""
    tampon = io.StringIO()
    plume = csv.writer(tampon, delimiter=';', quoting=csv.QUOTE_ALL)
    plume.writerow(pipeline.enrichment.REPAIR_COLUMNS)
    for id_psp, matricule, code_organisme, adresse in lignes:
        plume.writerow([id_psp, matricule, code_organisme,
                        json.dumps(adresse, ensure_ascii=False) if adresse else ''])
    return tampon.getvalue()


def reparer(pg, base, script, codes_csv, dry_run=False) -> list[int]:
    dossier = _dossier(pg)
    _copier(pg, codes_csv, f'{dossier}/{pipeline.CODES_FC_FILENAME}')
    _copier(pg, (FC_DIR / script).read_text(), f'{dossier}/{script}')
    sortie = _ok(psql(pg, base, fichier=script, dossier=dossier,
                      variables=['dry_run=1'] if dry_run else []))
    return [int(n) for n in sortie.strip().splitlines()[-1].split('|')]


# --- export_codes_fabriques.sql ---------------------------------------------------------

def _resultat(job, code, minute, action='psp.code_writeback'):
    """One coded 'enfant' row of the TASMIRAK household and its history row, at 10:<minute>."""
    rid = str(uuid.uuid4())
    identite = {'family_name': 'TASMIRAK', 'given_name': 'Vorline', 'birthdate': '1984-07-14',
                'gender': 'female'}
    enfant = {'family_name': 'TASMIRAK', 'given_name': 'Quessa', 'birthdate': '2015-06-01'}
    return rid, [
        f"insert into eligibility_results (id, job_id, source, allocataire_fc_sub, "
        f"allocataire_identite, enfant_identite, pass_sport_code, verdict) values "
        f"('{rid}', '{job}', 'enfant', 'sub-{job}', {_lit(json.dumps(identite))}, "
        f"{_lit(json.dumps(enfant))}, '{code}', 'eligible_confirmed');",
        f"insert into eligibility_history (job_id, actor, action, status, subject, response_payload, created_at) "
        f"values ('{job}', 'cron', '{action}', 'success', 'enfant', "
        f"{_lit(json.dumps({'eligibility_result_id': rid, 'pass_sport_code': code}))}, "
        f"'2026-12-01 10:{minute:02d}:00+00');",
    ]


def _qf(job, minute, fournisseur='CNAF', subject='self'):
    data = {'quotient_familial': {'valeur': 650, 'fournisseur': fournisseur},
            'allocataires': [], 'enfants': []}
    return (f"insert into eligibility_history (job_id, actor, action, status, subject, response_payload, created_at) "
            f"values ('{job}', 'api_particulier', 'dss.quotient_familial_identite', 'success', "
            f"'{subject}', {_lit(json.dumps({'data': data}))}, '2026-12-01 10:{minute:02d}:00+00');")


def exporter(pg, worker, graine) -> list[dict]:
    _ok(psql(pg, worker, 'truncate eligibility_results, eligibility_history;\n' + '\n'.join(graine)))
    dossier = _dossier(pg)
    _copier(pg, (FC_DIR / 'export_codes_fabriques.sql').read_text(),
            f'{dossier}/export_codes_fabriques.sql')
    sortie = _ok(psql(pg, worker, fichier='export_codes_fabriques.sql', dossier=dossier))
    return list(csv.DictReader(io.StringIO(sortie)))


def test_l_export_sort_les_codes_fabriques_avec_la_reponse_qf_d_avant_le_code(pg, worker):
    rid, fabrique = _resultat('job-1', '26-QVRT-ZMLK', 5)
    _, retrouve = _resultat('job-2', '26-BRNX-TPLW', 5, 'psp.code_match_base')
    lignes = exporter(pg, worker, [
        _qf('job-1', 1, 'CNAF'),
        _qf('job-1', 3, 'MSA', subject='enfant'),
        *fabrique,
        # after the code: not the answer it was minted on
        _qf('job-1', 7, 'MSA'),
        _qf('job-2', 1), *retrouve,
    ])

    assert [ligne['pass_sport_code'] for ligne in lignes] == ['26-QVRT-ZMLK']
    assert lignes[0]['eligibility_result_id'] == rid
    assert lignes[0]['qf_fournisseur'] == 'CNAF'
    assert lignes[0]['enfant_prenom'] == 'Quessa'


def test_l_export_a_les_colonnes_de_l_export_des_eligible_pending(pg, worker):
    """fc_pipeline.clean reads the one exactly as the other."""
    _, fabrique = _resultat('job-1', '26-QVRT-ZMLK', 5)
    lignes = exporter(pg, worker, [_qf('job-1', 1), *fabrique])

    dossier = _dossier(pg)
    _copier(pg, (FC_DIR / 'export_eligible_pending.sql').read_text(),
            f'{dossier}/export_eligible_pending.sql')
    _ok(psql(pg, worker, fichier='export_eligible_pending.sql', dossier=dossier,
             variables=[f'out={dossier}/pending.csv']))
    entete = subprocess.run(['docker', 'exec', pg, 'head', '-n', '1', f'{dossier}/pending.csv'],
                            capture_output=True, text=True, check=True).stdout

    assert list(lignes[0]) == next(csv.reader([entete])) + ['pass_sport_code']


# --- reparation_codes_fc_lamp01.sql -------------------------------------------------

LAMP_ADRESSE = ['voie', 'code_postal', 'commune', 'code_insee', 'cplt_adresse', 'nom_adresse_postale']


def _beneficiaire_lamp(id_psp, organisme='CAF', matricule=None, adresse=None) -> str:
    colonnes = {'id_psp': id_psp, 'nom': 'TASMIRAK', 'prenom': 'QUESSA', 'organisme': organisme,
                'allocataire_matricule': matricule} | {
        f'adresse_allocataire_{cle}': valeur for cle, valeur in (adresse or {}).items()}
    return 'insert into public.beneficiaires ({}) values ({});'.format(
        ', '.join(colonnes), ', '.join(_lit(v) for v in colonnes.values()))


def _ligne_lamp(pg, id_psp) -> dict:
    colonnes = ['allocataire_origine', 'allocataire_matricule', 'allocataire_code_organisme',
                *(f'adresse_allocataire_{cle}' for cle in LAMP_ADRESSE)]
    valeurs = _ok(psql(pg, 'passsport', f"select {', '.join(colonnes)}, updated_at is not null "
                                         f"from public.beneficiaires where id_psp = '{id_psp}';"
                       )).strip().split('|')
    ligne = {cle.removeprefix('allocataire_'): v for cle, v in zip(colonnes, valeurs) if v}
    return ligne | {'_updated': valeurs[-1] == 't'}


@pytest.fixture
def lamp(pg):
    _ok(psql(pg, 'passsport', '\n'.join([
        'truncate table public.beneficiaire_cnaf_extra_field, public.beneficiaires;',
        _beneficiaire_lamp('26-AAAA-UNIQ', adresse=ADRESSE_QF),
        _beneficiaire_lamp('26-BBBB-AUCU', adresse=ADRESSE_QF),
        _beneficiaire_lamp('26-CCCC-DEJA', matricule='1234567'),
        _beneficiaire_lamp('26-DDDD-CNOU', organisme='cnous', matricule='INE1234'),
        _beneficiaire_lamp('26-FFFF-FICH', matricule='7654321'),
    ])))
    return pg


CODES_FC = _csv([
    ('26-AAAA-UNIQ', '9990007', '143', ADRESSE_CNAF),
    ('26-BBBB-AUCU', '', '', None),
    ('26-CCCC-DEJA', '9990008', '143', ADRESSE_CNAF),
    ('26-DDDD-CNOU', '9990009', '143', ADRESSE_CNAF),
    ('26-EEEE-ABSE', '', '', None),
])

# lignes_csv, codes_trouves, origines_posees, matricules_poses, deja_renseignes, autre_caisse,
# id_psp_introuvables
COMPTES = [5, 4, 4, 1, 1, 1, 1]


def test_lamp01_pose_l_origine_et_complete_le_code_unique(lamp):
    assert reparer(lamp, 'passsport', 'reparation_codes_fc_lamp01.sql', CODES_FC) == COMPTES

    # the CNAF address replaces the QF one, nom_adresse_postale included
    assert _ligne_lamp(lamp, '26-AAAA-UNIQ') == {
        'origine': 'FC', 'matricule': '9990007', 'code_organisme': '143',
        **{f'adresse_allocataire_{cle}': valeur for cle, valeur in ADRESSE_CNAF.items()},
        '_updated': True}
    assert _ligne_lamp(lamp, '26-BBBB-AUCU') == {
        'origine': 'FC', **{f'adresse_allocataire_{cle}': v for cle, v in ADRESSE_QF.items()},
        '_updated': True}
    assert _ligne_lamp(lamp, '26-CCCC-DEJA') == {'origine': 'FC', 'matricule': '1234567',
                                                 '_updated': True}
    assert _ligne_lamp(lamp, '26-DDDD-CNOU') == {'origine': 'FC', 'matricule': 'INE1234',
                                                 '_updated': True}
    # a code from a partner file is left alone
    assert _ligne_lamp(lamp, '26-FFFF-FICH') == {'matricule': '7654321', '_updated': False}


def test_lamp01_rejoue_ne_change_plus_rien(lamp):
    reparer(lamp, 'passsport', 'reparation_codes_fc_lamp01.sql', CODES_FC)
    assert reparer(lamp, 'passsport', 'reparation_codes_fc_lamp01.sql', CODES_FC) == [
        5, 4, 0, 0, 2, 1, 1]


def test_lamp01_a_blanc_n_ecrit_rien(lamp):
    assert reparer(lamp, 'passsport', 'reparation_codes_fc_lamp01.sql', CODES_FC,
                   dry_run=True) == COMPTES
    assert _ligne_lamp(lamp, '26-AAAA-UNIQ')['_updated'] is False


def test_lamp01_cree_avant_la_colonne_origine_la_recoit(lamp):
    _ok(psql(lamp, 'passsport', 'alter table public.beneficiaires drop column allocataire_origine;'))
    try:
        assert reparer(lamp, 'passsport', 'reparation_codes_fc_lamp01.sql', CODES_FC) == COMPTES
    finally:
        _ok(psql(lamp, 'passsport',
                 (FC_DIR.parents[3] / 'lamp01' / 'db-init' / '03-allocataire-origine.sql').read_text()))


# --- reparation_codes_fc_lca.sql ----------------------------------------------------

def _ligne_lca(pg, lca, id_psp):
    ligne = _ok(psql(pg, lca, f"select allocataire, adresse_allocataire, updated_at is not null "
                              f"from public.beneficiaires where id_psp = '{id_psp}';")).strip()
    allocataire, adresse, mise_a_jour = ligne.split('|')
    return (json.loads(allocataire) if allocataire else None,
            json.loads(adresse) if adresse else None, mise_a_jour == 't')


ALLOCATAIRE_FC = {'qualite': 'Mme', 'nom': 'TASMIRAK', 'prenom': 'VORLINE'}


@pytest.fixture
def lca_seme(pg, lca):
    lignes = [
        ('26-AAAA-UNIQ', 'CAF', ALLOCATAIRE_FC, ADRESSE_QF),
        ('26-BBBB-AUCU', 'CAF', None, None),
        ('26-CCCC-DEJA', 'CAF', ALLOCATAIRE_FC | {'matricule': '1234567'}, None),
        ('26-DDDD-CNOU', 'cnous', ALLOCATAIRE_FC | {'matricule': 'INE1234'}, None),
        ('26-FFFF-FICH', 'CAF', ALLOCATAIRE_FC | {'matricule': '7654321'}, ADRESSE_CNAF),
    ]
    _ok(psql(pg, lca, 'truncate table public.beneficiaires;\n' + '\n'.join(
        f"insert into public.beneficiaires (id_psp, nom, organisme, allocataire, adresse_allocataire) "
        f"values ('{id_psp}', 'TASMIRAK', '{organisme}', "
        f"{_lit(json.dumps(allocataire) if allocataire else None)}, "
        f"{_lit(json.dumps(adresse) if adresse else None)});"
        for id_psp, organisme, allocataire, adresse in lignes)))
    return lca


def test_lca_pose_l_origine_et_complete_le_code_unique(pg, lca_seme):
    assert reparer(pg, lca_seme, 'reparation_codes_fc_lca.sql', CODES_FC) == COMPTES

    # merged: the allocataire's other keys are kept
    assert _ligne_lca(pg, lca_seme, '26-AAAA-UNIQ') == (
        ALLOCATAIRE_FC | {'origine': 'FC', 'matricule': '9990007', 'code_organisme': '143'},
        ADRESSE_CNAF, True)
    assert _ligne_lca(pg, lca_seme, '26-BBBB-AUCU') == ({'origine': 'FC'}, None, True)
    assert _ligne_lca(pg, lca_seme, '26-CCCC-DEJA') == (
        ALLOCATAIRE_FC | {'matricule': '1234567', 'origine': 'FC'}, None, True)
    assert _ligne_lca(pg, lca_seme, '26-DDDD-CNOU') == (
        ALLOCATAIRE_FC | {'matricule': 'INE1234', 'origine': 'FC'}, None, True)
    assert _ligne_lca(pg, lca_seme, '26-FFFF-FICH') == (
        ALLOCATAIRE_FC | {'matricule': '7654321'}, ADRESSE_CNAF, False)


def test_lca_rejoue_ou_a_blanc_ne_change_rien(pg, lca_seme):
    assert reparer(pg, lca_seme, 'reparation_codes_fc_lca.sql', CODES_FC, dry_run=True) == COMPTES
    assert _ligne_lca(pg, lca_seme, '26-BBBB-AUCU') == (None, None, False)

    reparer(pg, lca_seme, 'reparation_codes_fc_lca.sql', CODES_FC)
    assert reparer(pg, lca_seme, 'reparation_codes_fc_lca.sql', CODES_FC) == [5, 4, 0, 0, 2, 1, 1]


# --- From the worker export to lamp01 -------------------------------------------------

def test_de_l_export_du_worker_a_lamp01(lamp, tmp_path):
    lignes = [_code_fabrique('r-unique', '26-AAAA-UNIQ', 'Quessa', '2015-06-01'),
              _code_fabrique('r-aucun', '26-BBBB-AUCU', 'Ilvane', '2016-07-02')]
    worker_filepath = tmp_path / 'codes_fabriques_worker.csv'
    pd.DataFrame(lignes).to_csv(worker_filepath, sep=',', index=False, encoding='utf-8',
                                quoting=csv.QUOTE_ALL)
    pipeline.main(['matricules-cnaf-prepare', '--input', str(worker_filepath),
                   '--dir', str(tmp_path)])

    _ok(psql(lamp, 'passsport', 'insert into public.cnaf_fichiers_bruts (fichier, origine_selection, '
             'allocataire_matricule, allocataire_code_organisme, allocataire_qualite, allocataire_nom, '
             'allocataire_nom_naissance, allocataire_prenom, nom, prenom, date_naissance, genre, '
             'adresse_voie, adresse_code_postal, adresse_commune, adresse_code_insee) values '
             "(1, 'ARS', '9990007', '143', 'Mme', 'TASMIRAK', 'TASMIRAK', 'VORLINE', 'TASMIRAK', "
             "'QUESSA', '2015-06-01', 'F', '3 ALLEE DES TRUVELINES', '14400', 'PLOVENTIN', '14047');"))
    try:
        dossier = _dossier(lamp)
        _copier(lamp, (tmp_path / pipeline.NON_APPARIES_FILENAME).read_text(encoding='utf-8'),
                f'{dossier}/{pipeline.NON_APPARIES_FILENAME}')
        _copier(lamp, (FC_DIR / 'export_cnaf_candidats.sql').read_text(),
                f'{dossier}/export_cnaf_candidats.sql')
        _ok(psql(lamp, 'passsport', fichier='export_cnaf_candidats.sql', dossier=dossier,
                 variables=[f'out={dossier}/cnaf_candidats.csv']))
        cnaf_candidats = tmp_path / 'cnaf_candidats.csv'
        cnaf_candidats.write_text(subprocess.run(
            ['docker', 'exec', lamp, 'cat', f'{dossier}/cnaf_candidats.csv'],
            capture_output=True, text=True, check=True).stdout, encoding='utf-8')
    finally:
        _ok(psql(lamp, 'passsport', 'truncate table public.cnaf_fichiers_bruts;'))

    pipeline.main(['matricules-cnaf-build', '--dir', str(tmp_path),
                   '--cnaf-candidats', str(cnaf_candidats)])
    comptes = reparer(lamp, 'passsport', 'reparation_codes_fc_lamp01.sql',
                      (tmp_path / pipeline.CODES_FC_FILENAME).read_text(encoding='utf-8'))

    assert comptes == [2, 2, 2, 1, 0, 0, 0]
    assert _ligne_lamp(lamp, '26-AAAA-UNIQ')['matricule'] == '9990007'
    assert _ligne_lamp(lamp, '26-BBBB-AUCU') == {
        'origine': 'FC', **{f'adresse_allocataire_{cle}': v for cle, v in ADRESSE_QF.items()},
        '_updated': True}


# --- The cron's marker, through lamp01/inject_csv.sh ----------------------------------

def test_le_csv_lamp01_de_la_cron_s_injecte_avec_son_origine(pg, pg_port, tmp_path):
    if shutil.which('psql') is None:
        pytest.skip('psql introuvable')
    worker_filepath = tmp_path / 'fc_2026_eligible_pending.csv'
    ligne = _code_fabrique('r-1', '', 'Quessa', '2015-06-01')
    del ligne['pass_sport_code']
    pd.DataFrame([ligne]).to_csv(worker_filepath, sep=',', index=False, encoding='utf-8',
                                 quoting=csv.QUOTE_ALL)
    cleaned, cnaf_extra = tmp_path / 'fc_2026_clean.csv', tmp_path / 'fc_2026_cnaf_extra_field.csv'
    lamp_csv = tmp_path / 'fc-lamp01.csv'
    pipeline.clean(worker_filepath, cleaned, cnaf_extra_filepath=cnaf_extra)
    pipeline.codes.generate_codes_for_file(cleaned, tmp_path / 'with-codes.csv', tmp_path / 'codes.csv')
    pipeline.split_writeback(tmp_path / 'with-codes.csv', tmp_path / 'writeback.csv',
                             tmp_path / 'prod.csv', cnaf_extra, lamp_csv)
    _ok(psql(pg, 'passsport', 'truncate table public.beneficiaire_cnaf_extra_field, public.beneficiaires;'))

    injecte = subprocess.run(
        ['bash', str(FC_DIR.parents[3] / 'lamp01' / 'inject_csv.sh'), '--port', pg_port, str(lamp_csv)],
        env={**os.environ, 'LAMP_DB_HOST': '127.0.0.1', 'LAMP_DB_USER': 'u_passsport',
             'LAMP_DB_NAME': 'passsport', 'LAMP_DB_PASSWORD': 'test'},
        capture_output=True, text=True)

    assert injecte.returncode == 0, injecte.stderr
    assert _ok(psql(pg, 'passsport', 'select allocataire_origine from public.beneficiaires;')
               ).split() == ['FC']
