"""Python steps of run_cnous_december_2026.sh: the CNOUS boursiers export of 2026-12-21.

    cnous_pipeline_december_2026.py clean   # 38-column export -> PSP rows + match candidates
    cnous_pipeline_december_2026.py codes   # set aside who lamp01 already knows, code the others

The export has 38 named columns in ISO-8859-1, not the 19 positional ones of the earlier
deliveries: it is brought to that shape, then cleaned as clean_cnous.ipynb does
(clean_cnous_lib.clean_cnous_rows). franceconnect/match_beneficiaires.sql runs between the two
steps, from the shell script.

Kept: « Radiation » = N and a birthdate, 2010-12-31 at the latest. The bourse statuses are only
reported. A boursier without an email gets a code too, the Link Mobility notebook leaves them out.
Of several prénoms, only the first is delivered.

Every path is an argument and must be absolute.

See test_cnous_pipeline_december_2026.py for the unit tests.
"""

import argparse
import csv
import sys
import uuid
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

RUN_CODE_DIR = Path(__file__).resolve().parent
CNOUS_DIR = RUN_CODE_DIR.parent
PARTNERS_DIR = CNOUS_DIR.parent
FC_DIR = PARTNERS_DIR / 'franceconnect'
DATA_DIR = PARTNERS_DIR.parent.parent

for _root in (DATA_DIR, PARTNERS_DIR, FC_DIR, CNOUS_DIR):
    if str(_root) not in sys.path:
        sys.path.insert(0, str(_root))

import clean_cnous_lib as cnous  # noqa: E402
import clean_fc_lib as fc  # noqa: E402
import generate_codes_lib as codes  # noqa: E402
import partners_lib as partners  # noqa: E402
from utils.codes_utils import load_existing_codes, save_codes  # noqa: E402

EXPORT_ENCODING = 'iso-8859-1'
EXPORT_DATE_FORMAT = '%d/%m/%Y'

EXPORT_COLUMNS = [
    'INE', 'Id PVE', 'Nom de naissance', "Nom d'usage", 'Prénom', 'Deuxième prénom',
    'Troisième prénom', 'Date de naissance', 'Lieu de naissance',
    'Libellé lieu de naissance (étranger)', 'Civilité', 'Email', 'Statut de la bourse',
    'Niveau de bourse', 'Niveau échelon', 'Numéro de dossier', 'Statut du boursier',
    "Ville d'étude", "UAIRNE de l'établissement", "Nom de l'établissement",
    'Date de début de la rentrée', 'Durée de versement', 'Année de Campagne', 'Région opérateur',
    "Date d'effet de bourse", 'Date de notification de bourse', 'Date de radiation', 'Radiation',
    'Date dernière mise à jour', 'Code postal lieu de résidence', 'Code COG lieu de résidence',
    'Code postal lieu naissance', 'Code COG lieu naissance', 'Fiabilité du dossier', 'Commentaire',
    'Boursier', 'Présence AGLAÉ', 'Lieu de résidence',
]

GENRE_BY_CIVILITE = {
    'M': 'M', 'MR': 'M', 'MONSIEUR': 'M',
    'F': 'F', 'MME': 'F', 'MLLE': 'F', 'MADAME': 'F', 'MADEMOISELLE': 'F',
}
QUALITE_BY_GENRE = {'M': 'M', 'F': 'Mme'}

NOT_RADIATED = 'N'
# 16 years old by the end of the campaign year.
DOB_MAX = datetime(2010, 12, 31)

# Counted value by value in the run report, over the whole export.
REPORTED_COLUMNS = [
    'Boursier', 'Statut de la bourse', 'Statut du boursier', 'Radiation', 'Année de Campagne',
    'Fiabilité du dossier',
]
REPORTED_VALUES_MAX = 15

REJECT_COLUMNS = [
    'INE', 'Nom de naissance', 'Prénom', 'Date de naissance', 'Civilité', 'Email', 'Radiation',
]

REQUIRED_COLUMN_LABELS = {
    'nom': 'Nom de naissance',
    'prenom': 'Prénom',
    'date_naissance': 'Date de naissance',
    'genre': 'Civilité',
}

MOTIF_RADIATED = f'radiation-autre-que-{NOT_RADIATED}'
MOTIF_OUT_OF_WINDOW = 'hors-fenetre'
MOTIF_TOO_YOUNG = f'ne-apres-le-{DOB_MAX:%d-%m-%Y}'
MOTIF_SQL_MATCH = 'match_beneficiaires'

# The production columns, plus what `codes` matches on before dropping it.
IDENTITY_COLUMNS = [
    'nom', 'prenom', 'date_naissance', 'genre', 'allocataire-matricule', 'allocataire-courriel',
]
CLEANED_COLUMNS = [
    'eligibility_result_id', *IDENTITY_COLUMNS, 'organisme', 'situation', 'allocataire',
    'adresse_allocataire',
]


class ExportError(ValueError):
    """The export is not what this pipeline was written for: nothing can be delivered."""


# --- clean ------------------------------------------------------------------------

def read_export(input_filepath) -> pd.DataFrame:
    """The export as stripped text, indexed by line number, null where a cell is empty.

    csv rather than pandas: a row of the wrong length must stop the run, not shift its values.
    """
    with open(input_filepath, encoding=EXPORT_ENCODING, newline='') as export:
        reader = csv.reader(export, delimiter=';')
        header = [name.strip() for name in next(reader, [])]
        rows = {reader.line_num: row for row in reader if any(cell.strip() for cell in row)}

    if sorted(header) != sorted(EXPORT_COLUMNS):
        missing = [name for name in EXPORT_COLUMNS if name not in header]
        unexpected = [name for name in header if name not in EXPORT_COLUMNS]
        raise ExportError(
            f"en-tête inattendu ({len(header)} colonnes, {len(EXPORT_COLUMNS)} attendues) — "
            f"manquantes : {missing} — en trop : {unexpected}")

    malformed = [line for line, row in rows.items() if len(row) != len(header)]
    if malformed:
        raise ExportError(
            f"{len(malformed)} ligne(s) n'ont pas {len(header)} champs, dont : {malformed[:10]}")

    return pd.DataFrame(
        [[cell.strip() or np.nan for cell in row] for row in rows.values()],
        index=pd.Index(rows.keys(), name='ligne'), columns=header, dtype=object)


def _refuse_unreadable(values: pd.Series, converted: pd.Series, expected: str) -> None:
    unreadable = values[values.notna() & converted.isna()]
    if len(unreadable):
        examples = ', '.join(f"{value!r} (ligne {line})" for line, value in
                             unreadable.drop_duplicates().head(5).items())
        raise ExportError(
            f"« {values.name} » : {len(unreadable)} valeur(s) illisible(s), {expected} — {examples}")


def parse_genre(civilite: pd.Series) -> pd.Series:
    genre = civilite.map(
        lambda value: GENRE_BY_CIVILITE.get(value.upper().rstrip('.')), na_action='ignore')
    _refuse_unreadable(civilite, genre, 'M ou MME attendu')
    return genre


def parse_birthdate(birthdate: pd.Series) -> pd.Series:
    parsed = pd.to_datetime(birthdate, format=EXPORT_DATE_FORMAT, errors='coerce')
    _refuse_unreadable(birthdate, parsed, 'JJ/MM/AAAA attendu')
    return parsed


def first_prenom(prenom: pd.Series) -> pd.Series:
    """'Kalisse' out of 'Kalisse Maud' or 'Kalisse, Maud'. A hyphenated prénom stays whole."""
    return prenom.str.extract(r'([^\s,]+)', expand=False)


def to_cnous_columns(export: pd.DataFrame) -> pd.DataFrame:
    """The export in the 19-column shape clean_cnous_lib.clean_cnous_rows takes.

    The boursier is their own allocataire. The birth country is left empty: the cleaning reads
    it off the COG code of a birth abroad (99xxx), and defaults to France.
    """
    genre = parse_genre(export['Civilité'])
    birthdate = parse_birthdate(export['Date de naissance'])
    birthplace = export['Lieu de naissance']
    prenom = first_prenom(export['Prénom'])

    return pd.DataFrame({
        'date_naissance': birthdate.dt.strftime('%Y-%m-%d'),
        'nom': export['Nom de naissance'],
        'prenom': prenom,
        'genre': genre,
        'allocataire-qualite': genre.map(QUALITE_BY_GENRE),
        'allocataire-matricule': export['INE'],
        'allocataire-nom': export['Nom de naissance'],
        'allocataire-prenom': prenom,
        'allocataire-courriel': export['Email'],
        'allocataire-adte_naissance': birthdate.dt.strftime('%d/%m/%Y'),
        'allocataire-code_insee_commune_naissance': export['Code COG lieu naissance'],
        'allocataire-commune_naissance': birthplace.where(
            birthplace.notna(), export['Libellé lieu de naissance (étranger)']),
        'allocataire-code_iso_pays_naissance': np.nan,
        'adresse-allocataire_voie': np.nan,
        'adresse-allocataire_code_postal': export['Code postal lieu de résidence'],
        'adresse-allocataire_commune': export['Lieu de résidence'],
        'adresse-allocataire_code_insee': export['Code COG lieu de résidence'],
        'adresse-allocataire_cplt_adresse': np.nan,
        'allocataire-courriel_2': np.nan,
    }, dtype=object)[cnous.CNOUS_RAW_COLUMNS]


def cleaning_motifs(raw: pd.DataFrame, cleaned: pd.DataFrame) -> dict:
    """Line number -> why clean_cnous_rows dropped the row."""
    dropped = raw.loc[raw.index.difference(cleaned.index), list(REQUIRED_COLUMN_LABELS)]

    motifs = {}
    for line, row in dropped.iterrows():
        empty = [REQUIRED_COLUMN_LABELS[column] for column in row.index[row.isna()]]
        motifs[line] = f"champ vide : {', '.join(empty)}" if empty else MOTIF_OUT_OF_WINDOW
    return motifs


def drop_file_duplicates(df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """One row per INE, then courriel, then identity. Returns (df, line number -> motif).

    The identity key keeps match_beneficiaires.sql from matching one code to two candidates,
    which it refuses.
    """
    df = df.assign(cle_identite=partners.build_lamp_deduplication_key(
        df, cnous.LAMP_IDENTITY_KEY_COLUMNS))

    motifs = {}
    for motif, column in (('doublon-ine', 'allocataire-matricule'),
                          ('doublon-courriel', 'allocataire-courriel'),
                          ('doublon-identite', 'cle_identite')):
        unique, _ = cnous.drop_duplicates_on_key(df, column)
        motifs.update(dict.fromkeys(df.index.difference(unique.index), motif))
        df = unique
    return df.drop(columns='cle_identite'), motifs


def describe_export(export: pd.DataFrame, kept: pd.DataFrame) -> dict:
    """What a human reads before a real run: status values, and what looks off in the kept rows."""
    report = {}
    for column in REPORTED_COLUMNS:
        counts = export[column].fillna('(vide)').value_counts()
        shown = ', '.join(f"{value}={count}" for value, count in counts.head(REPORTED_VALUES_MAX).items())
        others = len(counts) - REPORTED_VALUES_MAX
        report[f"« {column} »"] = shown + (f", et {others} autre(s) valeur(s)" if others > 0 else '')

    source = export.loc[kept.index]
    numeric_places = {
        column: int(source[column].str.fullmatch(r'\d+').eq(True).sum())
        for column in ('Lieu de naissance', 'Lieu de résidence')
    }
    return report | {
        'retenus_avec_date_de_radiation': int(source['Date de radiation'].notna().sum()),
        'retenus_sans_ine': int(source['INE'].isna().sum()),
        'retenus_reduits_au_premier_prenom': int(
            source['Prénom'].ne(first_prenom(source['Prénom'])).sum()),
        'retenus_sans_email': int(source['Email'].isna().sum()),
        'retenus_email_sans_arobase': int(source['Email'].str.contains('@').eq(False).sum()),
        'retenus_lieu_de_naissance_numerique': numeric_places['Lieu de naissance'],
        'retenus_lieu_de_residence_numerique': numeric_places['Lieu de résidence'],
        'retenus_nes_a_l_etranger_mis_en_france': int((
            source['Libellé lieu de naissance (étranger)'].notna()
            & kept['allocataire-code_iso_pays_naissance'].eq(cnous.FRANCE_ISO_CODE)).sum()),
    }


def clean(input_filepath, cog_pays_filepath, output_filepath, match_filepath,
          rejects_filepath) -> dict:
    export = read_export(input_filepath)
    df_cog_pays = pd.read_csv(cog_pays_filepath, dtype=str, keep_default_na=False)

    not_radiated = export['Radiation'].eq(NOT_RADIATED)
    if not not_radiated.any():
        values = export['Radiation'].fillna('(vide)').value_counts().head(REPORTED_VALUES_MAX)
        raise ExportError(
            f"aucune ligne avec « Radiation » = {NOT_RADIATED}, valeurs lues : {values.to_dict()}")
    motifs = dict.fromkeys(export.index[~not_radiated], MOTIF_RADIATED)

    raw = to_cnous_columns(export[not_radiated])
    df, cleaning_report = cnous.clean_cnous_rows(raw, df_cog_pays)
    motifs |= cleaning_motifs(raw, df)
    assert list(motifs.values()).count(MOTIF_OUT_OF_WINDOW) == cleaning_report['hors_fenetre']

    too_young = df['date_naissance'].dt.normalize() > DOB_MAX
    motifs |= dict.fromkeys(df.index[too_young], MOTIF_TOO_YOUNG)
    df = df[~too_young]
    if df.empty:
        raise ExportError(f"aucune ligne exploitable sur {len(export)}")

    # Of two rows of the same person, the one with an email stays.
    df, duplicates = drop_file_duplicates(
        df.sort_values('allocataire-courriel', key=pd.isna, kind='stable'))
    df = df.sort_index()
    motifs |= duplicates
    assert len(export) == len(motifs) + len(df)

    rejects = export.loc[sorted(motifs), REJECT_COLUMNS]
    rejects.insert(0, 'motif', [motifs[line] for line in rejects.index])
    rejects.to_csv(rejects_filepath, sep=';', encoding='utf-8')

    df['eligibility_result_id'] = [str(uuid.uuid4()) for _ in range(len(df))]
    df['match-beneficiaire_nom_usage'] = export.loc[df.index, "Nom d'usage"]
    df = cnous.add_missing_allocataire_columns(df)
    df = partners.add_allocataire_json_column(df, extra_fields=cnous.ALLOCATAIRE_JSON_EXTRA_FIELDS)
    df = partners.add_adresse_allocataire_json_column(df)
    df['date_naissance'] = df['date_naissance'].astype(str)

    df[CLEANED_COLUMNS].to_csv(
        output_filepath, sep=';', index=False, encoding='utf-8', quoting=csv.QUOTE_ALL)
    fc.build_match_candidates(df).to_csv(match_filepath, sep=';', index=False, encoding='utf-8')

    return {
        **describe_export(export, df),
        'pays_de_naissance_lus_sur_le_code_cog': cleaning_report['pays_complete_par_cog'],
        'lignes_lues': len(export),
        **{f"ecartes ({motif})": count for motif, count in pd.Series(motifs).value_counts().items()},
        'retenus': len(df),
        'sortie': str(output_filepath),
        'rejets': str(rejects_filepath),
    }


# --- codes ------------------------------------------------------------------------

def _read(filepath) -> pd.DataFrame:
    return pd.read_csv(filepath, sep=';', encoding='utf-8', dtype=str, keep_default_na=False)


def split_known(df: pd.DataFrame, matched: pd.DataFrame, unmatched: pd.DataFrame,
                inconclusive: pd.DataFrame, lamp: pd.DataFrame
                ) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """(to code, known, to review), from the SQL outputs then clean_cnous_lib's own criteria.

    Inconclusive boursiers were reached by the SQL without a single answer: a human decides,
    nobody draws them a code.
    """
    ids = df['eligibility_result_id']
    existing_code = matched.set_index('eligibility_result_id')['id_psp']
    assert sorted([*existing_code.index, *unmatched['eligibility_result_id']]) == sorted(ids), \
        "les sorties de match_beneficiaires.sql ne couvrent pas exactement le fichier nettoyé"

    is_matched = ids.isin(existing_code.index)
    is_inconclusive = ids.isin(inconclusive['eligibility_result_id'])

    known = df[is_matched].assign(
        motif=MOTIF_SQL_MATCH, id_psp_existant=ids[is_matched].map(existing_code))
    to_code = df[~is_matched & ~is_inconclusive]
    # The identity key cannot be built on a frame without rows.
    if not to_code.empty:
        # lamp01 can hold every prénom of a boursier this file brings down to the first.
        lamp = pd.concat([lamp, lamp.assign(prenom=first_prenom(lamp['prenom']))])
        to_code, known_by_cnous = cnous.split_already_in_lamp(to_code, lamp)
        known = pd.concat([known, known_by_cnous])

    return to_code, known, df[is_inconclusive]


def draw_codes(cleaned_filepath, lamp_filepath, matched_filepath, unmatched_filepath,
               inconclusive_filepath, existing_codes_filepath, output_filepath, known_filepath,
               to_review_filepath) -> dict:
    df = _read(cleaned_filepath)
    to_code, known, to_review = split_known(
        df, _read(matched_filepath), _read(unmatched_filepath), _read(inconclusive_filepath),
        _read(lamp_filepath))
    assert len(df) == len(to_code) + len(known) + len(to_review)

    known[['motif', 'id_psp_existant', *IDENTITY_COLUMNS]].to_csv(
        known_filepath, sep=';', index=False, encoding='utf-8')
    to_review[IDENTITY_COLUMNS].to_csv(to_review_filepath, sep=';', index=False, encoding='utf-8')

    existing_codes = load_existing_codes(existing_codes_filepath)
    coded = codes.assign_new_codes(codes.add_production_default_columns(to_code), existing_codes)
    coded = cnous.select_output_columns(coded)

    # Both injectors compare the file's physical lines with the rows COPY loads.
    with_line_break = [
        column for column in coded if coded[column].astype(str).str.contains('[\r\n]').any()]
    if with_line_break:
        raise ExportError(f"retour à la ligne dans : {with_line_break}")

    coded.to_csv(output_filepath, sep=';', index=False, encoding='utf-8', quoting=csv.QUOTE_ALL)

    # Tracked once the output is on disk: a run that dies must not burn codes it never gave.
    tracked = save_codes(existing_codes_filepath, existing_codes | set(coded['id_psp']))
    assert tracked == len(existing_codes) + len(coded)

    return {
        'lus': len(df),
        **{f"deja_en_base ({motif})": count for motif, count in known['motif'].value_counts().items()},
        'a_verifier': len(to_review),
        'codes_generes': len(coded),
        'codes_sans_email': int(to_code['allocataire-courriel'].eq('').sum()),
        'genre_M': int(coded['genre'].eq('M').sum()),
        'genre_F': int(coded['genre'].eq('F').sum()),
        'codes_suivis': tracked,
        'sortie': str(output_filepath),
        'deja_en_base': str(known_filepath),
        'a_verifier_fichier': str(to_review_filepath),
    }


# --- CLI --------------------------------------------------------------------------

def absolute_path(value: str) -> Path:
    path = Path(value)
    if not path.is_absolute():
        raise argparse.ArgumentTypeError(f"chemin absolu attendu : {value}")
    return path


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    subparsers = parser.add_subparsers(dest='command', required=True)

    clean_parser = subparsers.add_parser('clean', help="export CNOUS -> schéma PSP")
    for option in ('--input', '--cog-pays', '--output', '--match-out', '--rejects-out'):
        clean_parser.add_argument(option, required=True, type=absolute_path)
    clean_parser.set_defaults(func=lambda a: clean(
        a.input, a.cog_pays, a.output, a.match_out, a.rejects_out))

    codes_parser = subparsers.add_parser('codes', help="écarter les connus, coder les autres")
    for option in ('--input', '--lamp', '--matched', '--unmatched', '--inconclusive',
                   '--existing-codes', '--output', '--known-out', '--to-review-out'):
        codes_parser.add_argument(option, required=True, type=absolute_path)
    codes_parser.set_defaults(func=lambda a: draw_codes(
        a.input, a.lamp, a.matched, a.unmatched, a.inconclusive, a.existing_codes, a.output,
        a.known_out, a.to_review_out))

    args = parser.parse_args(argv)
    try:
        stats = args.func(args)
    except ExportError as error:
        raise SystemExit(f"ERREUR : {error}")

    for key, value in stats.items():
        print(f"{key} : {value}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
