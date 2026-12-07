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
07_12_2026_echantillon_cnaf_inscrits.py.

Used by 25_11_2026_export_cnaf_inscrits.py. Functions are pure, like the rest of the partner
libs. See test_cnaf_inscrits_lib.py.
"""

import numpy as np
import pandas as pd

import clean_cnaf_lib as cnaf
import cnaf_matricule_fc_lca_matching as fc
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
    """Both raw files shaped for the identity matching, each row carrying its RAW_COLUMNS and file."""
    return pd.concat([
        fc.shape_cnaf_ars(df_first, passthrough=df_first[RAW_COLUMNS].assign(fichier=1)),
        fc.shape_cnaf_aeeh(df_aeeh, passthrough=align_aeeh_export(df_aeeh).assign(fichier=2)),
    ], ignore_index=True)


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
    df_verdicts = fc.verdicts(df_lca, pairs).set_index('beneficiaire_id')
    verdicts = df_verdicts['verdict'].mask(
        (df_verdicts['verdict'] == 'aucun') & (df_verdicts['enfant_seul_matricules'] > 0),
        MOTIF_OTHER_ALLOCATAIRE)

    unique_ids = verdicts.index[verdicts == 'unique']
    kept = pairs[pairs['enfant_ok'] & pairs['allocataire_ok'] & ~pairs['rejet']
                 & pairs['beneficiaire_id'].isin(unique_ids)]
    kept = kept.assign(meme_situation=kept['situation']
                       == kept['ORIGINESELECTION'].map(cnaf.SITUATION_BY_ORIGIN))
    connected_ids = kept.loc[kept['persona'] == 'connecte', 'beneficiaire_id']
    df_matched = (kept
                  .sort_values(['beneficiaire_id', 'meme_situation', 'fichier', 'score'],
                               ascending=[True, False, True, False], kind='stable')
                  .drop_duplicates(subset='beneficiaire_id')
                  .assign(via_conjoint=lambda df: ~df['beneficiaire_id'].isin(connected_ids))
                  [['beneficiaire_id', 'situation', 'fichier', 'via_conjoint', *RAW_COLUMNS]]
                  .reset_index(drop=True))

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


def format_output(df_matched: pd.DataFrame) -> pd.DataFrame:
    """OUTPUT_COLUMNS, with no duplicate rows, sorted by caisse.

    CODORG is sorted as a number, so '21' comes before '143'.
    """
    df = df_matched.rename(columns={'NOMENF': 'NOM_BENEF'})[OUTPUT_COLUMNS].drop_duplicates()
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


def sample_output(df_output: pd.DataFrame, n: int = SAMPLE_SIZE, seed: int = SAMPLE_SEED) -> pd.DataFrame:
    """n rows of format_output's export, at least one per CODORG, in proportion to each caisse.

    The draw is reproducible for a given seed. The sample is sorted as the export is.
    """
    allocation = allocate_sample(df_output['CODORG'].value_counts(sort=False), n)
    rng = np.random.default_rng(seed)
    df = pd.concat([group.sample(n=int(allocation[codorg]), random_state=rng)
                    for codorg, group in df_output.groupby('CODORG', sort=True)])
    return format_output(df)
