"""Export to the CNAF of its beneficiaries who activated their 2026 pass, with its own values.

    25_11_2026_export_cnaf_inscrits.py <inscrits-AAAA-MM-JJTHH-MM-SS.csv> \
        <lca_inscrits_sans_matricule.tsv> <fc_conjoints.csv>

The first input is the output of extraction_inscrits.sql (production LCA database, exercice 5,
inscriptions in state 1-4). The second one is the output of cnaf_matricule_fc_lca_matching_export.sql,
which gives the allocataire identity of the CAF beneficiaries without a matricule. The third
one is the output of cnaf_conjoints_fc_export.sql (FranceConnect worker database), which gives
the CAF's answer naming both allocataires of each household that got a code.
The two raw CNAF files come from data/.env:
- CNAF_PATHFILE_2026        the file clean_cnaf_1_before_qf_batch.ipynb reads
- CNAF_PATHFILE_10_06_2026  the AEEH file 10_06_2026_clean_cnaf_aeeh.ipynb reads

- Find each CAF inscrit again in the raw files (see cnaf_inscrits_lib):
  - with a matricule: on matricule + child nom, prenom and birthdate
  - without one: on the five identity fields of cnaf_matricule_fc_lca_matching, 'unique'
    verdicts only, the allocataire being the parent who FranceConnected or the conjoint
- Give every matched row the responsable du dossier of its household, found by matricule in the
  raw files (a non-AAH row first, then the first file): an AAH row first gets its own allocataire,
  the beneficiary, in its child columns (cnaf_inscrits_lib.reassocier_responsable)
- Write the matched rows of both kinds alike, with the CNAF's raw values without accents (CODORG
  zero-padded to 3 digits) and sorted by CODORG,
  to cnaf-<input file name>, without column names, between a PASSPORT;<date>;<heure> line
  stamped with the processing time and a FIN;<row count> line (cnaf_inscrits_lib.framed_csv)
- Write the identifiers of the inscrits that were not found, and why, to
  cnaf-non-retrouves-<timestamp>.csv, next to it
- Write the identifiers of the inscrits only their conjoint matched, with the matricule found,
  to cnaf-via-conjoint-<timestamp>.csv, next to it
"""

import os
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

# cnaf_inscrits_lib and clean_cnaf_lib sit next to this file, partners_lib one level up,
# clean_fc_lib in its franceconnect sibling, utils at the data/ root.
CNAF_DIR = Path(__file__).resolve().parent
PARTNERS_DIR = CNAF_DIR.parent
FRANCECONNECT_DIR = PARTNERS_DIR / 'franceconnect'
DATA_DIR = PARTNERS_DIR.parent.parent

for _root in (DATA_DIR, PARTNERS_DIR, FRANCECONNECT_DIR, CNAF_DIR):
    if str(_root) not in sys.path:
        sys.path.insert(0, str(_root))

import clean_cnaf_lib as cnaf  # noqa: E402
import clean_fc_lib  # noqa: E402
import cnaf_inscrits_lib as inscrits  # noqa: E402
import cnaf_matricule_fc_lca_matching as fc  # noqa: E402
import partners_lib as partners  # noqa: E402

ACTIVATED_ETATS = {'1', '2', '3', '4'}

INSCRITS_COLUMNS = [
    'inscription_id', 'beneficiaire_id', 'id_etat', 'id_psp', 'nom', 'prenom',
    'date_naissance', 'organisme', 'situation', 'allocataire_matricule',
]


def load_conjoints(path: Path) -> pd.DataFrame:
    """The conjoint of each code, resolved from the CAF's answer as the FranceConnect pipeline does."""
    df = pd.read_csv(path, dtype=str, keep_default_na=False, encoding='utf-8')
    df, _ = clean_fc_lib.resolve_allocataire_conjoint(df)
    df = df[(df['match-conjoint_nom_naissance'] != '') | (df['match-conjoint_nom_usage'] != '')]
    return df[inscrits.CONJOINT_COLUMNS].drop_duplicates(ignore_index=True)


def main() -> None:
    load_dotenv()
    # The files below carry identities.
    os.umask(0o007)

    if len(sys.argv) != 4:
        sys.exit(f"usage : {sys.argv[0]} <inscrits-AAAA-MM-JJTHH-MM-SS.csv> "
                 "<lca_inscrits_sans_matricule.tsv> <fc_conjoints.csv>")
    inscrits_filepath = Path(sys.argv[1])
    lca_sans_matricule_filepath = Path(sys.argv[2])
    conjoints_filepath = Path(sys.argv[3])

    cnaf_filepath = os.environ['CNAF_PATHFILE_2026']
    cnaf_aeeh_filepath = os.environ['CNAF_PATHFILE_10_06_2026']
    output_filepath = inscrits_filepath.with_name(f"cnaf-{inscrits_filepath.name}")
    timestamp = inscrits_filepath.name.removeprefix('inscrits-')
    unmatched_filepath = inscrits_filepath.with_name(f"cnaf-non-retrouves-{timestamp}")
    via_conjoint_filepath = inscrits_filepath.with_name(f"cnaf-via-conjoint-{timestamp}")

    # --- raw CNAF files
    df_first = cnaf.clean_raw_cnaf(cnaf.read_raw_cnaf_csv(cnaf_filepath))
    print(f"{len(df_first)} row(s) read from {cnaf_filepath}")

    df_aeeh = partners.strip_all_string_columns(cnaf.read_raw_cnaf_csv(
        cnaf_aeeh_filepath, columns=cnaf.CNAF_RAW_COLUMNS_10_06_2026, skiprows=1))
    print(f"{len(df_aeeh)} row(s) read from {cnaf_aeeh_filepath}")

    df_raw = inscrits.build_raw_candidates(df_first, df_aeeh)
    print(f"{len(df_raw)} distinct raw row(s) with a matricule and a child birthdate")
    df_fc_candidates = inscrits.build_fc_candidates(df_first, df_aeeh)
    df_responsables = inscrits.responsables_dossier(df_first, df_aeeh)
    print(f"{len(df_responsables)} household(s) with a responsable du dossier")

    # --- inscrits
    df_inscrits = pd.read_csv(inscrits_filepath, sep=';', dtype=str, keep_default_na=False,
                              encoding='utf-8')
    missing_columns = set(INSCRITS_COLUMNS) - set(df_inscrits.columns)
    assert not missing_columns, f"columns missing from {inscrits_filepath}: {sorted(missing_columns)}"
    assert set(df_inscrits['id_etat']) <= ACTIVATED_ETATS, \
        f"unexpected id_etat: {sorted(set(df_inscrits['id_etat']) - ACTIVATED_ETATS)}"
    print(f"{len(df_inscrits)} inscription(s) read from {inscrits_filepath}")

    df_avec = inscrits.select_cnaf_inscrits(df_inscrits)
    df_sans = inscrits.select_cnaf_inscrits_sans_matricule(df_inscrits)
    print(f"{len(df_avec) + len(df_sans)} CAF beneficiary(ies) to find in the raw files: "
          f"{len(df_avec)} with a matricule, {len(df_sans)} without")

    # --- match, with a matricule
    df_matched_avec, df_unmatched_avec, several_candidates_count = inscrits.match_inscrits(df_avec, df_raw)
    assert len(df_matched_avec) + len(df_unmatched_avec) == len(df_avec)

    print(f"\nWith a matricule: {len(df_matched_avec)} found, {len(df_unmatched_avec)} not found")
    if len(df_unmatched_avec):
        print(df_unmatched_avec['situation'].value_counts().to_string())
    print(f"{several_candidates_count} beneficiary(ies) matching several raw rows, "
          "the one with the same situation kept (first file on a tie)")

    # --- match, without a matricule
    df_lca = fc.load_lca(lca_sans_matricule_filepath)
    print(f"\n{len(df_lca)} beneficiary(ies) read from {lca_sans_matricule_filepath}")
    df_conjoints = load_conjoints(conjoints_filepath)
    print(f"{len(df_conjoints)} household conjoint(s) identified in {conjoints_filepath}, "
          f"{df_sans['id_psp'].isin(df_conjoints['id_psp']).sum()} of them for an inscrit without a matricule")

    df_matched_sans, df_unmatched_sans = inscrits.match_inscrits_sans_matricule(
        df_sans, df_lca, df_fc_candidates, df_conjoints)
    assert len(df_matched_sans) + len(df_unmatched_sans) == len(df_sans)

    print(f"Without a matricule: {len(df_matched_sans)} found ('unique' verdict), "
          f"{df_matched_sans['via_conjoint'].sum()} of them through the conjoint only, "
          f"{len(df_unmatched_sans)} not found")
    if len(df_unmatched_sans):
        print(df_unmatched_sans.groupby(['motif', 'situation']).size().to_string())

    # --- output
    df_matched = pd.concat([df_matched_avec, df_matched_sans], ignore_index=True)
    print(f"\n{len(df_matched)} beneficiary(ies) found in all, by raw file:")
    print(df_matched['fichier'].value_counts().sort_index()
          .rename(index={1: cnaf_filepath, 2: cnaf_aeeh_filepath}).to_string())

    df_matched, counts = inscrits.reassocier_responsable(df_matched, df_responsables)
    print(f"{counts['aah_completees']} AAH row(s) given their beneficiary in the child columns, "
          f"{counts['responsables_changes']} row(s) given another responsable du dossier than their own row's")

    df_output = inscrits.format_output(df_matched)
    duplicate_count = len(df_matched) - len(df_output)
    if duplicate_count:
        print(f"{duplicate_count} beneficiary(ies) sharing the very same raw row with another one, written once")

    assert (df_output['CODORG'] != '').all() and (df_output['MATRICULE'] != '').all()
    codorg_on_3_digits = df_output['CODORG'].str.fullmatch(r'\d{3}')
    assert codorg_on_3_digits.all(), \
        f"CODORG not on 3 digits: {sorted(set(df_output.loc[~codorg_on_3_digits, 'CODORG']))}"
    non_ascii = inscrits.non_ascii_values(df_output)
    assert not non_ascii, f"{len(non_ascii)} value(s) still not ASCII, e.g. {non_ascii[:5]}"

    output_filepath.write_text(inscrits.framed_csv(df_output, datetime.now()), encoding='utf-8')
    print(f"{len(df_output)} row(s) written to {output_filepath}")

    df_unmatched = pd.concat([df_unmatched_avec, df_unmatched_sans], ignore_index=True)
    df_unmatched.to_csv(unmatched_filepath, sep=';', index=False, encoding='utf-8')
    print(f"{len(df_unmatched)} identifier(s) of the inscrits not found written to {unmatched_filepath}")

    df_via_conjoint = inscrits.via_conjoint_report(df_sans, df_matched_sans)
    df_via_conjoint.to_csv(via_conjoint_filepath, sep=';', index=False, encoding='utf-8')
    print(f"{len(df_via_conjoint)} identifier(s) of the inscrits matched through their conjoint "
          f"written to {via_conjoint_filepath}")


if __name__ == '__main__':
    main()
