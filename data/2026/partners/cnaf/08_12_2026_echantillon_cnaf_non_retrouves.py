"""Sample of the 2026 CAF inscrits without a matricule found in neither raw CNAF file.

    run_echantillon_cnaf_non_retrouves.sh <cnaf-non-retrouves-AAAA-MM-JJTHH-MM-SS.csv>

The input is the cnaf-non-retrouves output of 25_11_2026_export_cnaf_inscrits.py: the export
already tried the identity matching of cnaf_matricule_fc_lca_matching on the activated inscrits
without a matricule. Its 'non retrouvé' rows had a matricule and are left out.

Without a matricule, the CAF only has identities to find these households. The FranceConnect
worker database gives, by pass Sport code (cnaf_non_retrouves_fc_export.sql), the identity the
parent FranceConnected with and the CAF's own quotient_familial answer: quotient, address, both
allocataires and the child. The launcher opens a Scalingo tunnel to it and hands its URL over in
FC_DATABASE_URL; psql runs the query.

1000 rows are drawn among the codes the worker knows, at least one per motif, the rest in
proportion (cnaf_inscrits_lib.sample_non_retrouves), with a fixed seed, in
cnaf_inscrits_lib.NON_RETROUVES_COLUMNS: the code and the situation of the inscription (QF, AEEH,
AAH), then what the worker knows. They are written without accents to
cnaf-echantillon-non-retrouves-<timestamp>.csv, next to the input.
"""

import io
import os
import re
import subprocess
import sys
from pathlib import Path

import pandas as pd

# cnaf_inscrits_lib and clean_cnaf_lib sit next to this file, partners_lib one level up,
# clean_fc_lib in its franceconnect sibling, utils at the data/ root.
CNAF_DIR = Path(__file__).resolve().parent
PARTNERS_DIR = CNAF_DIR.parent
FRANCECONNECT_DIR = PARTNERS_DIR / 'franceconnect'
DATA_DIR = PARTNERS_DIR.parent.parent

for _root in (DATA_DIR, PARTNERS_DIR, FRANCECONNECT_DIR, CNAF_DIR):
    if str(_root) not in sys.path:
        sys.path.insert(0, str(_root))

import cnaf_inscrits_lib as inscrits  # noqa: E402

WORKER_QUERY = CNAF_DIR / 'cnaf_non_retrouves_fc_export.sql'
# Checked before the codes go into a psql literal.
CODE_PATTERN = re.compile(r'\d{2}-[A-Z]{4}-[A-Z]{4}')


def fetch_worker_rows(database_url: str, codes: list) -> pd.DataFrame:
    """WORKER_QUERY's rows for codes. The codes go through psql's stdin, never its arguments."""
    invalid = [code for code in codes if not CODE_PATTERN.fullmatch(code)]
    assert not invalid, f"{len(invalid)} malformed code(s), e.g. {invalid[0]!r}"
    script = f"\\set codes '{{{','.join(codes)}}}'\n" + WORKER_QUERY.read_text(encoding='utf-8')
    result = subprocess.run(['psql', database_url, '-X', '-q', '-v', 'ON_ERROR_STOP=1'],
                            input=script, capture_output=True, text=True)
    if result.returncode != 0:
        sys.exit(f"psql failed ({result.returncode}): {result.stderr.strip()}")
    df = pd.read_csv(io.StringIO(result.stdout), dtype=str, keep_default_na=False)
    assert list(df.columns) == inscrits.WORKER_COLUMNS, f"unexpected columns: {list(df.columns)}"
    return df


def main() -> None:
    # The files below carry identities.
    os.umask(0o007)

    if len(sys.argv) != 2:
        sys.exit(f"usage : {sys.argv[0]} <cnaf-non-retrouves-AAAA-MM-JJTHH-MM-SS.csv>")
    database_url = os.environ.get('FC_DATABASE_URL')
    if not database_url:
        sys.exit("FC_DATABASE_URL missing: run this through run_echantillon_cnaf_non_retrouves.sh")
    unmatched_filepath = Path(sys.argv[1])
    timestamp = unmatched_filepath.name.removeprefix('cnaf-non-retrouves-')
    output_filepath = unmatched_filepath.with_name(f"cnaf-echantillon-non-retrouves-{timestamp}")

    df_unmatched = pd.read_csv(unmatched_filepath, sep=';', dtype=str, keep_default_na=False,
                               encoding='utf-8')
    assert list(df_unmatched.columns) == inscrits.UNMATCHED_COLUMNS, \
        f"unexpected columns in {unmatched_filepath}: {list(df_unmatched.columns)}"
    avec_matricule = df_unmatched['motif'] == inscrits.MOTIF_NOT_FOUND
    print(f"{len(df_unmatched)} inscrit(s) not found read from {unmatched_filepath}, "
          f"{avec_matricule.sum()} of them with a matricule, left out")

    df_population = inscrits.non_retrouves_population(df_unmatched)
    print(f"{len(df_population)} distinct code(s) of inscrits without a matricule")

    df_worker = fetch_worker_rows(database_url, df_population['id_psp'].tolist())
    print(f"{len(df_worker)} of them found in the FranceConnect worker database, "
          f"{(df_worker['qf_fournisseur'] != '').sum()} with a quotient_familial answer")

    df_rows = inscrits.non_retrouves_rows(df_population, df_worker)
    print(f"\n{len(df_rows)} distinct row(s) to draw from, by motif:")
    print(df_rows['motif'].value_counts().to_string())

    df_sample = inscrits.sample_non_retrouves(df_rows)

    assert len(df_sample) == min(inscrits.SAMPLE_SIZE, len(df_rows))
    assert list(df_sample.columns) == inscrits.NON_RETROUVES_COLUMNS

    drawn = df_sample.merge(df_rows, on=inscrits.NON_RETROUVES_COLUMNS)['motif']
    print("\nRows drawn by motif (out of the population's):")
    print(pd.DataFrame({
        'echantillon': drawn.value_counts(),
        'population': df_rows['motif'].value_counts(),
    }).to_string())

    print("\nRows drawn by situation:")
    print(df_sample['situation'].value_counts().to_string())

    print("\nFilled fields in the sample:")
    print((df_sample != '').sum().to_string())

    df_sample = inscrits.unaccent_columns(df_sample)
    non_ascii = inscrits.non_ascii_values(df_sample)
    assert not non_ascii, f"{len(non_ascii)} value(s) still not ASCII, e.g. {non_ascii[:5]}"

    df_sample.to_csv(output_filepath, sep=';', index=False, encoding='utf-8')
    print(f"\n{len(df_sample)} row(s) written to {output_filepath}")


if __name__ == '__main__':
    main()
