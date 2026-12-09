"""Sample of the 2026 CAF inscrits without a matricule found in neither raw CNAF file.

    08_12_2026_echantillon_cnaf_non_retrouves.py <inscrits-AAAA-MM-JJTHH-MM-SS.csv> \
        <cnaf-non-retrouves-AAAA-MM-JJTHH-MM-SS.csv>

The inputs are the first input and the cnaf-non-retrouves output of
25_11_2026_export_cnaf_inscrits.py, which already tried the identity matching of
cnaf_matricule_fc_lca_matching on the inscrits without a matricule. Its 'non retrouvé' rows
had a matricule and are left out. 1000 rows are drawn, at least one per motif, the rest in
proportion (cnaf_inscrits_lib.sample_non_retrouves), with a fixed seed. The sample has the
columns of the export sent to the CNAF, CODORG and MATRICULE left empty, and is written to
cnaf-echantillon-non-retrouves-<timestamp>.csv, next to the second input.
"""

import os
import sys
from pathlib import Path

import pandas as pd

# cnaf_inscrits_lib and clean_cnaf_lib sit next to this file, partners_lib one level up,
# utils at the data/ root.
CNAF_DIR = Path(__file__).resolve().parent
PARTNERS_DIR = CNAF_DIR.parent
DATA_DIR = PARTNERS_DIR.parent.parent

for _root in (DATA_DIR, PARTNERS_DIR, CNAF_DIR):
    if str(_root) not in sys.path:
        sys.path.insert(0, str(_root))

import cnaf_inscrits_lib as inscrits  # noqa: E402
from utils.data_utils import require_columns  # noqa: E402

INSCRITS_COLUMNS = [
    'beneficiaire_id', 'nom', 'prenom', 'date_naissance', 'genre', 'organisme',
    'allocataire_matricule', 'allocataire_nom', 'allocataire_prenom', 'allocataire_date_naissance',
]


def _read(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, sep=';', dtype=str, keep_default_na=False, encoding='utf-8')


def main() -> None:
    # The files below carry identities.
    os.umask(0o007)

    if len(sys.argv) != 3:
        sys.exit(f"usage : {sys.argv[0]} <inscrits-AAAA-MM-JJTHH-MM-SS.csv> "
                 "<cnaf-non-retrouves-AAAA-MM-JJTHH-MM-SS.csv>")
    inscrits_filepath = Path(sys.argv[1])
    unmatched_filepath = Path(sys.argv[2])
    timestamp = unmatched_filepath.name.removeprefix('cnaf-non-retrouves-')
    output_filepath = unmatched_filepath.with_name(f"cnaf-echantillon-non-retrouves-{timestamp}")

    df_inscrits = _read(inscrits_filepath)
    require_columns(INSCRITS_COLUMNS, df_inscrits)
    print(f"{len(df_inscrits)} inscription(s) read from {inscrits_filepath}")

    df_unmatched = _read(unmatched_filepath)
    assert list(df_unmatched.columns) == inscrits.UNMATCHED_COLUMNS, \
        f"unexpected columns in {unmatched_filepath}: {list(df_unmatched.columns)}"
    avec_matricule = df_unmatched['motif'] == inscrits.MOTIF_NOT_FOUND
    print(f"{len(df_unmatched)} inscrit(s) not found read from {unmatched_filepath}, "
          f"{avec_matricule.sum()} of them with a matricule, left out")

    df_rows = inscrits.non_retrouves_rows(df_inscrits, df_unmatched)
    print(f"\n{len(df_rows)} distinct inscrit(s) without a matricule to draw from, by motif:")
    print(df_rows['motif'].value_counts().to_string())

    df_sample = inscrits.sample_non_retrouves(df_rows)

    assert len(df_sample) == min(inscrits.SAMPLE_SIZE, len(df_rows))
    assert list(df_sample.columns) == inscrits.OUTPUT_COLUMNS

    drawn = df_sample.merge(df_rows.rename(columns={'NOMENF': 'NOM_BENEF'}),
                            on=inscrits.OUTPUT_COLUMNS)['motif']
    print("\nRows drawn by motif (out of the population's):")
    print(pd.DataFrame({
        'echantillon': drawn.value_counts(),
        'population': df_rows['motif'].value_counts(),
    }).to_string())

    df_sample.to_csv(output_filepath, sep=';', index=False, encoding='utf-8')
    print(f"\n{len(df_sample)} row(s) written to {output_filepath}")


if __name__ == '__main__':
    main()
