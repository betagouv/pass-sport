"""Write both raw 2026 CNAF files as the CSV of lamp01's cnaf_fichiers_bruts table.

    export_cnaf_fichiers_bruts.py <cnaf_fichiers_bruts.csv | ->

The FranceConnect cron completes its new CAF codes with the matricule, code organisme and
address of the CNAF row its child matches (franceconnect/export_cnaf_candidats.sql). It reads
them from lamp01 rather than from the files, which are too big to read on every run. Run once,
and again whenever the CNAF files change, piped into the load so that no CSV lands on the
lamp's disk (the counts go to standard error):

    python export_cnaf_fichiers_bruts.py - | psql "$LAMP_DATABASE_URL" -1 -v ON_ERROR_STOP=1 \
        -f lamp01/load_cnaf_fichiers_bruts.sql

Only the rows that can change a verdict or a completion are written (cnaf_inscrits_lib.to_cnaf_table).

The two files come from data/.env, read as 25_11_2026_export_cnaf_inscrits.py reads them:
- CNAF_PATHFILE_2026        the file clean_cnaf_1_before_qf_batch.ipynb reads
- CNAF_PATHFILE_10_06_2026  the AEEH file 10_06_2026_clean_cnaf_aeeh.ipynb reads
"""

import csv
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

CNAF_DIR = Path(__file__).resolve().parent
PARTNERS_DIR = CNAF_DIR.parent
DATA_DIR = PARTNERS_DIR.parent.parent

for _root in (DATA_DIR, PARTNERS_DIR, CNAF_DIR):
    if str(_root) not in sys.path:
        sys.path.insert(0, str(_root))

import clean_cnaf_lib as cnaf  # noqa: E402
import cnaf_inscrits_lib as inscrits  # noqa: E402
import partners_lib as partners  # noqa: E402


def main() -> None:
    load_dotenv(DATA_DIR / '.env')
    # The CSV carries identities.
    os.umask(0o007)

    if len(sys.argv) != 2:
        sys.exit(f"usage : {sys.argv[0]} <cnaf_fichiers_bruts.csv | ->")
    # '-' writes the CSV on standard output, to pipe it into psql without a file on the lamp's disk
    output = sys.stdout if sys.argv[1] == '-' else Path(sys.argv[1])

    def log(message: str) -> None:
        print(message, file=sys.stderr)

    df_first = cnaf.clean_raw_cnaf(cnaf.read_raw_cnaf_csv(os.environ['CNAF_PATHFILE_2026']))
    df_aeeh = partners.strip_all_string_columns(cnaf.read_raw_cnaf_csv(
        os.environ['CNAF_PATHFILE_10_06_2026'], columns=cnaf.CNAF_RAW_COLUMNS_10_06_2026,
        skiprows=1))
    log(f"{len(df_first)} lignes dans le fichier principal, {len(df_aeeh)} dans le fichier AEEH")

    df_candidates = inscrits.build_fc_candidates(df_first, df_aeeh)
    df_table, stats = inscrits.to_cnaf_table(df_candidates)
    # QUOTE_MINIMAL leaves an empty value unquoted, which COPY loads as NULL: it costs no space
    df_table.to_csv(output, sep=';', index=False, encoding='utf-8', quoting=csv.QUOTE_MINIMAL)

    log(f"{len(df_first) + len(df_aeeh) - len(df_candidates)} ligne(s) sans matricule écartée(s)")
    log(f"{stats['hors_fenetre_ou_sans_date']} ligne(s) née(s) hors de "
        f"{inscrits.TABLE_DOB_MIN} - {inscrits.TABLE_DOB_MAX} ou sans date lisible écartée(s)")
    log(f"{stats['doublons_entre_fichiers']} doublon(s) du fichier AEEH écarté(s)")
    log(f"{int((df_table['adresse_code_postal'] == '').sum())} ligne(s) gardée(s) sans code postal")
    log(df_table.groupby(['fichier', 'origine_selection']).size().to_string())
    log(f"\n{stats['gardees']} lignes écrites")


if __name__ == '__main__':
    main()
