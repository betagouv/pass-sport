"""End-to-end tests of run_suppression_lamp01.sh against a throwaway lamp01.

Skipped without docker.

Run from data/ : source .venv/bin/activate && pytest 2026/suppression/test_run_suppression_lamp01.py
"""

import fcntl
import os
import shutil
import subprocess
import time
import uuid
from pathlib import Path

import pytest

SUPPRESSION_DIR = Path(__file__).resolve().parent
SCRIPT = SUPPRESSION_DIR / 'run_suppression_lamp01.sh'
DB_INIT_DIR = SUPPRESSION_DIR.parents[2] / 'lamp01' / 'db-init'

LAMP01_CODES = ['26-AAAA-AAAA', '26-BBBB-BBBB', '26-CCCC-CCCC', '26-DDDD-DDDD', '26-EEEE-EEEE']


@pytest.fixture(scope='module')
def lamp():
    if shutil.which('docker') is None or shutil.which('psql') is None:
        pytest.skip('docker ou psql introuvable')
    if subprocess.run(['docker', 'info'], capture_output=True).returncode != 0:
        pytest.skip('docker indisponible')

    name = f'suppression-{uuid.uuid4().hex[:8]}'
    started = subprocess.run(
        ['docker', 'run', '--rm', '-d', '--name', name,
         '-e', 'POSTGRES_PASSWORD=test', '-e', 'POSTGRES_USER=u_passsport',
         '-e', 'POSTGRES_DB=passsport', '-p', '127.0.0.1::5432',
         '-v', f'{DB_INIT_DIR}:/docker-entrypoint-initdb.d:ro', 'postgres:18-alpine'],
        capture_output=True, text=True)
    if started.returncode != 0:
        pytest.skip(f'conteneur postgres impossible à lancer : {started.stderr.strip()}')

    try:
        # Over TCP: the temporary server the image runs while loading db-init only listens on
        # the Unix socket, and answering there is no sign it will not shut down next.
        for _ in range(120):
            ready = subprocess.run(
                ['docker', 'exec', name, 'psql', '-h', '127.0.0.1', '-U', 'u_passsport', '-d', 'passsport',
                 '-Atc', 'select 1 from public.beneficiaires limit 1'], capture_output=True)
            if ready.returncode == 0:
                break
            time.sleep(0.5)
        else:
            pytest.fail("le schéma lamp01 ne s'est pas chargé")
        port = subprocess.run(['docker', 'port', name, '5432'], capture_output=True, text=True,
                              check=True).stdout.strip().rsplit(':', 1)[1]
        yield name, port
    finally:
        subprocess.run(['docker', 'stop', name], capture_output=True)


def ate_log(stem: str, production: list[str], preprod: list[str] | None = None) -> str:
    """An injector log in the format of the expression de besoin, section by section."""
    preprod = production if preprod is None else preprod
    return '\n'.join([
        f'2026-12-07 10:05:01 === {stem}.csv : {len(production)} id_psp à supprimer',
        '2026-12-07 10:05:01 --- PREPROD : début de la suppression',
        *preprod,
        '2026-12-07 10:05:02 PREPROD : synthèse',
        '2026-12-07 10:05:02 --- PRODUCTION : début de la suppression',
        *production,
        '2026-12-07 10:05:03 PRODUCTION : synthèse',
        '2026-12-07 10:05:03 === succès',
        '',
    ])


@pytest.fixture
def workspace(tmp_path, lamp):
    name, port = lamp

    def sql(query):
        return subprocess.run(
            ['docker', 'exec', name, 'psql', '-U', 'u_passsport', '-d', 'passsport', '-Atc', query],
            capture_output=True, text=True, check=True).stdout.split()

    sql('truncate public.beneficiaire_cnaf_extra_field, public.beneficiaires')
    sql('insert into public.beneficiaires (id_psp) values '
        + ', '.join(f"('{code}')" for code in LAMP01_CODES))
    sql("insert into public.beneficiaire_cnaf_extra_field (id_psp) values ('26-AAAA-AAAA')")

    drop_dir = tmp_path / 'nfs-run'
    (drop_dir / 'succes').mkdir(parents=True)
    (drop_dir / 'failed').mkdir()
    run_dir = tmp_path / 'run'

    env = {
        **os.environ,
        'LAMP_DB_HOST': '127.0.0.1', 'LAMP_DB_PORT': port, 'LAMP_DB_USER': 'u_passsport',
        'LAMP_DB_NAME': 'passsport', 'LAMP_DB_PASSWORD': 'test',
        'FC_PROD_DROP_DIR': str(drop_dir),
        'SUPPRESSION_RUN_DIR': str(run_dir),
    }

    def run(*args):
        # Run directories are named to the second.
        time.sleep(1)
        return subprocess.run([str(SCRIPT), *args], env=env, capture_output=True, text=True)

    def file_drop(stem, codes, production, preprod=None, layout='nested', where='succes', log=True):
        base = drop_dir / where
        if layout == 'nested':
            base = base / stem
            base.mkdir()
        (base / f'{stem}.csv').write_text('id_psp\n' + ''.join(f'{code}\n' for code in codes))
        if log:
            (base / f'{stem}.log').write_text(ate_log(stem, production, preprod))

    def lamp01_codes():
        return sql('select id_psp from public.beneficiaires order by id_psp')

    def applied():
        lines = (run_dir / 'appliques.csv').read_text().splitlines()[1:]
        return [line.split(';') for line in lines]

    return run, file_drop, lamp01_codes, sql, run_dir, drop_dir, applied


STEM = 'beneficiaires-suppression-5-2026-12-07T10-00-00'
CODES = ['26-AAAA-AAAA', '26-BBBB-BBBB', '26-CCCC-CCCC', '26-DDDD-DDDD', '26-ZZZZ-ZZZZ']
PRODUCTION = [
    'bloque;26-DDDD-DDDD;paiements_beneficiaire_id_fkey',
    'inscrit;26-CCCC-CCCC',
    'introuvable;26-BBBB-BBBB',
    'introuvable;26-ZZZZ-ZZZZ',
    'supprime;26-AAAA-AAAA',
]


def test_nothing_to_apply_exits_quietly_and_ignores_failed_drops(workspace):
    run, file_drop, lamp01_codes, _, run_dir, _, _ = workspace
    file_drop(STEM, CODES, PRODUCTION, where='failed')

    result = run()

    assert result.returncode == 0, result.stdout + result.stderr
    assert lamp01_codes() == LAMP01_CODES
    assert not (run_dir / 'latest').exists()
    assert not (run_dir / 'passages.log').exists()


def test_mirrors_the_production_section_only_once(workspace):
    run, file_drop, lamp01_codes, sql, run_dir, _, applied = workspace
    # Preprod says otherwise: only the PRODUCTION section counts.
    file_drop(STEM, CODES, PRODUCTION, preprod=[f'inscrit;{code}' for code in CODES])

    result = run()

    assert result.returncode == 0, result.stdout + result.stderr
    assert lamp01_codes() == ['26-CCCC-CCCC', '26-DDDD-DDDD', '26-EEEE-EEEE']
    assert sql('select count(*) from public.beneficiaire_cnaf_extra_field') == ['0']
    [(name, _, removed, absent, kept)] = applied()
    assert (name, removed, absent, kept) == (STEM, '2', '1', '2')
    latest = (run_dir / 'latest').resolve()
    assert (latest / STEM / 'lamp01.csv').read_text().splitlines() == [
        'absent;26-ZZZZ-ZZZZ', 'retire;26-AAAA-AAAA', 'retire;26-BBBB-BBBB']

    rerun = run()

    assert rerun.returncode == 0, rerun.stdout + rerun.stderr
    assert (run_dir / 'latest').resolve() == latest
    assert len(applied()) == 1


def test_dry_run_rolls_back_and_records_nothing(workspace):
    run, file_drop, lamp01_codes, _, run_dir, _, applied = workspace
    file_drop(STEM, CODES, PRODUCTION)

    result = run('--dry-run')

    assert result.returncode == 0, result.stdout + result.stderr
    assert lamp01_codes() == LAMP01_CODES
    assert applied() == []
    latest = (run_dir / 'latest').resolve()
    assert latest.name.endswith('-dry-run')
    assert 'retire;26-AAAA-AAAA' in (latest / STEM / 'lamp01.csv').read_text()


def test_flat_layout_and_oldest_first(workspace):
    run, file_drop, lamp01_codes, _, _, _, applied = workspace
    newer = 'beneficiaires-suppression-1-2026-12-08T09-00-00'
    older = 'beneficiaires-suppression-1-2026-12-06T09-00-00'
    file_drop(newer, ['26-AAAA-AAAA'], ['supprime;26-AAAA-AAAA'])
    file_drop(older, ['26-EEEE-EEEE'], ['supprime;26-EEEE-EEEE'], layout='flat')

    result = run()

    assert result.returncode == 0, result.stdout + result.stderr
    assert [line[0] for line in applied()] == [older, newer]
    assert lamp01_codes() == ['26-BBBB-BBBB', '26-CCCC-CCCC', '26-DDDD-DDDD']


def test_only_inscrits_left_records_without_touching_lamp01(workspace):
    run, file_drop, lamp01_codes, _, _, _, applied = workspace
    stem = 'beneficiaires-suppression-1-2026-12-07T11-00-00'
    file_drop(stem, ['26-CCCC-CCCC'], ['inscrit;26-CCCC-CCCC'])

    result = run()

    assert result.returncode == 0, result.stdout + result.stderr
    assert lamp01_codes() == LAMP01_CODES
    [(name, _, removed, absent, kept)] = applied()
    assert (name, removed, absent, kept) == (stem, '0', '0', '1')


@pytest.mark.parametrize('production, log', [
    (None, True),
    ([line for line in PRODUCTION if 'AAAA' not in line], True),
    (PRODUCTION + ['supprime;26-AAAA-AAAA'], True),
    (PRODUCTION, False),
], ids=['no-production-section', 'code-without-status', 'code-twice', 'log-missing'])
def test_unreadable_drop_stops_before_lamp01_and_is_retried(workspace, production, log):
    run, file_drop, lamp01_codes, _, run_dir, drop_dir, applied = workspace
    newer = 'beneficiaires-suppression-1-2026-12-08T09-00-00'
    file_drop(STEM, CODES, production or [], log=log)
    if production is None:
        log_path = drop_dir / 'succes' / STEM / f'{STEM}.log'
        log_path.write_text(log_path.read_text().replace('--- PRODUCTION', '--- PROD'))
    file_drop(newer, ['26-EEEE-EEEE'], ['supprime;26-EEEE-EEEE'])

    result = run()

    assert result.returncode != 0
    assert lamp01_codes() == LAMP01_CODES
    assert applied() == []
    assert '  echec  ' in (run_dir / 'passages.log').read_text()

    # Fixed by hand: the next run applies both, oldest first.
    (drop_dir / 'succes' / STEM / f'{STEM}.log').write_text(ate_log(STEM, PRODUCTION))
    rerun = run()

    assert rerun.returncode == 0, rerun.stdout + rerun.stderr
    assert [line[0] for line in applied()] == [STEM, newer]
    assert lamp01_codes() == ['26-CCCC-CCCC', '26-DDDD-DDDD']


def test_skips_while_a_previous_run_holds_the_lock(workspace):
    run, file_drop, lamp01_codes, _, run_dir, _, applied = workspace
    file_drop(STEM, CODES, PRODUCTION)
    run_dir.mkdir()
    with open(run_dir / 'verrou', 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        result = run()

    assert result.returncode == 0, result.stdout + result.stderr
    assert lamp01_codes() == LAMP01_CODES
    assert 'ignore-verrou' in (run_dir / 'passages.log').read_text()
