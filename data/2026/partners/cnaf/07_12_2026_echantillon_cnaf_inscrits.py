"""Sample of the CNAF export of the 2026 inscrits: 1000 beneficiaries, at least one per caisse.

    07_12_2026_echantillon_cnaf_inscrits.py <cnaf-inscrits-AAAA-MM-JJTHH-MM-SS.csv>

The input is the output of 25_11_2026_export_cnaf_inscrits.py. Every CODORG gets one row, the
rest is shared in proportion to each caisse's size (cnaf_inscrits_lib.sample_output), with a
fixed seed so the draw can be reproduced. The sample keeps the export's columns and its sort by
CODORG, and is written to cnaf-echantillon-<timestamp>.csv, next to the input.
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


def main() -> None:
    # The files below carry identities.
    os.umask(0o007)

    if len(sys.argv) != 2:
        sys.exit(f"usage : {sys.argv[0]} <cnaf-inscrits-AAAA-MM-JJTHH-MM-SS.csv>")
    export_filepath = Path(sys.argv[1])
    timestamp = export_filepath.name.removeprefix('cnaf-inscrits-')
    output_filepath = export_filepath.with_name(f"cnaf-echantillon-{timestamp}")

    df_export = pd.read_csv(export_filepath, sep=';', dtype=str, keep_default_na=False,
                            encoding='utf-8')
    assert list(df_export.columns) == inscrits.OUTPUT_COLUMNS, \
        f"unexpected columns in {export_filepath}: {list(df_export.columns)}"
    caisses = set(df_export['CODORG'])
    print(f"{len(df_export)} row(s) read from {export_filepath}, {len(caisses)} caisse(s)")

    df_sample = inscrits.sample_output(df_export)

    assert len(df_sample) == min(inscrits.SAMPLE_SIZE, len(df_export))
    assert set(df_sample['CODORG']) == caisses

    print("\nRows drawn by CODORG (out of the export's):")
    print(pd.DataFrame({
        'echantillon': df_sample['CODORG'].value_counts(),
        'export': df_export['CODORG'].value_counts(),
    }).loc[df_sample['CODORG'].unique()].to_string())

    df_sample.to_csv(output_filepath, sep=';', index=False, encoding='utf-8')
    print(f"\n{len(df_sample)} row(s) written to {output_filepath}")


if __name__ == '__main__':
    main()
