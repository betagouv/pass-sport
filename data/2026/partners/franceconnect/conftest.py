"""Shared fixtures of the FranceConnect SQL tests (test_match_beneficiaires.py,
test_export_cnaf_candidats.py): one throwaway lamp01 database for the whole session."""

import shutil
import subprocess
import time
import uuid
from pathlib import Path

import pytest

DB_INIT_DIR = Path(__file__).resolve().parents[4] / 'lamp01' / 'db-init'


@pytest.fixture(scope='session')
def pg():
    """A throwaway container carrying the lamp01 schema; skipped when docker is absent."""
    if shutil.which('docker') is None:
        pytest.skip('docker introuvable')
    if subprocess.run(['docker', 'info'], capture_output=True).returncode != 0:
        pytest.skip('docker indisponible')

    name = f'fc-match-sql-{uuid.uuid4().hex[:8]}'
    lancement = subprocess.run(
        ['docker', 'run', '--rm', '-d', '--name', name,
         '-e', 'POSTGRES_PASSWORD=test',
         '-e', 'POSTGRES_USER=u_passsport',
         '-e', 'POSTGRES_DB=passsport',
         '-p', '127.0.0.1::5432',
         '-v', f'{DB_INIT_DIR}:/docker-entrypoint-initdb.d:ro',
         'postgres:18-alpine'],
        capture_output=True, text=True)
    if lancement.returncode != 0:
        pytest.skip(f'conteneur postgres impossible à lancer : {lancement.stderr.strip()}')

    try:
        # Ready means the init scripts ran to completion, not just that postgres answers:
        # the image starts a temporary server while loading db-init, then restarts it. That
        # one only listens on the Unix socket, hence TCP.
        for _ in range(120):
            pret = subprocess.run(
                ['docker', 'exec', name, 'psql', '-h', '127.0.0.1', '-U', 'u_passsport', '-d', 'passsport',
                 '-Atc', 'select 1 from public.beneficiaires limit 1'],
                capture_output=True)
            if pret.returncode == 0:
                break
            time.sleep(0.5)
        else:
            pytest.fail('le schéma lamp01 ne s\'est pas chargé dans le conteneur')
        yield name
    finally:
        subprocess.run(['docker', 'stop', name], capture_output=True)


@pytest.fixture(scope='session')
def pg_port(pg) -> str:
    """The host port of pg's server, for the tools run outside the container (inject_csv.sh)."""
    return subprocess.run(['docker', 'port', pg, '5432'], capture_output=True, text=True,
                          check=True).stdout.strip().rsplit(':', 1)[1]
