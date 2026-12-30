"""Matching the 2026 inscrits back onto the raw CNAF files, for the CNAF feedback export.

The CNAF wants the beneficiaries who activated their pass (inscription in state 1-4) with its
own values, not ours. extraction_inscrits.sql gives one row per inscription off the production
LCA database. Each CAF row is found again in the two raw CNAF files:
- the file clean_cnaf_1_before_qf_batch.ipynb reads (cnaf.CNAF_RAW_COLUMNS)
- the 2026-10-06 AEEH file 10_06_2026_clean_cnaf_aeeh.ipynb reads (cnaf.CNAF_RAW_COLUMNS_10_06_2026)

Inscrits with a matricule are found on the matricule plus the child's nom, prenom and birthdate.
The matricule alone names the household, so it would also export the siblings who never
activated. CODORG is not part of the key because the extract does not carry it.

Inscrits without one (they came through FranceConnect) are found by the identity matching of
cnaf_matricule_fc_lca_matching, on the LCA export of cnaf_matricule_fc_lca_matching_export.sql.
Only its 'unique' verdicts are exported. The CNAF files carry the responsable du dossier, who
may be the other parent than the one who FranceConnected: the conjoint the CAF named in its
quotient_familial answer is tried as a second allocataire persona, as the FranceConnect
pipeline's own matching does. Both kinds end up in the same output, alike.

The exported allocataire columns are the responsable du dossier of the household, whatever row
matched: responsables_dossier picks one per matricule in the raw files (a non-AAH row first, then
the first file), and reassocier_responsable writes it on every row. An AAH beneficiary is the adult
itself, copied from its own row's allocataire columns into the child ones beforehand.

format_output pads CODORG to 3 digits and strips accents. framed_csv writes the export as the CNAF takes it, between
a PASSPORT line and a FIN line, and read_framed_csv reads it back.

allocate_sample and sample_output draw the sample of the export sent to the CNAF, by
07_12_2026_echantillon_cnaf_inscrits.py. non_retrouves_population, non_retrouves_rows and
sample_non_retrouves draw the one of the inscrits without a matricule found nowhere, by
08_12_2026_echantillon_cnaf_non_retrouves.py, with what the FranceConnect worker knows of them.

Used by 25_11_2026_export_cnaf_inscrits.py. Functions are pure, like the rest of the partner
libs. See test_cnaf_inscrits_lib.py.
"""

import io
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

# clean_fc_lib sits in the franceconnect sibling folder.
_FRANCECONNECT_DIR = str(Path(__file__).resolve().parent.parent / 'franceconnect')
if _FRANCECONNECT_DIR not in sys.path:
    sys.path.append(_FRANCECONNECT_DIR)

import clean_cnaf_lib as cnaf  # noqa: E402
import clean_fc_lib  # noqa: E402
import cnaf_matricule_fc_lca_matching as fc  # noqa: E402
import partners_lib as partners  # noqa: E402
from utils.data_utils import unaccent, unaccent_and_upper  # noqa: E402

INSCRITS_ORGANISME = 'CAF'

# The raw columns carried through the match, under the first file's names.
RAW_COLUMNS = [
    'CODORG', 'MATRICULE', 'RESPDOS', 'NOMNAIDOS', 'PRENOMDOS', 'DTNAIDOS', 'SEXDOS',
    'NOMENF', 'PRENOMENF', 'DTNAIENF', 'SEXENF', 'ORIGINESELECTION',
]

# The 2026-10-06 file spells the household and child columns its own way.
AEEH_EXPORT_TO_CNAF_COLUMNS = {
    'numorg': 'CODORG',
    'matricul': 'MATRICULE',
    'nomenf': 'NOMENF',
    'prenomen': 'PRENOMENF',
    'dtnaienf': 'DTNAIENF',
    'sexeenf': 'SEXENF',
}

OUTPUT_COLUMNS = [
    'CODORG', 'MATRICULE', 'RESPDOS', 'NOMNAIDOS', 'PRENOMDOS', 'DTNAIDOS', 'SEXDOS',
    'NOM_BENEF', 'PRENOMENF', 'DTNAIENF', 'SEXENF',
]

# The household's responsable du dossier, written on each of its rows.
RESPONSABLE_COLUMNS = ['RESPDOS', 'NOMNAIDOS', 'PRENOMDOS', 'DTNAIDOS', 'SEXDOS']

# On an AAH row the beneficiary is the allocataire of that row: its child columns get these.
AAH_BENEFICIAIRE_COLUMNS = {'RESPDOS': 'NOMENF', 'PRENOMDOS': 'PRENOMENF', 'DTNAIDOS': 'DTNAIENF',
                            'SEXDOS': 'SEXENF'}

# The raw files drop CODORG's leading zero ('41'), the CNAF wants it back ('041').
CODORG_LENGTH = 3

# The export sent to the CNAF has no column names, but a first and a last line:
# PASSPORT;<processing date JJ/MM/AAAA>;<processing time HH:MM:SS> and FIN;<row count>.
HEADER_MARKER = 'PASSPORT'
FOOTER_MARKER = 'FIN'

KEY_COLUMNS = ['cle_matricule', 'cle_nom', 'cle_prenom', 'cle_date_naissance']

UNMATCHED_COLUMNS = ['inscription_id', 'beneficiaire_id', 'id_psp', 'situation', 'motif']

MOTIF_NOT_FOUND = 'non retrouvé'
MOTIF_NOT_IN_FC_EXPORT = "absent de l'export FC"
MOTIF_OTHER_ALLOCATAIRE = 'enfant retrouvé, allocataire différent'

# The second allocataire of each FranceConnect household, by code, as
# clean_fc_lib.resolve_allocataire_conjoint resolves it.
CONJOINT_COLUMNS = [
    'id_psp', 'match-conjoint_nom_naissance', 'match-conjoint_nom_usage',
    'match-conjoint_prenom', 'match-conjoint_date_naissance', 'match-conjoint_qualite',
]

SAMPLE_SIZE = 1000
SAMPLE_SEED = 2026

QF_PERSONNE_FIELDS = ['nom_naissance', 'nom_usage', 'prenoms', 'date_naissance', 'sexe']

# What the FranceConnect worker knows of each code. fc_ is the identity the parent FranceConnected
# with; qf_, adresse_ and allocataire_ the CAF's quotient_familial answer; enfant_ the inscrit as
# that answer lists it.
WORKER_FIELDS = [
    'fc_nom_naissance', 'fc_nom_usage', 'fc_prenoms', 'fc_date_naissance', 'fc_genre',
    'fc_code_insee_naissance', 'fc_code_pays_naissance', 'fc_courriel',
    'qf_fournisseur', 'qf_valeur', 'qf_annee', 'qf_mois',
    'adresse_destinataire', 'adresse_complement_information',
    'adresse_complement_information_geographique', 'adresse_numero_libelle_voie',
    'adresse_lieu_dit', 'adresse_code_postal_ville', 'adresse_pays',
    *[f"allocataire_{rang}_{field}" for rang in (1, 2) for field in QF_PERSONNE_FIELDS],
    *[f"enfant_{field}" for field in QF_PERSONNE_FIELDS],
]

# The sample of the inscrits without a matricule found nowhere: their code and situation as the
# inscription records them (SITUATION_LABELS), then WORKER_FIELDS.
NON_RETROUVES_COLUMNS = ['id_psp', 'situation', *WORKER_FIELDS]

# The QF route is 'jeune' in LCA.
SITUATION_LABELS = {'jeune': 'QF'}

# cnaf_non_retrouves_fc_export.sql's output: every column above but enfant_, which is picked from
# qf_enfants with the child's identity in the worker (enfant_nom, enfant_prenom,
# enfant_date_naissance, empty on a 'self' code).
WORKER_COLUMNS = [
    'id_psp', 'source', 'enfant_nom', 'enfant_prenom', 'enfant_date_naissance', 'qf_enfants',
    *[column for column in WORKER_FIELDS if not column.startswith('enfant_')],
]

QF_DATE_COLUMNS = ['allocataire_1_date_naissance', 'allocataire_2_date_naissance', 'enfant_date_naissance']
NON_RETROUVES_SORT = ['fc_nom_naissance', 'fc_prenoms', 'fc_date_naissance', 'enfant_prenoms']

VIA_CONJOINT_COLUMNS = ['inscription_id', 'beneficiaire_id', 'id_psp', 'situation', 'MATRICULE', 'CODORG']


def _identity_key(matricule: pd.Series, nom: pd.Series, prenom: pd.Series,
                  date_naissance_iso: pd.Series) -> dict:
    """The match key, normalised the way the pipeline normalised nom/prenom before injection."""
    return {
        'cle_matricule': fc.pad_matricules(matricule.str.strip()),
        'cle_nom': nom.str.strip().map(unaccent_and_upper),
        'cle_prenom': prenom.str.strip().map(unaccent_and_upper),
        'cle_date_naissance': date_naissance_iso,
    }


def align_aeeh_export(df: pd.DataFrame) -> pd.DataFrame:
    """Give the 2026-10-06 file the first file's column names. Every row in it is AEEH."""
    return (df.rename(columns=AEEH_EXPORT_TO_CNAF_COLUMNS)
              .assign(ORIGINESELECTION='AEEH')[RAW_COLUMNS])


def build_raw_candidates(df_first: pd.DataFrame, df_aeeh: pd.DataFrame) -> pd.DataFrame:
    """Both raw files in one frame: keyed, tagged with their file (1, 2) and their situation.

    Rows without a matricule or with an unparsable child birthdate are dropped, since they
    cannot match. Exact duplicates are dropped too, and the first file's copy is the one kept.
    """
    df = pd.concat([
        df_first[RAW_COLUMNS].assign(fichier=1),
        align_aeeh_export(df_aeeh).assign(fichier=2),
    ], ignore_index=True)
    df[RAW_COLUMNS] = df[RAW_COLUMNS].fillna('')

    date_naissance_iso = pd.to_datetime(
        df['DTNAIENF'], format='%d/%m/%Y', errors='coerce').dt.strftime('%Y-%m-%d')
    df = df.assign(
        **_identity_key(df['MATRICULE'], df['NOMENF'], df['PRENOMENF'], date_naissance_iso),
        situation_cnaf=df['ORIGINESELECTION'].map(cnaf.SITUATION_BY_ORIGIN),
    )

    df = df[(df['cle_matricule'] != '') & df['cle_date_naissance'].notna()]
    return df.drop_duplicates(subset=RAW_COLUMNS).reset_index(drop=True)


def select_cnaf_inscrits(df_inscrits: pd.DataFrame) -> pd.DataFrame:
    """CAF beneficiaries who have a matricule, one row per beneficiary."""
    mask = ((df_inscrits['organisme'].str.strip().str.upper() == INSCRITS_ORGANISME)
            & (df_inscrits['allocataire_matricule'].str.strip() != ''))
    return df_inscrits[mask].drop_duplicates(subset='beneficiaire_id').reset_index(drop=True)


def match_inscrits(
    df_inscrits: pd.DataFrame, df_raw: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame, int]:
    """One raw CNAF row per inscrit, found on KEY_COLUMNS.

    A child can match several raw rows, for example when it appears in both files. The row whose
    situation matches the database's wins, and the first file breaks a tie.

    Returns (df_matched, df_unmatched, several_candidates_count). df_unmatched only holds
    UNMATCHED_COLUMNS: it is a control file, not an export.
    """
    df_keyed = df_inscrits.assign(**_identity_key(
        df_inscrits['allocataire_matricule'], df_inscrits['nom'], df_inscrits['prenom'],
        df_inscrits['date_naissance'].str.strip()))

    df_candidates = df_keyed[['beneficiaire_id', 'situation', *KEY_COLUMNS]].merge(
        df_raw, on=KEY_COLUMNS, how='inner')
    df_candidates['meme_situation'] = df_candidates['situation'] == df_candidates['situation_cnaf']

    several_candidates_count = int((df_candidates['beneficiaire_id'].value_counts() > 1).sum())

    df_matched = (df_candidates
                  .sort_values(['beneficiaire_id', 'meme_situation', 'fichier'],
                               ascending=[True, False, True], kind='stable')
                  .drop_duplicates(subset='beneficiaire_id')
                  .reset_index(drop=True))

    df_unmatched = df_keyed.loc[
        ~df_keyed['beneficiaire_id'].isin(df_matched['beneficiaire_id'])
    ].assign(motif=MOTIF_NOT_FOUND)[UNMATCHED_COLUMNS].reset_index(drop=True)

    return df_matched, df_unmatched, several_candidates_count


def build_fc_candidates(df_first: pd.DataFrame, df_aeeh: pd.DataFrame) -> pd.DataFrame:
    """Both raw files shaped for the identity matching.

    Each row carries its RAW_COLUMNS, its file (1, 2), its situation (situation_cnaf) and the
    allocataire's address (cnaf.ADDRESS_COLUMNS).
    """
    first = df_first[RAW_COLUMNS].assign(fichier=1).join(cnaf.allocataire_address(df_first))
    aeeh = (align_aeeh_export(df_aeeh).assign(fichier=2)
            .join(cnaf.allocataire_address(df_aeeh, cnaf.CNAF_COLUMN_MAPPING_10_06_2026)))
    return pd.concat([
        fc.shape_cnaf_ars(df_first, passthrough=_with_situation(first)),
        fc.shape_cnaf_aeeh(df_aeeh, passthrough=_with_situation(aeeh)),
    ], ignore_index=True)


def _with_situation(df: pd.DataFrame) -> pd.DataFrame:
    return df.assign(situation_cnaf=df['ORIGINESELECTION'].map(cnaf.SITUATION_BY_ORIGIN))


# build_fc_candidates' columns -> lamp01's cnaf_fichiers_bruts (lamp01/db-init/02-cnaf-fichiers-bruts.sql)
CNAF_TABLE_COLUMNS = {
    'fichier': 'fichier',
    'ORIGINESELECTION': 'origine_selection',
    'allocataire-matricule': 'allocataire_matricule',
    'allocataire-code_organisme': 'allocataire_code_organisme',
    'allocataire-qualite': 'allocataire_qualite',
    'allocataire-nom': 'allocataire_nom',
    'allocataire-nom_naissance': 'allocataire_nom_naissance',
    'allocataire-prenom': 'allocataire_prenom',
    'allocataire-date_naissance': 'allocataire_date_naissance',
    'allocataire-courriel': 'allocataire_courriel',
    'nom': 'nom',
    'prenom': 'prenom',
    'date_naissance': 'date_naissance',
    'genre': 'genre',
    'adresse_allocataire-voie': 'adresse_voie',
    'adresse_allocataire-cplt_adresse': 'adresse_cplt_adresse',
    'adresse_allocataire-code_postal': 'adresse_code_postal',
    'adresse_allocataire-commune': 'adresse_commune',
    'adresse_allocataire-code_insee': 'adresse_code_insee',
}

FICHIER_CNAF_BY_FICHIER = {1: 'ars', 2: 'aeeh_10_06'}

# Every FranceConnect candidate the table serves is born in this window (AAH's floor to the
# QF/AEEH ceiling): a CNAF row born outside it can neither match one nor be its homonym.
TABLE_DOB_MIN = partners.AAH_DOB_MIN.strftime('%Y-%m-%d')
TABLE_DOB_MAX = max(partners.QF_DOB_MAX, partners.AEEH_DOB_MAX).strftime('%Y-%m-%d')


def to_cnaf_table(df_fc_candidates: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """build_fc_candidates' rows as cnaf_fichiers_bruts rows, and how many each rule left out.

    lamp01 is short of disk space, so only rows that can change a verdict or a completion
    are kept: a child born in the campaign window (TABLE_DOB_MIN-TABLE_DOB_MAX), with a
    parsable birthdate. A second file row identical to a first file one but for its file is
    left out too, since the first file wins that tie anyway. Rows come sorted by birthdate,
    which the table's BRIN index relies on.
    """
    df = df_fc_candidates[list(CNAF_TABLE_COLUMNS)].rename(columns=CNAF_TABLE_COLUMNS).fillna('')
    stats = {'lignes': len(df)}

    in_window = df['date_naissance'].between(TABLE_DOB_MIN, TABLE_DOB_MAX)
    stats['hors_fenetre_ou_sans_date'] = int((~in_window).sum())
    df = df[in_window]

    deduplicated = df.sort_values('fichier', kind='stable').drop_duplicates(
        subset=[column for column in df.columns if column != 'fichier'])
    stats['doublons_entre_fichiers'] = len(df) - len(deduplicated)

    df = deduplicated.sort_values(['date_naissance', 'allocataire_matricule'], kind='stable')
    stats['gardees'] = len(df)
    return df.reset_index(drop=True), stats


def from_cnaf_table(df_table: pd.DataFrame) -> pd.DataFrame:
    """cnaf_fichiers_bruts rows (read as strings) back in build_fc_candidates' shape, ready
    for fc.match. Columns outside the table, deja_en_base for one, are carried as they are."""
    df = df_table.rename(columns={v: k for k, v in CNAF_TABLE_COLUMNS.items()})
    fichier = df['fichier'].astype(int)
    return df.assign(
        # Left out of the table: it only adds to the score, and the FranceConnect personas never fill it
        **{'allocataire-code_insee_naissance': ''},
        fichier=fichier,
        fichier_cnaf=fichier.map(FICHIER_CNAF_BY_FICHIER),
        situation_origine=df['ORIGINESELECTION'],
        situation_cnaf=df['ORIGINESELECTION'].map(cnaf.SITUATION_BY_ORIGIN),
    )


def select_cnaf_inscrits_sans_matricule(df_inscrits: pd.DataFrame) -> pd.DataFrame:
    """CAF beneficiaries without a matricule, one row per beneficiary."""
    mask = ((df_inscrits['organisme'].str.strip().str.upper() == INSCRITS_ORGANISME)
            & (df_inscrits['allocataire_matricule'].str.strip() == ''))
    return df_inscrits[mask].drop_duplicates(subset='beneficiaire_id').reset_index(drop=True)


def build_personas(df_lca: pd.DataFrame, df_inscrits: pd.DataFrame,
                   df_conjoints: pd.DataFrame) -> pd.DataFrame:
    """The LCA rows (persona 'connecte'), plus one row per name of the beneficiary's conjoint.

    A conjoint row is the beneficiary's own, with the conjoint in the allocataire_* columns.
    One per non-empty name, birth and usage: fc.match tries allocataire_nom against both
    RESPDOS and NOMNAIDOS. The conjoint is found through the beneficiary's id_psp.
    """
    conjoints = (df_inscrits[['beneficiaire_id', 'id_psp']]
                 .merge(df_conjoints.loc[df_conjoints['id_psp'] != '', CONJOINT_COLUMNS], on='id_psp')
                 .merge(df_lca, on='beneficiaire_id'))
    rows = [df_lca.assign(persona='connecte')]
    for nom in ('match-conjoint_nom_naissance', 'match-conjoint_nom_usage'):
        with_name = conjoints[conjoints[nom] != '']
        rows.append(with_name.assign(
            allocataire_nom=with_name[nom],
            allocataire_prenom=with_name['match-conjoint_prenom'],
            allocataire_date_naissance=with_name['match-conjoint_date_naissance'],
            allocataire_qualite=with_name['match-conjoint_qualite'],
            allocataire_code_insee_naissance='',
            persona='conjoint',
        )[[*df_lca.columns, 'persona']])
    return pd.concat(rows, ignore_index=True).drop_duplicates(ignore_index=True)


def match_inscrits_sans_matricule(
    df_inscrits: pd.DataFrame, df_lca: pd.DataFrame, df_fc_candidates: pd.DataFrame,
    df_conjoints: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """One raw CNAF row per inscrit without a matricule whose identity verdict is 'unique'.

    df_lca is the LCA export of these beneficiaries (fc.load_lca), restricted here to
    df_inscrits. Each beneficiary is matched under its connected allocataire and its conjoint
    (build_personas); the verdict counts the matricules both reach. Among the pairs kept for
    the one matricule found, the row of the same situation wins, then the first file, then the
    best score, as in match_inscrits. via_conjoint tells the ones only the conjoint reached.

    Returns (df_matched, df_unmatched), shaped like match_inscrits'. The motif of an unmatched
    inscrit is its verdict ('aucun', 'ambigu'), MOTIF_OTHER_ALLOCATAIRE when the child alone
    was found, or MOTIF_NOT_IN_FC_EXPORT.
    """
    df_lca = df_lca[df_lca['beneficiaire_id'].isin(df_inscrits['beneficiaire_id'])]
    pairs = fc.score_paires(fc.match(build_personas(df_lca, df_inscrits, df_conjoints),
                                     df_fc_candidates))
    df_verdicts, df_kept = fc.unique_matches(df_lca, pairs)
    df_verdicts = df_verdicts.set_index('beneficiaire_id')
    verdicts = df_verdicts['verdict'].mask(
        (df_verdicts['verdict'] == 'aucun') & (df_verdicts['enfant_seul_matricules'] > 0),
        MOTIF_OTHER_ALLOCATAIRE)

    df_matched = df_kept[['beneficiaire_id', 'situation', 'fichier', 'via_conjoint', *RAW_COLUMNS]]

    motifs = df_inscrits['beneficiaire_id'].map(verdicts).fillna(MOTIF_NOT_IN_FC_EXPORT)
    df_unmatched = (df_inscrits.assign(motif=motifs)
                    .loc[lambda df: df['motif'] != 'unique', UNMATCHED_COLUMNS]
                    .reset_index(drop=True))

    return df_matched, df_unmatched


def via_conjoint_report(df_inscrits: pd.DataFrame, df_matched: pd.DataFrame) -> pd.DataFrame:
    """The identifiers of the inscrits only their conjoint matched, with the matricule found."""
    return (df_inscrits.merge(df_matched.loc[df_matched['via_conjoint'],
                                             ['beneficiaire_id', 'MATRICULE', 'CODORG']],
                              on='beneficiaire_id')
            [VIA_CONJOINT_COLUMNS])


def responsables_dossier(df_first: pd.DataFrame, df_aeeh: pd.DataFrame) -> pd.DataFrame:
    """The responsable du dossier of each household of both raw files: RESPONSABLE_COLUMNS,
    indexed by the zero-padded matricule.

    A non-AAH row is preferred, its allocataire being the household's: an AAH row's is the adult
    receiving the AAH, maybe the conjoint. The first file breaks a tie, then the file's order.
    """
    df = pd.concat([
        df_first[RAW_COLUMNS].assign(fichier=1),
        align_aeeh_export(df_aeeh).assign(fichier=2),
    ], ignore_index=True)
    df[RAW_COLUMNS] = df[RAW_COLUMNS].fillna('')
    df = df.assign(cle_matricule=fc.pad_matricules(df['MATRICULE'].str.strip()),
                   aah=df['ORIGINESELECTION'] == 'AAH')
    return (df[df['cle_matricule'] != '']
            .sort_values(['aah', 'fichier'], kind='stable')
            .drop_duplicates(subset='cle_matricule')
            .set_index('cle_matricule')[RESPONSABLE_COLUMNS])


def reassocier_responsable(df_matched: pd.DataFrame,
                           df_responsables: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """df_matched with the responsable du dossier of its household on every row.

    An AAH row first gets its own allocataire, the beneficiary, in its child columns
    (AAH_BENEFICIAIRE_COLUMNS); an empty allocataire value leaves the child one as it is, since
    the CNAF fills the allocataire's birth details on ARS-origin rows only. Then RESPONSABLE_COLUMNS
    get responsables_dossier's block for the row's matricule.

    Returns (df, counts): the AAH rows completed and the rows whose block changed.
    """
    df = df_matched.reset_index(drop=True).copy()
    df[RAW_COLUMNS] = df[RAW_COLUMNS].fillna('')
    aah = df['ORIGINESELECTION'] == 'AAH'
    for dos, enf in AAH_BENEFICIAIRE_COLUMNS.items():
        filled = aah & (df[dos] != '')
        df.loc[filled, enf] = df.loc[filled, dos]

    matricules = fc.pad_matricules(df['MATRICULE'].str.strip())
    missing = ~matricules.isin(df_responsables.index)
    assert not missing.any(), f"{missing.sum()} matched row(s) without a responsable du dossier"

    block = df_responsables.loc[matricules, RESPONSABLE_COLUMNS].set_axis(df.index)
    changed = (df[RESPONSABLE_COLUMNS] != block).any(axis=1)
    df[RESPONSABLE_COLUMNS] = block
    return df, {'aah_completees': int(aah.sum()), 'responsables_changes': int(changed.sum())}


def unaccent_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Every value of df without accents (utils.data_utils.unaccent), as the CNAF wants them."""
    return df.apply(lambda column: column.map(lambda value: unaccent(value) if isinstance(value, str) else value))


def non_ascii_values(df: pd.DataFrame) -> list:
    """The distinct values of df holding a non-ASCII character, which unaccent could not fold."""
    return sorted({value for column in df.columns for value in df[column]
                   if isinstance(value, str) and not value.isascii()})


def format_output(df_matched: pd.DataFrame, columns: list = OUTPUT_COLUMNS) -> pd.DataFrame:
    """columns, with no duplicate rows, sorted by caisse.

    Accents are stripped (unaccent_columns). CODORG is zero-padded to CODORG_LENGTH digits and
    sorted as a number, so '021' comes before '143'.
    """
    df = unaccent_columns(df_matched.rename(columns={'NOMENF': 'NOM_BENEF'})[columns])
    df = df.assign(CODORG=df['CODORG'].str.zfill(CODORG_LENGTH)).drop_duplicates()
    return (df.assign(_codorg=pd.to_numeric(df['CODORG'], errors='coerce'))
              .sort_values(['_codorg', 'CODORG', 'MATRICULE', 'NOM_BENEF', 'PRENOMENF'],
                           kind='stable')
              .drop(columns='_codorg')
              .reset_index(drop=True))


def framed_csv(df_output: pd.DataFrame, processed_at: datetime) -> str:
    """df_output's rows without column names, between the PASSPORT and FIN lines."""
    header = f"{HEADER_MARKER};{processed_at:%d/%m/%Y};{processed_at:%H:%M:%S}\n"
    footer = f"{FOOTER_MARKER};{len(df_output)}\n"
    rows = (df_output.to_csv(sep=';', header=False, index=False, lineterminator='\n')
            if len(df_output) else '')
    return header + rows + footer


def read_framed_csv(filepath, columns: list = OUTPUT_COLUMNS) -> pd.DataFrame:
    """The rows of a framed_csv file, under columns, once its PASSPORT and FIN lines are checked."""
    header, _, rest = Path(filepath).read_text(encoding='utf-8').partition('\n')
    body, _, footer = rest.rstrip('\n').rpartition('\n')

    if header.split(';')[0] != HEADER_MARKER or len(header.split(';')) != 3:
        raise ValueError(f"{filepath}: first line is not {HEADER_MARKER};<date>;<heure>: {header!r}")
    if body:
        df = pd.read_csv(io.StringIO(body), sep=';', header=None, names=columns, dtype=str,
                         keep_default_na=False)
    else:
        df = pd.DataFrame(columns=columns, dtype=str)
    if footer != f"{FOOTER_MARKER};{len(df)}":
        raise ValueError(f"{filepath}: last line is not {FOOTER_MARKER};{len(df)}: {footer!r}")
    return df


def allocate_sample(counts: pd.Series, n: int) -> pd.Series:
    """How many rows to draw from each group of counts, n in all, at least 1 per group.

    Each group gets 1, then the n - k places left are shared in proportion to count - 1 by
    largest remainder, so no group gets more than it has. Every row is kept when n >= total.
    """
    total, k = int(counts.sum()), len(counts)
    if n >= total:
        return counts.copy()
    if n < k:
        raise ValueError(f"a sample of {n} cannot hold the {k} groups")

    quotas = (counts - 1) * (n - k) / (total - k)
    allocation = np.floor(quotas).astype(int)
    left = (n - k) - int(allocation.sum())
    largest_remainders = (quotas - allocation).sort_values(ascending=False, kind='stable').index[:left]
    allocation[largest_remainders] += 1
    return allocation + 1


def _draw(df: pd.DataFrame, group_column: str, n: int, seed: int) -> pd.DataFrame:
    """n rows of df, at least one per group_column value, in proportion to each group's size."""
    allocation = allocate_sample(df[group_column].value_counts(sort=False), n)
    rng = np.random.default_rng(seed)
    return pd.concat([group.sample(n=int(allocation[value]), random_state=rng)
                      for value, group in df.groupby(group_column, sort=True)])


def sample_output(df_output: pd.DataFrame, n: int = SAMPLE_SIZE, seed: int = SAMPLE_SEED) -> pd.DataFrame:
    """n rows of format_output's export, at least one per CODORG, in proportion to each caisse.

    The draw is reproducible for a given seed. The sample is sorted as the export is.
    """
    return format_output(_draw(df_output, 'CODORG', n, seed))


def non_retrouves_population(df_unmatched: pd.DataFrame) -> pd.DataFrame:
    """The code, situation (SITUATION_LABELS) and motif of the inscrits without a matricule the
    export did not find.

    df_unmatched is the export's cnaf-non-retrouves file: its MOTIF_NOT_FOUND rows had a
    matricule and are left out, and so is a row without a code, which the worker cannot know.
    """
    df = df_unmatched[(df_unmatched['motif'] != MOTIF_NOT_FOUND)
                      & (df_unmatched['id_psp'].str.strip() != '')]
    df = df.drop_duplicates(subset='id_psp')[['id_psp', 'situation', 'motif']]
    return df.assign(situation=df['situation'].replace(SITUATION_LABELS)).reset_index(drop=True)


def _enfant_qf(row: dict) -> dict:
    """The child's entry in the CAF's enfants list, as the FranceConnect pipeline finds it."""
    return clean_fc_lib._entree_qf_de_l_enfant(row) or {}


def non_retrouves_rows(df_population: pd.DataFrame, df_worker: pd.DataFrame) -> pd.DataFrame:
    """What the worker knows of each code of df_population, as NON_RETROUVES_COLUMNS plus motif.

    df_worker is cnaf_non_retrouves_fc_export.sql's output (WORKER_COLUMNS). A code it lacks
    has nothing to send and is left out. enfant_ is empty on a 'self' code or when no entry of
    the CAF's answer matches the child. Its birthdates, JJ/MM/AAAA or ISO depending on the caisse,
    all come out ISO.
    """
    df = df_population.merge(df_worker[WORKER_COLUMNS], on='id_psp')
    enfants = pd.DataFrame([_enfant_qf(row) for row in df.to_dict('records')],
                           index=df.index, columns=QF_PERSONNE_FIELDS)
    df = df.assign(**{f"enfant_{field}": enfants[field].map(clean_fc_lib._texte)
                      for field in QF_PERSONNE_FIELDS})
    df[QF_DATE_COLUMNS] = df[QF_DATE_COLUMNS].apply(lambda dates: dates.map(clean_fc_lib._to_iso_birthdate))
    return df[[*NON_RETROUVES_COLUMNS, 'motif']].reset_index(drop=True)


def sample_non_retrouves(df_rows: pd.DataFrame, n: int = SAMPLE_SIZE,
                         seed: int = SAMPLE_SEED) -> pd.DataFrame:
    """n of non_retrouves_rows' rows, at least one per motif, in proportion to each, sorted by
    FranceConnect identity. The motif is not written."""
    return (_draw(df_rows, 'motif', n, seed)
            .sort_values(NON_RETROUVES_SORT, kind='stable')[NON_RETROUVES_COLUMNS]
            .reset_index(drop=True))
