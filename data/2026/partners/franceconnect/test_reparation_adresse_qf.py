"""Integration tests of the address repair: export_adresses_qf.sql on a minimal worker schema,
reparation_adresse_qf_lamp01.sql on the lamp01 schema, reparation_adresse_qf_lca.sql on the
frozen production DDL.

Same throwaway container as the other SQL tests (conftest.pg), one database per schema; docker
missing or down skips the module. The production DDL lives in lamp01/untracked_scripts/, out of the
repository: without it (CI) the LCA tests are skipped.

Run from data/ : source .venv/bin/activate && pytest 2026/partners/franceconnect/test_reparation_adresse_qf.py
"""

import csv
import io
import json
import subprocess
import uuid
from pathlib import Path

import pytest

import fc_pipeline as pipeline
from test_match_beneficiaires import _lit

FC_DIR = Path(__file__).resolve().parent
LCA_DDL = FC_DIR.parents[3] / 'lamp01' / 'untracked_scripts' / 'test' / 'db-init-production' / '00-schema.sql'

WORKER_DDL = """
create table eligibility_results (
  id uuid primary key,
  job_id text,
  source text not null,
  pass_sport_code text,
  verdict text not null,
  created_at timestamptz not null default now()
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

ADRESSE_QF = {
    'destinataire': 'MONSIEUR DRAVEN QUILMORE', 'complement_information': 'BATIMENT C',
    'complement_information_geographique': '', 'numero_libelle_voie': '18 IMPASSE DES VORNELLES',
    'lieu_dit': '', 'code_postal_ville': '61000 MURSAVIN', 'pays': 'FRANCE',
}
ADRESSE_PSP = {
    'voie': '18 IMPASSE DES VORNELLES', 'code_postal': '61000', 'commune': 'MURSAVIN',
    'cplt_adresse': 'BATIMENT C', 'nom_adresse_postale': 'MONSIEUR DRAVEN QUILMORE',
}
ADRESSE_CNAF = {'voie': '3 ALLEE DES TRUVELINES', 'code_postal': '14400',
                'commune': 'PLOVENTIN', 'code_insee': '14047'}


def psql(pg, base, sql=None, fichier=None, dossier=None, variables=()) -> subprocess.CompletedProcess:
    commande = ['docker', 'exec', '-i']
    if dossier:
        commande += ['-w', dossier]
    commande += [pg, 'psql', '-U', 'u_passsport', '-d', base, '-X', '-q', '-A', '-t',
                 '-v', 'ON_ERROR_STOP=1']
    for variable in variables:
        commande += ['-v', variable]
    commande += ['-f', fichier or '-']
    return subprocess.run(commande, input=sql, capture_output=True, text=True)


def _ok(resultat) -> str:
    assert resultat.returncode == 0, resultat.stderr
    return resultat.stdout


def _copier(pg, contenu: str, chemin: str) -> None:
    subprocess.run(['docker', 'exec', '-i', pg, 'sh', '-c', f'cat > {chemin}'],
                   input=contenu, text=True, check=True)


def _dossier(pg) -> str:
    dossier = f'/tmp/reparation-{uuid.uuid4().hex[:8]}'
    subprocess.run(['docker', 'exec', pg, 'mkdir', '-p', dossier], check=True)
    return dossier


def _base(pg, nom, ddl) -> str:
    _ok(psql(pg, 'passsport', f'drop database if exists {nom}; create database {nom};'))
    _ok(psql(pg, nom, ddl))
    return nom


@pytest.fixture(scope='module')
def worker(pg):
    return _base(pg, 'worker_reparation', WORKER_DDL)


@pytest.fixture(scope='module')
def lca(pg):
    if not LCA_DDL.is_file():
        pytest.skip(f'production DDL is kept out of the repository: {LCA_DDL} missing')
    return _base(pg, 'lca_reparation', LCA_DDL.read_text(encoding='utf-8'))


# --- export_adresses_qf.sql -------------------------------------------------------------

def _resultat(job, code, minute, action='psp.code_writeback'):
    """One coded eligibility_results row and its writeback history row, at 10:<minute>."""
    rid = str(uuid.uuid4())
    return [
        f"insert into eligibility_results (id, job_id, source, pass_sport_code, verdict) values "
        f"('{rid}', '{job}', 'enfant', '{code}', 'eligible_confirmed');",
        f"insert into eligibility_history (job_id, actor, action, status, subject, response_payload, created_at) "
        f"values ('{job}', 'cron', '{action}', 'success', 'enfant', "
        f"{_lit(json.dumps({'eligibility_result_id': rid, 'pass_sport_code': code}))}, "
        f"'2026-12-01 10:{minute:02d}:00+00');",
    ]


def _qf(job, minute, adresse, subject='self'):
    data = {'allocataires': [], 'enfants': []} | ({} if adresse is None else {'adresse': adresse})
    return (f"insert into eligibility_history (job_id, actor, action, status, subject, response_payload, created_at) "
            f"values ('{job}', 'api_particulier', 'dss.quotient_familial_identite', 'success', "
            f"'{subject}', {_lit(json.dumps({'data': data}))}, '2026-12-01 10:{minute:02d}:00+00');")


def exporter(pg, worker, graine) -> list[dict]:
    _ok(psql(pg, worker, 'truncate eligibility_results, eligibility_history;\n' + '\n'.join(graine)))
    dossier = _dossier(pg)
    _copier(pg, (FC_DIR / 'export_adresses_qf.sql').read_text(), f'{dossier}/export_adresses_qf.sql')
    sortie = _ok(psql(pg, worker, fichier='export_adresses_qf.sql', dossier=dossier))
    return list(csv.DictReader(io.StringIO(sortie)))


def test_l_adresse_exportee_est_celle_de_la_reponse_qf_d_avant_le_code(pg, worker):
    autre = dict(ADRESSE_QF, numero_libelle_voie='1 RUE DES TARVINES')
    lignes = exporter(pg, worker, [
        _qf('job-1', 1, autre),
        _qf('job-1', 2, ADRESSE_QF),
        # a child's call, and an answer that came after the code, are not the one it was minted on
        _qf('job-1', 3, dict(autre, numero_libelle_voie='9 RUE DES OSKINES'), subject='enfant'),
        *_resultat('job-1', '26-QVRT-ZMLK', 5),
        _qf('job-1', 7, autre),
    ])

    assert [ligne['id_psp'] for ligne in lignes] == ['26-QVRT-ZMLK']
    assert json.loads(lignes[0]['qf_adresse']) == ADRESSE_QF


def test_seuls_les_codes_fabriques_et_adressables_sont_exportes(pg, worker):
    lignes = exporter(pg, worker, [
        # matched to an existing partner row: its address is the partner's
        _qf('job-1', 1, ADRESSE_QF), *_resultat('job-1', '26-BRNX-TPLW', 5, 'psp.code_match_base'),
        # no QF answer at all (AAH)
        *_resultat('job-2', '26-KLMV-RTSQ', 5),
        # a QF answer without an address
        _qf('job-3', 1, None), *_resultat('job-3', '26-WXPL-MNQT', 5),
        _qf('job-4', 1, ADRESSE_QF), *_resultat('job-4', '26-ZQRS-LMNV', 5),
    ])

    assert [ligne['id_psp'] for ligne in lignes] == ['26-ZQRS-LMNV']


# --- reparation_adresse_qf_lamp01.sql ---------------------------------------------------

LAMP_ADRESSE = ['voie', 'code_postal', 'commune', 'code_insee', 'cplt_adresse', 'nom_adresse_postale']


def _beneficiaire_lamp(id_psp, adresse=None) -> str:
    colonnes = {'id_psp': id_psp, 'nom': 'QUILMORE', 'prenom': 'ELVAN'} | {
        f'adresse_allocataire_{cle}': valeur for cle, valeur in (adresse or {}).items()}
    return 'insert into public.beneficiaires ({}) values ({});'.format(
        ', '.join(colonnes), ', '.join(_lit(v) for v in colonnes.values()))


def _csv_adresses(couples) -> str:
    tampon = io.StringIO()
    plume = csv.writer(tampon, delimiter=';', quoting=csv.QUOTE_ALL)
    plume.writerow(['id_psp', 'adresse_allocataire'])
    plume.writerows((id_psp, json.dumps(adresse, ensure_ascii=False)) for id_psp, adresse in couples)
    return tampon.getvalue()


def reparer(pg, base, script, adresses_csv, dry_run=False) -> list[int]:
    dossier = _dossier(pg)
    _copier(pg, adresses_csv, f'{dossier}/{pipeline.ADRESSES_QF_FILENAME}')
    _copier(pg, (FC_DIR / script).read_text(), f'{dossier}/{script}')
    sortie = _ok(psql(pg, base, fichier=script, dossier=dossier,
                      variables=['dry_run=1'] if dry_run else []))
    return [int(n) for n in sortie.strip().splitlines()[-1].split('|')]


def _adresse_lamp(pg, id_psp) -> dict:
    colonnes = ', '.join(f'adresse_allocataire_{cle}' for cle in LAMP_ADRESSE)
    ligne = _ok(psql(pg, 'passsport',
                     f"select {colonnes}, updated_at is not null from public.beneficiaires "
                     f"where id_psp = '{id_psp}';")).strip().split('|')
    adresse = {cle: valeur for cle, valeur in zip(LAMP_ADRESSE, ligne) if valeur}
    return adresse | {'_updated': ligne[-1] == 't'}


@pytest.fixture
def lamp(pg):
    _ok(psql(pg, 'passsport', '\n'.join([
        'truncate table public.beneficiaire_cnaf_extra_field, public.beneficiaires;',
        _beneficiaire_lamp('26-AAAA-VIDE'),
        _beneficiaire_lamp('26-BBBB-CNAF', ADRESSE_CNAF),
        _beneficiaire_lamp('26-CCCC-BLANC', dict.fromkeys(LAMP_ADRESSE, '')),
    ])))
    return pg


ADRESSES = _csv_adresses([('26-AAAA-VIDE', ADRESSE_PSP), ('26-BBBB-CNAF', ADRESSE_PSP),
                          ('26-CCCC-BLANC', ADRESSE_PSP), ('26-DDDD-ABSENT', ADRESSE_PSP)])


def test_lamp01_remplit_les_adresses_vides_et_garde_celle_de_la_cnaf(lamp):
    comptes = reparer(lamp, 'passsport', 'reparation_adresse_qf_lamp01.sql', ADRESSES)

    # lignes_csv, lignes_mises_a_jour, deja_adressees, id_psp_introuvables
    assert comptes == [4, 2, 1, 1]
    for id_psp in ('26-AAAA-VIDE', '26-CCCC-BLANC'):
        assert _adresse_lamp(lamp, id_psp) == ADRESSE_PSP | {'_updated': True}
    assert _adresse_lamp(lamp, '26-BBBB-CNAF') == ADRESSE_CNAF | {'_updated': False}


def test_lamp01_rejoue_ne_change_plus_rien(lamp):
    reparer(lamp, 'passsport', 'reparation_adresse_qf_lamp01.sql', ADRESSES)
    assert reparer(lamp, 'passsport', 'reparation_adresse_qf_lamp01.sql', ADRESSES) == [4, 0, 3, 1]


def test_lamp01_a_blanc_n_ecrit_rien(lamp):
    assert reparer(lamp, 'passsport', 'reparation_adresse_qf_lamp01.sql', ADRESSES,
                   dry_run=True) == [4, 2, 1, 1]
    assert _adresse_lamp(lamp, '26-AAAA-VIDE') == {'_updated': False}


def test_de_l_export_du_worker_a_lamp01(lamp, worker, tmp_path):
    lignes = exporter(lamp, worker, [_qf('job-1', 1, ADRESSE_QF), *_resultat('job-1', '26-AAAA-VIDE', 5)])
    export_filepath = tmp_path / 'adresses_qf_worker.csv'
    tampon = io.StringIO()
    plume = csv.DictWriter(tampon, fieldnames=['id_psp', 'qf_adresse'])
    plume.writeheader()
    plume.writerows(lignes)
    export_filepath.write_text(tampon.getvalue(), encoding='utf-8')
    adresses_filepath = tmp_path / pipeline.ADRESSES_QF_FILENAME

    pipeline.adresses_qf(export_filepath, adresses_filepath)
    comptes = reparer(lamp, 'passsport', 'reparation_adresse_qf_lamp01.sql',
                      adresses_filepath.read_text(encoding='utf-8'))

    assert comptes == [1, 1, 0, 0]
    assert _adresse_lamp(lamp, '26-AAAA-VIDE') == ADRESSE_PSP | {'_updated': True}


# --- reparation_adresse_qf_lca.sql ------------------------------------------------------

def _adresse_lca(pg, lca, id_psp):
    ligne = _ok(psql(pg, lca, f"select adresse_allocataire, updated_at is not null "
                              f"from public.beneficiaires where id_psp = '{id_psp}';")).strip()
    adresse, mise_a_jour = ligne.rsplit('|', 1)
    return (json.loads(adresse) if adresse else None), mise_a_jour == 't'


@pytest.fixture
def lca_seme(pg, lca):
    lignes = [('26-AAAA-NULL', None), ('26-BBBB-JSONNULL', 'null'), ('26-CCCC-VIDE', '{ }'),
              ('26-DDDD-CNAF', json.dumps(ADRESSE_CNAF))]
    _ok(psql(pg, lca, 'truncate table public.beneficiaires;\n' + '\n'.join(
        f"insert into public.beneficiaires (id_psp, nom, adresse_allocataire) "
        f"values ('{id_psp}', 'QUILMORE', {_lit(adresse)});" for id_psp, adresse in lignes)))
    return lca


LCA_ADRESSES = _csv_adresses([(id_psp, ADRESSE_PSP) for id_psp in (
    '26-AAAA-NULL', '26-BBBB-JSONNULL', '26-CCCC-VIDE', '26-DDDD-CNAF', '26-EEEE-ABSENT')])


def test_lca_remplit_les_adresses_vides_et_garde_celle_de_la_cnaf(pg, lca_seme):
    comptes = reparer(pg, lca_seme, 'reparation_adresse_qf_lca.sql', LCA_ADRESSES)

    assert comptes == [5, 3, 1, 1]
    for id_psp in ('26-AAAA-NULL', '26-BBBB-JSONNULL', '26-CCCC-VIDE'):
        assert _adresse_lca(pg, lca_seme, id_psp) == (ADRESSE_PSP, True)
    assert _adresse_lca(pg, lca_seme, '26-DDDD-CNAF') == (ADRESSE_CNAF, False)


def test_lca_rejoue_ou_a_blanc_ne_change_rien(pg, lca_seme):
    assert reparer(pg, lca_seme, 'reparation_adresse_qf_lca.sql', LCA_ADRESSES,
                   dry_run=True) == [5, 3, 1, 1]
    assert _adresse_lca(pg, lca_seme, '26-AAAA-NULL') == (None, False)

    reparer(pg, lca_seme, 'reparation_adresse_qf_lca.sql', LCA_ADRESSES)
    assert reparer(pg, lca_seme, 'reparation_adresse_qf_lca.sql', LCA_ADRESSES) == [5, 0, 4, 1]
