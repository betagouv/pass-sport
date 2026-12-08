"""Mesure, sur les passages passés de la cron, si le complément CNAF rendrait un mauvais code.

Avant de laisser enrich-cnaf REDONNER le code existant d'un enfant que match_beneficiaires.sql
a manqué (au lieu de lui en fabriquer un second), il faut savoir si son matching, plus souple,
pointe vers un autre enfant que le bon. Chaque dossier run/<passage>/ garde l'identité
FranceConnect (fc_2026_match_candidates.csv) et le code que match_beneficiaires.sql a trouvé
(fc_2026_confirmed.csv) : c'est la vérité terrain. On y rejoue export_cnaf_candidats.sql et
cnaf_enrichment_lib.match_cnaf, puis on compare.

Appariés par match_beneficiaires.sql (code connu) :
  concorde                 le complément retrouve le même code
  faux_positif             le complément pointe vers un AUTRE code, détaillé dans `detail` :
                             meme_enfant     les deux codes portent le même enfant (même date de
                                             naissance, noms et prénoms inclus l'un dans l'autre) :
                                             il avait déjà deux codes, le complément ne se trompe pas
                             autre_enfant    un autre enfant : l'option 1 se tromperait
                             code_introuvable  un des codes n'est plus dans beneficiaires
  apparie_ligne_sans_code  le complément retient une ligne CNAF sans code en base
  apparie_ambigu / apparie_aucun
Non appariés (un code neuf leur a été fabriqué) :
  doublon_probable         le complément les relie à un code existant : ce que l'option 1
                           leur aurait redonné, à relire à la main. `detail` :
                             manque          le code existait avant le passage :
                                             match_beneficiaires.sql l'a manqué
                             posterieur      le code a été créé après le passage (un fichier
                                             partenaire injecté plus tard) : rien à retrouver alors
                             date_inconnue   created_at vide
  complete / ambigu / aucun

Lancé sur le lamp, depuis data/, contre la base que lit la cron (variables PG* de psql) :

  source .venv/bin/activate
  read -rsp 'LAMP_DB_PASSWORD : ' PGPASSWORD && export PGPASSWORD && echo
  PGHOST=127.0.0.1 PGPORT=55432 PGUSER=u_passsport PGDATABASE=passsport \\
    python 2026/partners/franceconnect/diagnostic_cnaf_faux_positifs.py

Les comptes sortent sur la sortie standard, sans aucune donnée nominative. Les fichiers
nominatifs (rapport.csv, revue.csv) restent dans run/diagnostic-cnaf-<horodatage>/, gitignoré.
"""

import argparse
import csv
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

FC_DIR = Path(__file__).resolve().parent
PARTNERS_DIR = FC_DIR.parent
DATA_DIR = PARTNERS_DIR.parent.parent

for _root in (DATA_DIR, PARTNERS_DIR, FC_DIR):
    if str(_root) not in sys.path:
        sys.path.insert(0, str(_root))

import clean_fc_lib as fc  # noqa: E402
import cnaf_enrichment_lib as enrichment  # noqa: E402
import cnaf_matricule_fc_lca_matching as matching  # noqa: E402

RUN_NAME = re.compile(r'^\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2}$')
EXPORT_SQL = FC_DIR / 'export_cnaf_candidats.sql'

CATEGORIES = [
    'concorde', 'faux_positif', 'apparie_ligne_sans_code', 'apparie_ambigu', 'apparie_aucun',
    'doublon_probable', 'complete', 'ambigu', 'aucun',
]
A_RELIRE = ['faux_positif', 'doublon_probable', 'apparie_ligne_sans_code']
DETAILS = [
    'faux_positif_meme_enfant', 'faux_positif_autre_enfant', 'faux_positif_code_introuvable',
    'doublon_probable_manque', 'doublon_probable_posterieur', 'doublon_probable_date_inconnue',
]
# Run folders are named after the cron's local clock
RUN_TIMEZONE = ZoneInfo('Europe/Paris')

# The beneficiaires rows of the codes listed in codes.csv, read from the folder psql runs in
CODES_SQL = r"""
create temp table diag_codes (id_psp text primary key);
\copy diag_codes (id_psp) from 'codes.csv' with (format csv, header match)
\o :out
copy (
	select b.id_psp, b.nom, b.prenom, to_char(b.date_naissance::date, 'YYYY-MM-DD') as date_naissance,
	       to_char(b.created_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS') as created_at_utc
	from public.beneficiaires b
	join diag_codes d using (id_psp)
) to stdout with (format csv, header, delimiter ';');
\o
"""


def _read(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, sep=';', encoding='utf-8', dtype=str, keep_default_na=False)


def collect_runs(run_root: Path) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """The cleaned rows, match candidates and matched codes of every run that reached the matching.

    A beneficiary seen by several runs (a run failed after the matching, a dry run) keeps the
    last one. Returns (df_psp, df_candidates, df_apparies), each with a `passage` column.
    """
    psp, candidates, apparies = [], [], []
    runs = sorted(d for d in run_root.iterdir()
                  if d.is_dir() and not d.is_symlink() and RUN_NAME.match(d.name))
    for run in runs:
        files = [run / name for name in ('fc_2026_clean.csv', 'fc_2026_match_candidates.csv',
                                          'fc_2026_confirmed.csv', 'fc_2026_non_apparies_ids.csv')]
        if not all(f.is_file() for f in files):
            continue
        psp.append(_read(files[0]).reindex(columns=enrichment.CNAF_EXPORT_INPUT_COLUMNS,
                                           fill_value='').assign(passage=run.name))
        candidates.append(_read(files[1]).reindex(columns=fc.MATCH_COLUMNS, fill_value='')
                          .assign(passage=run.name))
        apparies.append(_read(files[2])[['eligibility_result_id', 'id_psp']].assign(passage=run.name))

    def last(frames, columns):
        if not frames:
            return pd.DataFrame(columns=[*columns, 'passage'])
        return pd.concat(frames, ignore_index=True).drop_duplicates(
            'eligibility_result_id', keep='last', ignore_index=True)

    df_psp = last(psp, enrichment.CNAF_EXPORT_INPUT_COLUMNS)
    df_candidates = last(candidates, fc.MATCH_COLUMNS)
    df_apparies = last(apparies, ['eligibility_result_id', 'id_psp'])
    # A beneficiary matched by an earlier run but re-extracted later is judged by its last run
    passage_final = df_psp.set_index('eligibility_result_id')['passage']
    df_apparies = df_apparies[
        df_apparies['passage'] == df_apparies['eligibility_result_id'].map(passage_final)]
    return df_psp, df_candidates, df_apparies.drop(columns='passage')


def classify(report: pd.DataFrame, df_apparies: pd.DataFrame) -> pd.DataFrame:
    """report (cnaf_enrichment_lib.match_cnaf) plus id_psp_apparie and categorie."""
    df = report.merge(df_apparies.rename(columns={'id_psp': 'id_psp_apparie'}),
                      on='eligibility_result_id', how='left')
    df['id_psp_apparie'] = df['id_psp_apparie'].fillna('')
    codes = df['id_psp_en_base'].fillna('').str.split('|').map(lambda c: {x for x in c if x})
    apparie = df['id_psp_apparie'] != ''
    unique = df['verdict'] == 'unique'
    en_base = codes.map(bool)
    concorde = pd.Series([a in c for a, c in zip(df['id_psp_apparie'], codes)], index=df.index)

    df['categorie'] = df['verdict']
    df.loc[apparie, 'categorie'] = 'apparie_' + df.loc[apparie, 'verdict']
    df.loc[apparie & unique & ~en_base, 'categorie'] = 'apparie_ligne_sans_code'
    df.loc[apparie & unique & en_base, 'categorie'] = 'faux_positif'
    df.loc[apparie & unique & concorde, 'categorie'] = 'concorde'
    df.loc[~apparie & unique & en_base, 'categorie'] = 'doublon_probable'
    df.loc[~apparie & unique & ~en_base, 'categorie'] = 'complete'
    return df


def _codes(df: pd.DataFrame) -> pd.Series:
    return df['id_psp_en_base'].fillna('').str.split('|').map(lambda c: [x for x in c if x])


def codes_to_read(df: pd.DataFrame) -> list[str]:
    """The codes whose beneficiaires row refine() needs: both sides of each faux_positif, and
    the existing codes of each doublon_probable."""
    faux = df['categorie'] == 'faux_positif'
    doublon = df['categorie'] == 'doublon_probable'
    codes = pd.concat([df.loc[faux, 'id_psp_apparie'], _codes(df[faux | doublon]).explode()])
    return sorted(set(codes.dropna()) - {''})


def _same_child(a: pd.DataFrame, b: pd.DataFrame) -> pd.Series:
    """Same birthdate, and each nom and prénom included in the other one way or the other:
    a FranceConnect code carries every prénom of the état civil, the CNAF only one."""
    def inclus(x, y):
        return matching.prenoms_inclus(x, y) | matching.prenoms_inclus(y, x)
    return pd.Series((a['date_naissance'].values == b['date_naissance'].values)
                     & inclus(a['nom'], b['nom']).values & inclus(a['prenom'], b['prenom']).values,
                     index=a.index)


def _passage_utc(passage: str) -> pd.Timestamp:
    return pd.Timestamp(datetime.strptime(passage, '%Y-%m-%dT%H-%M-%S')
                        .replace(tzinfo=RUN_TIMEZONE)).tz_convert('UTC')


def refine(df: pd.DataFrame, df_codes: pd.DataFrame) -> pd.DataFrame:
    """classify()'s output plus `detail` and the identity of the codes compared.

    df_codes holds the beneficiaires rows of codes_to_read(df) (CODES_SQL's output).
    """
    df = df.copy()
    df['detail'] = ''
    codes = df_codes.drop_duplicates('id_psp').set_index('id_psp')
    created = pd.to_datetime(codes['created_at_utc'].replace('', None), utc=True)

    # One row per (beneficiary, existing code); `row` points back to df
    pairs = (df[['categorie', 'id_psp_apparie', 'passage']].assign(code=_codes(df))
             .explode('code').rename_axis('row').reset_index())
    pairs = pairs[pairs['code'].notna()].reset_index(drop=True)

    faux = pairs[pairs['categorie'] == 'faux_positif'].reset_index(drop=True)
    found = faux['code'].isin(codes.index) & faux['id_psp_apparie'].isin(codes.index)
    faux['detail'] = 'faux_positif_autre_enfant'
    faux.loc[~found, 'detail'] = 'faux_positif_code_introuvable'
    if found.any():
        known = faux[found]
        same = _same_child(codes.loc[known['id_psp_apparie']].reset_index(drop=True),
                           codes.loc[known['code']].reset_index(drop=True))
        faux.loc[known.index[same], 'detail'] = 'faux_positif_meme_enfant'
    # Any existing code of the same child settles it; a missing row only when nothing else does
    rank = {'faux_positif_meme_enfant': 0, 'faux_positif_autre_enfant': 1,
            'faux_positif_code_introuvable': 2}
    detail = faux.groupby('row')['detail'].agg(lambda d: min(d, key=rank.get))
    df.loc[detail.index, 'detail'] = detail

    doublons = pairs[pairs['categorie'] == 'doublon_probable']
    oldest = doublons.assign(created=doublons['code'].map(created)).groupby('row')['created'].min()
    passage = df.loc[oldest.index, 'passage'].map(_passage_utc)
    detail = pd.Series('doublon_probable_date_inconnue', index=oldest.index)
    detail[oldest.notna() & (oldest < passage)] = 'doublon_probable_manque'
    detail[oldest.notna() & (oldest >= passage)] = 'doublon_probable_posterieur'
    df.loc[detail.index, 'detail'] = detail

    apparie = codes.reindex(df['id_psp_apparie'])
    for column in ('nom', 'prenom', 'date_naissance', 'created_at_utc'):
        df[f'code_apparie_{column}'] = apparie[column].fillna('').values
    df['codes_en_base_created_at_utc'] = _codes(df).map(
        lambda c: '|'.join(codes['created_at_utc'].reindex(c).fillna('')))
    return df


def summarize(df: pd.DataFrame) -> dict:
    """Counts only: printable, no personal data."""
    counts = df['categorie'].value_counts().reindex(CATEGORIES, fill_value=0)
    details = df['detail'].value_counts().reindex(DETAILS, fill_value=0) \
        if 'detail' in df else pd.Series(dtype=int)
    verifiables = counts['concorde'] + counts['faux_positif']
    plusieurs_codes = df['id_psp_en_base'].fillna('').str.contains('|', regex=False)
    summary = {
        'beneficiaires_caf': len(df),
        'appariés': int((df['id_psp_apparie'] != '').sum()),
        **{c: int(n) for c, n in counts.items()},
        **{d: int(n) for d, n in details.items()},
        'taux_faux_positifs': round(counts['faux_positif'] / verifiables, 4) if verifiables else None,
        'doublon_probable_plusieurs_codes': int(
            (plusieurs_codes & (df['categorie'] == 'doublon_probable')).sum()),
    }
    if 'detail' in df and verifiables:
        summary['taux_faux_positifs_autre_enfant'] = round(
            details['faux_positif_autre_enfant'] / verifiables, 4)
    return summary


def diagnose(df_psp, df_candidates, df_apparies, df_cnaf_table) -> pd.DataFrame:
    """The CAF beneficiaries of the runs, classified."""
    caf_ids = df_psp.loc[enrichment.select_caf(df_psp), 'eligibility_result_id']
    candidates = df_candidates[df_candidates['eligibility_result_id'].isin(caf_ids)]
    report = enrichment.match_cnaf(candidates.drop(columns='passage', errors='ignore'),
                                   df_cnaf_table)
    return classify(report, df_apparies).merge(
        df_psp[['eligibility_result_id', 'passage']], on='eligibility_result_id', how='left')


def _psql(args, cwd, script=None):
    subprocess.run(['psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', *args], cwd=cwd, check=True,
                   input=script, text=True, stdout=subprocess.DEVNULL)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--run-dir', type=Path,
                        default=Path(os.environ.get('FC_RUN_DIR', FC_DIR / 'run')),
                        help='dossier des passages de la cron (défaut : FC_RUN_DIR, sinon run/)')
    parser.add_argument('--exercice', default=os.environ.get('FC_EXERCICE_ID', '5'))
    args = parser.parse_args(argv)

    os.umask(0o077)
    run_root = args.run_dir.resolve()
    df_psp, df_candidates, df_apparies = collect_runs(run_root)
    if df_psp.empty:
        print(f'aucun passage complet dans {run_root}', file=sys.stderr)
        return 1

    out = run_root / f"diagnostic-cnaf-{datetime.now():%Y-%m-%dT%H-%M-%S}"
    out.mkdir()
    df_psp[enrichment.CNAF_EXPORT_INPUT_COLUMNS].to_csv(
        out / 'fc_2026_non_apparies.csv', sep=';', index=False, encoding='utf-8',
        quoting=csv.QUOTE_ALL)
    # Same query as the cron, from the folder it reads fc_2026_non_apparies.csv from
    _psql(['-v', 'out=cnaf_candidats.csv', '-v', f'exercice={args.exercice}',
           '-f', str(EXPORT_SQL)], cwd=out)
    df = diagnose(df_psp, df_candidates, df_apparies, _read(out / 'cnaf_candidats.csv'))

    pd.DataFrame({'id_psp': codes_to_read(df)}).to_csv(out / 'codes.csv', index=False)
    _psql(['-v', 'out=codes_beneficiaires.csv', '-f', '-'], cwd=out, script=CODES_SQL)
    df = refine(df, _read(out / 'codes_beneficiaires.csv'))
    summary = summarize(df)

    df.to_csv(out / 'rapport.csv', sep=';', index=False, encoding='utf-8')
    df[df['categorie'].isin(A_RELIRE)].sort_values(['categorie', 'detail', 'passage']).to_csv(
        out / 'revue.csv', sep=';', index=False, encoding='utf-8')

    print(json.dumps(summary | {'dossier': str(out)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
