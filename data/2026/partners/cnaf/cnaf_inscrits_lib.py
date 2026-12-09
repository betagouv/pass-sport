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

allocate_sample and sample_output draw the sample of the export sent to the CNAF, by
07_12_2026_echantillon_cnaf_inscrits.py. non_retrouves_rows and sample_non_retrouves draw, in the
export's columns and more, the one of the inscrits without a matricule found nowhere, by
08_12_2026_echantillon_cnaf_non_retrouves.py.

Used by 25_11_2026_export_cnaf_inscrits.py. Functions are pure, like the rest of the partner
libs. See test_cnaf_inscrits_lib.py.
"""

import json

import numpy as np
import pandas as pd

import clean_cnaf_lib as cnaf
import cnaf_matricule_fc_lca_matching as fc
import partners_lib as partners
from utils.data_utils import unaccent_and_upper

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

# The sample of the inscrits found nowhere: OUTPUT_COLUMNS, then whatever else may help the CAF
# find them. Raw CNAF names where the CNAF has the field, CONJ_ for the household's other
# allocataire, as the CAF named it in its quotient_familial answer.
NON_RETROUVES_COLUMNS = OUTPUT_COLUMNS + [
    'QUALDOS', 'COMMUNENAIDOS', 'PAYSNAIDOS', 'ADRMAIL', 'NUMTEL',
    'ADRESSE_VOIE', 'ADRESSE_CPLT', 'ADRESSE_CODE_POSTAL', 'ADRESSE_COMMUNE', 'NUMINSEE',
    'CONJ_QUALDOS', 'CONJ_RESPDOS', 'CONJ_NOMNAIDOS', 'CONJ_PRENOMDOS', 'CONJ_DTNAIDOS',
    'CONJ_SEXDOS',
]

# What the CAF's quotient_familial answer tells of each household, by code, as
# clean_fc_lib.resolve_allocataire_caf and resolve_allocataire_conjoint resolve it.
FOYER_COLUMNS = ['id_psp', 'match-allocataire_nom_usage', *CONJOINT_COLUMNS[1:], 'match-conjoint_genre']

SEXE_BY_QUALITE = {'M': 'M', 'MME': 'F', 'MLLE': 'F'}
SEXE_BY_GENRE_PIVOT = {'male': 'M', 'female': 'F'}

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


def format_output(df_matched: pd.DataFrame, columns: list = OUTPUT_COLUMNS) -> pd.DataFrame:
    """columns, with no duplicate rows, sorted by caisse.

    CODORG is sorted as a number, so '21' comes before '143'.
    """
    df = df_matched.rename(columns={'NOMENF': 'NOM_BENEF'})[columns].drop_duplicates()
    return (df.assign(_codorg=pd.to_numeric(df['CODORG'], errors='coerce'))
              .sort_values(['_codorg', 'CODORG', 'MATRICULE', 'NOM_BENEF', 'PRENOMENF'],
                           kind='stable')
              .drop(columns='_codorg')
              .reset_index(drop=True))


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


def _to_cnaf_date(values: pd.Series) -> pd.Series:
    """'AAAA-MM-JJ[...]' -> 'JJ/MM/AAAA', as the raw CNAF files write dates. Unparsable -> ''."""
    return (pd.to_datetime(values.str.strip().str[:10], format='%Y-%m-%d', errors='coerce')
            .dt.strftime('%d/%m/%Y').fillna(''))


def _json_field(values: pd.Series, key: str) -> pd.Series:
    """values[key] of each JSON object of values, '' when missing."""
    return values.map(lambda value: str(json.loads(value or '{}').get(key) or ''))


def non_retrouves_rows(df_inscrits: pd.DataFrame, df_unmatched: pd.DataFrame,
                       df_foyers: pd.DataFrame) -> pd.DataFrame:
    """The inscrits without a matricule the export did not find, as NON_RETROUVES_COLUMNS plus motif.

    df_unmatched is the export's cnaf-non-retrouves file: its MOTIF_NOT_FOUND rows had a
    matricule and are left out. Nothing locates these households, so CODORG and MATRICULE stay
    empty. The allocataire nom is the FranceConnect family_name, a birth name, hence NOMNAIDOS.
    df_foyers (FOYER_COLUMNS, one row per id_psp) gives the usage name (RESPDOS) and the
    conjoint, when the CAF's quotient_familial answer names them.
    """
    motifs = (df_unmatched.loc[df_unmatched['motif'] != MOTIF_NOT_FOUND]
              .drop_duplicates(subset='beneficiaire_id').set_index('beneficiaire_id')['motif'])
    df = select_cnaf_inscrits_sans_matricule(df_inscrits)
    df = (df[df['beneficiaire_id'].isin(motifs.index)]
          .merge(df_foyers.loc[df_foyers['id_psp'] != '', FOYER_COLUMNS], on='id_psp', how='left')
          .fillna(''))
    qualite = df['allocataire_qualite'].str.strip()
    rows = pd.DataFrame({
        'CODORG': '',
        'MATRICULE': '',
        'RESPDOS': df['match-allocataire_nom_usage'],
        'NOMNAIDOS': df['allocataire_nom'],
        'PRENOMDOS': df['allocataire_prenom'],
        'DTNAIDOS': _to_cnaf_date(df['allocataire_date_naissance']),
        'SEXDOS': qualite.str.upper().map(SEXE_BY_QUALITE).fillna(''),
        'NOMENF': df['nom'],
        'PRENOMENF': df['prenom'],
        'DTNAIENF': _to_cnaf_date(df['date_naissance']),
        'SEXENF': df['genre'],
        'QUALDOS': qualite,
        'COMMUNENAIDOS': _json_field(df['allocataire_json'], 'code_insee_commune_naissance'),
        'PAYSNAIDOS': _json_field(df['allocataire_json'], 'code_pays_naissance'),
        'ADRMAIL': df['allocataire_courriel'],
        'NUMTEL': df['allocataire_telephone'],
        'ADRESSE_VOIE': df['adresse_allocataire_voie'],
        'ADRESSE_CPLT': df['adresse_allocataire_cplt_adresse'],
        'ADRESSE_CODE_POSTAL': df['adresse_allocataire_code_postal'],
        'ADRESSE_COMMUNE': df['adresse_allocataire_commune'],
        'NUMINSEE': df['adresse_allocataire_code_insee'],
        'CONJ_QUALDOS': df['match-conjoint_qualite'],
        'CONJ_RESPDOS': df['match-conjoint_nom_usage'],
        'CONJ_NOMNAIDOS': df['match-conjoint_nom_naissance'],
        'CONJ_PRENOMDOS': df['match-conjoint_prenom'],
        'CONJ_DTNAIDOS': _to_cnaf_date(df['match-conjoint_date_naissance']),
        'CONJ_SEXDOS': df['match-conjoint_genre'].map(SEXE_BY_GENRE_PIVOT).fillna(''),
        'motif': df['beneficiaire_id'].map(motifs),
    }, index=df.index)
    # Two beneficiaries with the same identity would give the very same row: written once
    return rows.drop_duplicates(subset=rows.columns.drop('motif')).reset_index(drop=True)


def sample_non_retrouves(df_rows: pd.DataFrame, n: int = SAMPLE_SIZE,
                         seed: int = SAMPLE_SEED) -> pd.DataFrame:
    """n of non_retrouves_rows' rows, at least one per motif, in proportion to each, sorted as
    the export is. The motif is not written."""
    return format_output(_draw(df_rows, 'motif', n, seed), NON_RETROUVES_COLUMNS)
