"""Unit tests for diagnostic_cnaf_faux_positifs.

Run from data/: source .venv/bin/activate && pytest 2026/partners/franceconnect/test_diagnostic_cnaf_faux_positifs.py
"""

import csv
import json
import os
import stat

import pandas as pd
import pytest

import diagnostic_cnaf_faux_positifs as diag
from test_cnaf_enrichment_lib import _candidate, _cnaf, _psp


def _write(path, rows, columns, quoting=csv.QUOTE_MINIMAL):
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows, columns=columns).to_csv(path, sep=';', index=False, quoting=quoting)


def write_run(root, name, psp=(), apparies=(), non_apparies=(), complete=True):
    """One run folder as run_fc_pipeline.sh leaves it once the matching ran."""
    run = root / name
    _write(run / 'fc_2026_clean.csv', [_psp(r) for r in psp],
           diag.enrichment.CNAF_EXPORT_INPUT_COLUMNS, csv.QUOTE_ALL)
    _write(run / 'fc_2026_match_candidates.csv', [_candidate(r) for r in psp],
           diag.fc.MATCH_COLUMNS)
    if complete:
        _write(run / 'fc_2026_confirmed.csv', list(apparies), ['eligibility_result_id', 'id_psp'])
        _write(run / 'fc_2026_non_apparies_ids.csv', [[r] for r in non_apparies],
               ['eligibility_result_id'])
    return run


def test_collect_runs_keeps_each_beneficiary_last_run(tmp_path):
    first = write_run(tmp_path, '2026-11-01T06-00-00', psp=['r1', 'r3'],
                      apparies=[['r1', 'PSP-1'], ['r3', 'PSP-3']])
    write_run(tmp_path, '2026-11-01T06-30-00', psp=['r1', 'r2', 'r3'],
              apparies=[['r1', 'PSP-1']], non_apparies=['r2', 'r3'])
    write_run(tmp_path, '2026-11-01T07-00-00', psp=['r4'], complete=False)
    (tmp_path / 'latest').symlink_to(first.name)
    (tmp_path / 'diagnostic-cnaf-2026-11-02T08-00-00').mkdir()

    df_psp, df_candidates, df_apparies = diag.collect_runs(tmp_path)

    assert sorted(df_psp['eligibility_result_id']) == ['r1', 'r2', 'r3']
    assert set(df_psp['passage']) == {'2026-11-01T06-30-00'}
    assert sorted(df_candidates['eligibility_result_id']) == ['r1', 'r2', 'r3']
    # r3, matched by the first run only, was judged again and left unmatched by the second
    assert df_apparies.values.tolist() == [['r1', 'PSP-1']]


def _report(eligibility_result_id, verdict, id_psp_en_base=''):
    return {'eligibility_result_id': eligibility_result_id, 'verdict': verdict,
            'id_psp_en_base': id_psp_en_base}


def test_classify_sorts_every_case():
    report = pd.DataFrame([
        _report('a', 'unique', 'PSP-2|PSP-1'),
        _report('b', 'unique', 'PSP-7'),
        _report('c', 'unique'),
        _report('d', 'ambigu'),
        _report('e', 'aucun'),
        _report('f', 'unique', 'PSP-8'),
        _report('g', 'unique'),
        _report('h', 'ambigu'),
    ])
    apparies = pd.DataFrame([['a', 'PSP-1'], ['b', 'PSP-1'], ['c', 'PSP-1'], ['d', 'PSP-1'],
                             ['e', 'PSP-1']], columns=['eligibility_result_id', 'id_psp'])

    df = diag.classify(report, apparies).set_index('eligibility_result_id')

    assert df['categorie'].to_dict() == {
        'a': 'concorde', 'b': 'faux_positif', 'c': 'apparie_ligne_sans_code',
        'd': 'apparie_ambigu', 'e': 'apparie_aucun', 'f': 'doublon_probable', 'g': 'complete',
        'h': 'ambigu'}
    summary = diag.summarize(df.reset_index())
    assert summary['taux_faux_positifs'] == 0.5
    assert summary['appariés'] == 5


@pytest.mark.parametrize('id_psp_en_base, categorie', [('PSP-1', 'concorde'),
                                                       ('PSP-7', 'faux_positif')])
def test_diagnose_compares_the_cnaf_link_with_the_matched_code(id_psp_en_base, categorie):
    df_psp = pd.DataFrame([_psp('r1') | {'passage': 'p'}])
    df_candidates = pd.DataFrame([_candidate('r1') | {'passage': 'p'}])
    apparies = pd.DataFrame([['r1', 'PSP-1']], columns=['eligibility_result_id', 'id_psp'])
    cnaf = pd.DataFrame([_cnaf(deja_en_base='t', id_psp_en_base=id_psp_en_base)])

    df = diag.diagnose(df_psp, df_candidates, apparies, cnaf)

    assert df.loc[0, 'categorie'] == categorie
    assert diag.summarize(df)[categorie] == 1


def test_diagnose_flags_a_non_matched_child_already_coded():
    df_psp = pd.DataFrame([_psp('r1') | {'passage': 'p'}, _psp('r2', organisme='MSA') | {'passage': 'p'}])
    df_candidates = pd.DataFrame([_candidate('r1') | {'passage': 'p'},
                                  _candidate('r2') | {'passage': 'p'}])
    apparies = pd.DataFrame(columns=['eligibility_result_id', 'id_psp'])
    cnaf = pd.DataFrame([_cnaf(deja_en_base='t', id_psp_en_base='PSP-1')])

    df = diag.diagnose(df_psp, df_candidates, apparies, cnaf)
    summary = diag.summarize(df)

    # the MSA row is never tried
    assert df[['eligibility_result_id', 'categorie']].values.tolist() == [['r1', 'doublon_probable']]
    assert df.loc[0, ['fc_prenom', 'cnaf_prenom']].tolist() == ['QUORVANE ELI', 'QUORVANE']
    assert summary['taux_faux_positifs'] is None


def test_main_writes_the_review_and_prints_counts_only(tmp_path, monkeypatch, capsys):
    run_root = tmp_path / 'run'
    write_run(run_root, '2026-11-01T06-00-00', psp=['r1'], non_apparies=['r1'])
    cnaf_csv = tmp_path / 'cnaf.csv'
    _write(cnaf_csv, [_cnaf(deja_en_base='t', id_psp_en_base='PSP-1')], list(_cnaf()))
    codes_csv = tmp_path / 'codes.csv'
    _write(codes_csv, [_code('PSP-1', created_at_utc='2026-09-01T08:00:00')], CODE_COLUMNS)
    # Stands for psql: writes each export where the real one would, from the folder it runs in
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    fake = bin_dir / 'psql'
    fake.write_text(f"""#!/bin/sh
cat > /dev/null
case "$*" in
  *out=cnaf_candidats.csv*) test -f fc_2026_non_apparies.csv && cp {cnaf_csv} cnaf_candidats.csv ;;
  *out=codes_beneficiaires.csv*) test -f codes.csv && cp {codes_csv} codes_beneficiaires.csv ;;
esac
""")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv('PATH', f"{bin_dir}{os.pathsep}{os.environ['PATH']}")

    assert diag.main(['--run-dir', str(run_root)]) == 0

    summary = json.loads(capsys.readouterr().out)
    assert summary['doublon_probable'] == 1
    assert summary['doublon_probable_manque'] == 1
    assert 'VORTAPIX' not in json.dumps(summary)
    dossier = next(run_root.glob('diagnostic-cnaf-*'))
    assert (dossier / 'codes.csv').read_text().split() == ['id_psp', 'PSP-1']
    revue = pd.read_csv(dossier / 'revue.csv', sep=';', dtype=str)
    assert revue[['eligibility_result_id', 'categorie', 'detail', 'id_psp_en_base']].values.tolist() == [
        ['r1', 'doublon_probable', 'doublon_probable_manque', 'PSP-1']]


CODE_COLUMNS = ['id_psp', 'nom', 'prenom', 'date_naissance', 'created_at_utc']


def _code(id_psp, **overrides):
    """A beneficiaires row as CODES_SQL exports it."""
    return {'id_psp': id_psp, 'nom': 'VORTAPIX', 'prenom': 'QUORVANE', 'date_naissance': '2012-02-03',
            'created_at_utc': '2026-09-01T08:00:00'} | overrides


def _classified(*rows):
    columns = ['eligibility_result_id', 'categorie', 'id_psp_apparie', 'id_psp_en_base', 'passage']
    return pd.DataFrame(rows, columns=columns)


def test_refine_tells_a_child_with_two_codes_from_another_child():
    df = _classified(['a', 'faux_positif', 'PSP-FC', 'PSP-1', 'p'],
                     ['b', 'faux_positif', 'PSP-FC2', 'PSP-2', 'p'],
                     ['c', 'faux_positif', 'PSP-FC3', 'PSP-3', 'p'],
                     ['d', 'concorde', 'PSP-4', 'PSP-4', 'p'])
    codes = pd.DataFrame([
        # FranceConnect wrote every prénom of the état civil, the CNAF one
        _code('PSP-FC', prenom='QUORVANE ELI'), _code('PSP-1'),
        _code('PSP-FC2', prenom='BRELINOX'), _code('PSP-2'),
        _code('PSP-3'),
    ], columns=CODE_COLUMNS)

    assert diag.codes_to_read(df) == ['PSP-1', 'PSP-2', 'PSP-3', 'PSP-FC', 'PSP-FC2', 'PSP-FC3']
    refined = diag.refine(df, codes).set_index('eligibility_result_id')

    assert refined['detail'].to_dict() == {
        'a': 'faux_positif_meme_enfant', 'b': 'faux_positif_autre_enfant',
        'c': 'faux_positif_code_introuvable', 'd': ''}
    assert refined.loc['a', 'code_apparie_prenom'] == 'QUORVANE ELI'


def test_refine_any_code_of_the_same_child_settles_it():
    df = _classified(['a', 'faux_positif', 'PSP-FC', 'PSP-9|PSP-1', 'p'])
    codes = pd.DataFrame([_code('PSP-FC'), _code('PSP-9', date_naissance='2012-02-04'), _code('PSP-1')],
                         columns=CODE_COLUMNS)

    assert diag.refine(df, codes).loc[0, 'detail'] == 'faux_positif_meme_enfant'


def test_refine_dates_the_existing_code_against_the_run():
    # the cron names its runs in Paris time: 06:00 there is 05:00 UTC in November
    passage = '2026-11-01T06-00-00'
    df = _classified(['a', 'doublon_probable', '', 'PSP-1|PSP-2', passage],
                     ['b', 'doublon_probable', '', 'PSP-3', passage],
                     ['c', 'doublon_probable', '', 'PSP-4', passage])
    codes = pd.DataFrame([_code('PSP-1', created_at_utc='2026-11-01T05:30:00'),
                          _code('PSP-2', created_at_utc='2026-11-01T04:59:00'),
                          _code('PSP-3', created_at_utc='2026-11-01T05:30:00'),
                          _code('PSP-4', created_at_utc='')], columns=CODE_COLUMNS)

    refined = diag.refine(df, codes).set_index('eligibility_result_id')

    assert refined['detail'].to_dict() == {'a': 'doublon_probable_manque',
                                           'b': 'doublon_probable_posterieur',
                                           'c': 'doublon_probable_date_inconnue'}
    summary = diag.summarize(refined.reset_index().assign(verdict='unique'))
    assert summary['doublon_probable_posterieur'] == 1


def test_summarize_rates_only_the_other_children_as_false_positives():
    df = _classified(['a', 'concorde', 'PSP-1', 'PSP-1', 'p'],
                     ['b', 'concorde', 'PSP-2', 'PSP-2', 'p'],
                     ['c', 'faux_positif', 'PSP-FC', 'PSP-3', 'p'],
                     ['d', 'faux_positif', 'PSP-FC2', 'PSP-4', 'p'])
    df['detail'] = ['', '', 'faux_positif_meme_enfant', 'faux_positif_autre_enfant']

    summary = diag.summarize(df)

    assert summary['taux_faux_positifs'] == 0.5
    assert summary['taux_faux_positifs_autre_enfant'] == 0.25
