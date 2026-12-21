"""End-to-end tests of run_cnous_december_2026.sh against a throwaway lamp01.

The repository is rebuilt under a temporary PASS_SPORT_DIR out of links, so that the script runs
on its own default paths, away from data/.env and from the real run directories.

Skipped without docker or psql.

Run from data/: source .venv/bin/activate && pytest 2026/partners/cnous/2026-12-21-cnous
"""

import os
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path

import pandas as pd
import pytest

import cnous_pipeline_december_2026 as pipeline
from test_cnous_pipeline_december_2026 import write_export

REPO_DIR = pipeline.DATA_DIR.parent
SCRIPT_NAME = 'run_cnous_december_2026.sh'
CNOUS_PATH = Path('data/2026/partners/cnous')
RUN_CODE_PATH = CNOUS_PATH / pipeline.RUN_CODE_DIR.name

LINKS = [
    'lamp01',
    'data/.venv',
    'data/utils',
    'data/2026/linkmobility',
    'data/2026/partners/franceconnect',
    'data/2026/partners/partners_lib.py',
    'data/2026/partners/generate_codes_lib.py',
    'data/2026/partners/v_pays_territoire_2026.csv',
    CNOUS_PATH / 'clean_cnous_lib.py',
    RUN_CODE_PATH / 'cnous_pipeline_december_2026.py',
    RUN_CODE_PATH / SCRIPT_NAME,
]


def boursier(ine, nom, prenom, email, birthdate='14/05/2003', civilite='MME', radiation='N') -> dict:
    return {
        'INE': ine, 'Nom de naissance': nom, 'Prénom': prenom, 'Email': email,
        'Date de naissance': birthdate, 'Civilité': civilite, 'Radiation': radiation,
        'Lieu de naissance': 'Morbélac',
        'Code COG lieu naissance': '54395', 'Lieu de résidence': 'Vardèle-les-Morbin',
        'Code postal lieu de résidence': '1600', 'Code COG lieu de résidence': '1427'}


EXPORT_ROWS = [
    boursier('999990001ZZ', 'Vornidél', 'Kalisse', 'kalisse@example.org'),
    boursier('999990002YY', 'Trambozi', 'Ultan', 'ultan@example.org', '02/11/2007', 'M'),
    boursier('999990003XX', 'Quervano', 'Zolie', 'zolie@example.org', '08/07/1999'),
    boursier('999990004WW', 'Drabelune', 'Orsika Maëlte', 'Orsika@example.org', '21/03/2002'),
    boursier('999990005VV', 'Melquorin', 'Tybalde', '', '30/09/2004', 'M'),
    boursier('999990006UU', 'Zolvarin', 'Quenby', 'quenby@example.org', '12/06/2001', radiation='O'),
    boursier('999990007TT', 'Norbazel', 'Ildane', 'ildane@example.org', ''),
    boursier('999990008SS', 'Belquavo', 'Rinzo', 'rinzo@example.org', '03/02/2014', 'M'),
]

# Known by INE; as an AEEH child; as a boursier under another INE.
LAMP_ROWS = """
insert into public.beneficiaires
  (id_psp, nom, prenom, date_naissance, genre, organisme, situation, allocataire_matricule, exercice_id)
values
  ('26-AAAA-AAAA', 'AUTRE NOM', 'KALISSE', '2003-05-14 04:00', 'F', 'cnous', 'boursier', '999990001ZZ', 5),
  ('26-BBBB-BBBB', 'TRAMBOZI', 'ULTAN', '2007-11-02 04:00', 'M', 'CAF', 'AEEH', '1234567', 5),
  ('26-CCCC-CCCC', 'QUERVANO', 'ZOLIE MARGUENE', '1999-07-08 04:00', 'F', 'cnous', 'boursier', '999999999AA', 5)
"""


@pytest.fixture(scope='module')
def lamp():
    for tool in ('docker', 'psql'):
        if shutil.which(tool) is None:
            pytest.skip(f'{tool} introuvable')
    if subprocess.run(['docker', 'info'], capture_output=True).returncode != 0:
        pytest.skip('docker indisponible')

    name = f'cnous-december-{uuid.uuid4().hex[:8]}'
    started = subprocess.run(
        ['docker', 'run', '--rm', '-d', '--name', name,
         '-e', 'POSTGRES_PASSWORD=test', '-e', 'POSTGRES_USER=u_passsport',
         '-e', 'POSTGRES_DB=passsport', '-p', '127.0.0.1::5432',
         '-v', f'{REPO_DIR / "lamp01" / "db-init"}:/docker-entrypoint-initdb.d:ro', 'postgres:18-alpine'],
        capture_output=True, text=True)
    if started.returncode != 0:
        pytest.skip(f'conteneur postgres impossible à lancer : {started.stderr.strip()}')

    def sql(query, host=()):
        return subprocess.run(
            ['docker', 'exec', name, 'psql', *host, '-U', 'u_passsport', '-d', 'passsport', '-Atc', query],
            capture_output=True, text=True)

    try:
        # Over TCP: the temporary server the image runs while loading db-init only listens on
        # the Unix socket, and answering there is no sign it will not shut down next.
        for _ in range(120):
            if sql('select 1 from public.beneficiaires limit 1', ('-h', '127.0.0.1')).returncode == 0:
                break
            time.sleep(0.5)
        else:
            pytest.fail("le schéma lamp01 ne s'est pas chargé")
        port = subprocess.run(['docker', 'port', name, '5432'], capture_output=True, text=True,
                              check=True).stdout.strip().rsplit(':', 1)[1]
        yield sql, port
    finally:
        subprocess.run(['docker', 'stop', name], capture_output=True)


class Workspace:
    def __init__(self, tmp_path, sql, port):
        self.root = tmp_path / 'pass-sport'
        self.drop = tmp_path / 'nfs-run'
        self.codes = tmp_path / 'codes.csv'
        self.runs = self.root / RUN_CODE_PATH / 'run'
        self.sql = sql
        self.env = {
            **os.environ,
            'PASS_SPORT_DIR': str(self.root),
            'PASS_SPORT_IS_CLOSED': 'no',
            'LAMP_DB_HOST': '127.0.0.1', 'LAMP_DB_PORT': port, 'LAMP_DB_USER': 'u_passsport',
            'LAMP_DB_NAME': 'passsport', 'LAMP_DB_PASSWORD': 'test',
            'EXISTING_CODES_PATHFILE_2026': str(self.codes),
            'FC_PROD_DROP_DIR': str(self.drop),
            'CNOUS_ATTENTE_PROD_MIN': '1', 'CNOUS_ATTENTE_PAS_S': '1',
        }

        for link in LINKS:
            (self.root / link).parent.mkdir(parents=True, exist_ok=True)
            (self.root / link).symlink_to(REPO_DIR / link)
        write_export(self.root / CNOUS_PATH / '2026_12_21_export.csv', *EXPORT_ROWS)
        self.codes.write_text('code\n26-AAAA-AAAA\n26-BBBB-BBBB\n26-CCCC-CCCC\n')
        for folder in ('succes', 'failed'):
            (self.drop / folder).mkdir(parents=True)

        sql('truncate public.beneficiaire_cnaf_extra_field, public.beneficiaires')
        assert sql(LAMP_ROWS).returncode == 0

    def run(self, *args, production='succes'):
        """Runs the script while a stand-in for production's injector files its drop."""
        done = threading.Event()

        def file_drops():
            while not done.is_set():
                for path in self.drop.glob('beneficiaires-insertion-*.csv'):
                    path.rename(self.drop / production / path.name)
                time.sleep(0.2)

        injector = threading.Thread(target=file_drops)
        injector.start()
        try:
            # Run directories are named to the second.
            time.sleep(1)
            return subprocess.run([str(self.root / RUN_CODE_PATH / SCRIPT_NAME), *args], env=self.env,
                                  cwd='/', capture_output=True, text=True)
        finally:
            done.set()
            injector.join()

    @property
    def last_run(self) -> Path:
        return max(path for path in self.runs.iterdir() if path.is_dir())

    def dropped(self) -> list:
        return sorted(path for path in self.drop.rglob('*') if path.is_file())

    def lamp_codes(self) -> list:
        return self.sql('select id_psp from public.beneficiaires order by id_psp').stdout.split()


@pytest.fixture
def workspace(tmp_path, lamp):
    return Workspace(tmp_path, *lamp)


def read(path, sep=';') -> pd.DataFrame:
    return pd.read_csv(path, sep=sep, dtype=str, keep_default_na=False)


def test_dry_run_changes_nothing_outside_its_run_directory(workspace):
    codes_before, lamp_before = workspace.codes.read_text(), workspace.lamp_codes()

    result = workspace.run('--dry-run')

    assert result.returncode == 0, result.stdout + result.stderr
    assert workspace.codes.read_text() == codes_before
    assert workspace.lamp_codes() == lamp_before
    assert workspace.dropped() == []
    assert not (workspace.runs / 'a-reprendre').exists()

    run_dir = workspace.last_run
    assert run_dir.name.endswith('-dry-run')
    assert len(read(run_dir / 'link-mobility-DRY-RUN.csv', sep=',')) == 1
    assert not (run_dir / 'link-mobility.csv').exists()
    assert not (run_dir / 'existing-codes-dry-run.csv').exists()


def test_real_run_codes_the_unknown_eligible_boursiers(workspace):
    result = workspace.run()
    assert result.returncode == 0, result.stdout + result.stderr
    run_dir = workspace.last_run

    coded = read(run_dir / 'cnous-december-2026.csv')
    assert coded[['nom', 'prenom']].values.tolist() == [['DRABELUNE', 'ORSIKA'], ['MELQUORIN', 'TYBALDE']]
    code, code_without_email = coded['id_psp']

    known = read(run_dir / 'deja-en-base.csv')
    assert sorted(known[['nom', 'motif', 'id_psp_existant']].values.tolist()) == [
        ['QUERVANO', 'identite', '26-CCCC-CCCC'],
        ['TRAMBOZI', 'match_beneficiaires', '26-BBBB-BBBB'],
        ['VORNIDEL', 'match_beneficiaires', '26-AAAA-AAAA']]
    assert read(run_dir / 'rejets.csv')[['INE', 'motif']].values.tolist() == [
        ['999990006UU', 'radiation-autre-que-N'], ['999990007TT', 'champ vide : Date de naissance'],
        ['999990008SS', 'ne-apres-le-31-12-2010']]
    assert read(run_dir / 'a-verifier.csv').empty

    assert workspace.lamp_codes() == sorted(
        ['26-AAAA-AAAA', '26-BBBB-BBBB', '26-CCCC-CCCC', code, code_without_email])
    assert workspace.sql(
        'select allocataire_matricule, allocataire_courriel, organisme, situation, exercice_id, '
        f"adresse_allocataire_code_postal from public.beneficiaires where id_psp = '{code}'"
    ).stdout.strip() == '999990004WW|orsika@example.org|cnous|boursier|5|01600'
    assert workspace.sql(
        'select allocataire_matricule, allocataire_courriel is null from public.beneficiaires '
        f"where id_psp = '{code_without_email}'").stdout.strip() == '999990005VV|t'
    assert {code, code_without_email} <= set(read(workspace.codes)['code'])

    [dropped] = workspace.dropped()
    assert dropped.parent.name == 'succes' and dropped.name.startswith('beneficiaires-insertion-2-')
    assert dropped.read_bytes() == (run_dir / 'cnous-december-2026.csv').read_bytes()

    link_mobility = read(run_dir / 'link-mobility.csv', sep=',')
    assert link_mobility.to_dict('records') == [{
        'email': 'orsika@example.org', 'allocataire_nom': 'Drabelune', 'allocataire_prenom': 'Orsika',
        'beneficiaire_prenom': 'Orsika', 'beneficiaire_nom': 'Drabelune', 'beneficiaire_genre': 'F',
        'beneficiaire_date_naissance': '21/03/2002', 'code': code}]
    assert not (workspace.runs / 'a-reprendre').exists()

    # The same export again: every eligible boursier is now in lamp01.
    rerun = workspace.run()

    assert rerun.returncode == 0, rerun.stdout + rerun.stderr
    assert 'rien à déposer' in rerun.stdout
    assert len(workspace.lamp_codes()) == 5
    assert workspace.dropped() == [dropped]


def test_without_any_email_there_is_no_link_mobility_csv(workspace):
    write_export(workspace.root / CNOUS_PATH / '2026_12_21_export.csv',
                 *(row | {'Email': ''} for row in EXPORT_ROWS))

    result = workspace.run()

    assert result.returncode == 0, result.stdout + result.stderr
    assert 'aucun email parmi les codes : pas de CSV Link Mobility' in result.stdout
    assert 'à transmettre à Link Mobility' not in result.stdout
    assert len(workspace.lamp_codes()) == 5
    assert not (workspace.last_run / 'link-mobility.csv').exists()


def test_a_drop_production_refuses_blocks_the_next_run(workspace):
    lamp_before = workspace.lamp_codes()

    result = workspace.run(production='failed')

    assert result.returncode != 0
    assert "refusé par l'injecteur de production" in result.stdout
    assert workspace.lamp_codes() == lamp_before
    assert not (workspace.last_run / 'link-mobility.csv').exists()
    assert (workspace.runs / 'a-reprendre').read_text().strip() == str(workspace.last_run)

    rerun = workspace.run()

    assert rerun.returncode != 0
    assert 'a déposé son fichier sans injecter lamp01' in rerun.stderr


def test_an_unfinished_october_run_blocks_this_one(workspace):
    marker = workspace.root / CNOUS_PATH / 'run' / 'a-reprendre'
    marker.parent.mkdir()
    marker.write_text('ailleurs\n')

    result = workspace.run()

    assert result.returncode != 0
    assert str(marker) in result.stderr
    assert not workspace.runs.exists()


def test_a_relative_path_is_refused(workspace):
    result = workspace.run('2026_12_21_export.csv')

    assert result.returncode != 0
    assert 'chemin absolu attendu : 2026_12_21_export.csv' in result.stderr


def test_an_empty_lamp_stops_before_any_code(workspace):
    workspace.sql('truncate public.beneficiaire_cnaf_extra_field, public.beneficiaires')
    codes_before = workspace.codes.read_text()

    result = workspace.run()

    assert result.returncode != 0
    assert "aucun bénéficiaire de l'exercice 5" in result.stdout
    assert workspace.codes.read_text() == codes_before
    assert workspace.dropped() == []
