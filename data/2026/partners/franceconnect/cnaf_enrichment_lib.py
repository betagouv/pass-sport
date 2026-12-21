"""Complete the FranceConnect CAF beneficiaries about to get a new code with the CNAF's
matricule, code organisme and address.

API Particulier gives no allocataire number, no caisse and no address: a code minted by the
FranceConnect cron left LCA and lamp01 without them. The child is looked up in the two raw
CNAF files (lamp01's cnaf_fichiers_bruts, read by export_cnaf_candidats.sql) with the matching
of cnaf_matricule_fc_lca_matching: beneficiary nom, prénom and birthdate, allocataire nom and
prénom, plus the anti-homonym criteria. Only a 'unique' verdict completes the row, as for the
CNAF export of the inscrits (cnaf_inscrits_lib).

Each beneficiary is tried under both names of the child and of the allocataire (birth and
usage name, as match_beneficiaires.sql does), and under the conjoint the CAF named in its
quotient_familial answer: the CNAF's responsable du dossier may be the other parent. A child
reached through the conjoint only is not completed (completable): the files sent to the CAF
carry FranceConnect's allocataire, whose nom and prénom must match the matricule's holder.

A 'unique' child the CNAF ties to a code already in beneficiaires gets that code back instead of
a new one (existing_codes): diagnostic_cnaf_faux_positifs.py found no such code held by another
child.

Only the matricule, the code organisme and the address are added. nom and prénom stay those of
FranceConnect, which match_beneficiaires.sql relies on to find these codes again.

Called by fc_pipeline.enrich_cnaf. Functions are pure. See test_cnaf_enrichment_lib.py.
"""

import json
import sys
from pathlib import Path

import pandas as pd

_CNAF_DIR = Path(__file__).resolve().parent.parent / 'cnaf'
if str(_CNAF_DIR) not in sys.path:
    sys.path.append(str(_CNAF_DIR))

import clean_cnaf_lib as cnaf  # noqa: E402
import cnaf_inscrits_lib as inscrits  # noqa: E402
import cnaf_matricule_fc_lca_matching as matching  # noqa: E402
import partners_lib as partners  # noqa: E402

ORGANISME = 'CAF'

# What export_cnaf_candidats.sql reads from fc_2026_non_apparies.csv, in fc_pipeline.clean's
# order: its \copy checks the header (header match), names and order.
CNAF_EXPORT_INPUT_COLUMNS = [
    'eligibility_result_id', 'nom', 'prenom', 'date_naissance', 'genre', 'situation',
    'organisme', 'allocataire', 'adresse_allocataire',
]
SITUATIONS = ('jeune', 'AEEH', 'AAH')

REPORT_COLUMNS = [
    'eligibility_result_id', 'situation', 'verdict', 'score', 'matricule', 'code_organisme',
    'fichier', 'via_conjoint', 'deja_en_base', 'id_psp_en_base', 'enfant_seul_matricules',
    'criteres_concordants',
]

# writeback_confirmed.sql's input, as match_beneficiaires.sql writes it
CONFIRMED_COLUMNS = ['eligibility_result_id', 'id_psp']

# The repair of the codes already minted (fc_pipeline.matricules_cnaf_build): what
# reparation_codes_fc_*.sql read, and the codes whose child already held another CAF code
REPAIR_COLUMNS = ['id_psp', 'matricule', 'code_organisme', 'adresse_allocataire']
DUPLICATE_COLUMNS = [
    'id_psp', 'id_psp_en_base', 'matricule', 'code_organisme', 'eligibility_result_id',
    'score', 'via_conjoint', 'complete',
]

# Both identities of the pair kept, for a side by side review (diagnostic_cnaf_faux_positifs.py)
PAIR_IDENTITY_COLUMNS = {
    'persona': 'persona',
    'nom': 'fc_nom', 'prenom': 'fc_prenom', 'allocataire_nom': 'fc_allocataire_nom',
    'allocataire_prenom': 'fc_allocataire_prenom',
    'allocataire_date_naissance': 'fc_allocataire_date_naissance',
    'nom_cnaf': 'cnaf_nom', 'prenom_cnaf': 'cnaf_prenom', 'allocataire-nom': 'cnaf_allocataire_nom',
    'allocataire-nom_naissance': 'cnaf_allocataire_nom_naissance',
    'allocataire-prenom': 'cnaf_allocataire_prenom',
    'allocataire-date_naissance': 'cnaf_allocataire_date_naissance',
}

# persona -> its MATCH_COLUMNS (birth name, usage name, prénom, birthdate, qualité)
_PERSONAS = {
    'connecte': ('allocataire_nom', 'allocataire_nom_usage', 'allocataire_prenom',
                 'allocataire_date_naissance', 'allocataire_qualite'),
    'conjoint': ('conjoint_nom', 'conjoint_nom_usage', 'conjoint_prenom',
                 'conjoint_date_naissance', 'conjoint_qualite'),
}


def select_caf(df_psp: pd.DataFrame) -> pd.Series:
    """The rows the CNAF files may hold: CAF, in a situation the CNAF exported."""
    return (df_psp['organisme'] == ORGANISME) & df_psp['situation'].isin(SITUATIONS)


def build_personas(df_candidates: pd.DataFrame) -> pd.DataFrame:
    """The match candidates (clean_fc_lib.MATCH_COLUMNS) as matching.LCA_COLUMNS rows, plus persona.

    One row per name of the child times name of each allocataire persona, empty names left out.
    """
    rows = []
    for nom_beneficiaire in ('beneficiaire_nom', 'beneficiaire_nom_usage'):
        for persona, (nom, nom_usage, prenom, date_naissance, qualite) in _PERSONAS.items():
            for nom_allocataire in (nom, nom_usage):
                rows.append(pd.DataFrame({
                    'beneficiaire_id': df_candidates['eligibility_result_id'],
                    'situation': df_candidates['situation'],
                    'genre': df_candidates['beneficiaire_genre'],
                    'nom': df_candidates[nom_beneficiaire],
                    'prenom': df_candidates['beneficiaire_prenom'],
                    'date_naissance': df_candidates['beneficiaire_date_naissance'],
                    'allocataire_qualite': df_candidates[qualite],
                    'allocataire_nom': df_candidates[nom_allocataire],
                    'allocataire_prenom': df_candidates[prenom],
                    'allocataire_date_naissance': df_candidates[date_naissance],
                    'allocataire_code_insee_naissance': '',
                    'persona': persona,
                }))
    df = pd.concat(rows, ignore_index=True).fillna('')
    df = df[(df['nom'] != '') & (df['allocataire_nom'] != '')]
    return df.drop_duplicates(ignore_index=True)


def match_cnaf(df_candidates: pd.DataFrame, df_cnaf_table: pd.DataFrame) -> pd.DataFrame:
    """One row per candidate: its verdict and, when 'unique', the CNAF row kept (REPORT_COLUMNS,
    plus the pair's two identities under PAIR_IDENTITY_COLUMNS).

    df_cnaf_table is the output of export_cnaf_candidats.sql, read as strings.
    """
    df_beneficiaires = df_candidates.rename(
        columns={'eligibility_result_id': 'beneficiaire_id'})[['beneficiaire_id', 'situation']]
    df_cnaf = inscrits.from_cnaf_table(df_cnaf_table).assign(
        deja_en_base=df_cnaf_table['deja_en_base'].isin(['t', 'true', 'True']),
        id_psp_en_base=df_cnaf_table['id_psp_en_base'])
    df_personas = build_personas(df_candidates)

    if df_personas.empty or df_cnaf.empty:
        pairs = None
    else:
        pairs = matching.score_paires(matching.match(df_personas, df_cnaf))

    if pairs is None or pairs.empty:
        report = df_beneficiaires.assign(verdict='aucun', enfant_seul_matricules=0)
        kept = pd.DataFrame(columns=['beneficiaire_id'])
    else:
        report, kept = matching.unique_matches(df_beneficiaires, pairs)

    kept = kept.reindex(columns=[
        'beneficiaire_id', 'score', 'allocataire-matricule', 'allocataire-code_organisme',
        'fichier', 'via_conjoint', 'deja_en_base', 'id_psp_en_base', 'criteres_concordants',
        *cnaf.ADDRESS_COLUMNS, *PAIR_IDENTITY_COLUMNS])
    report = (report[['beneficiaire_id', 'situation', 'verdict', 'enfant_seul_matricules']]
              .merge(kept, on='beneficiaire_id', how='left')
              .rename(columns={'beneficiaire_id': 'eligibility_result_id',
                               'allocataire-matricule': 'matricule',
                               'allocataire-code_organisme': 'code_organisme',
                               **PAIR_IDENTITY_COLUMNS}))
    return report


def _complete_allocataire(allocataire: str, matricule: str, code_organisme: str) -> str:
    completed = json.loads(allocataire) | {'matricule': matricule, 'code_organisme': code_organisme}
    return json.dumps({k: v for k, v in completed.items() if v not in (None, '')},
                      ensure_ascii=False)


def _cnaf_address(row: pd.Series) -> str:
    return partners.to_json_adresse_without_null(
        {column: row[column] or None for column in cnaf.ADDRESS_COLUMNS})


def completable(report: pd.DataFrame) -> pd.Series:
    """The 'unique' rows the connected allocataire reached: those that get the CNAF data."""
    return (report['verdict'] == 'unique') & ~report['via_conjoint'].eq(True)


def enrich(df_psp: pd.DataFrame, df_candidates: pd.DataFrame,
           df_cnaf_table: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """df_psp with its completable CAF rows completed, and the report of every CAF row tried.

    df_psp is the cleaned CSV (PSP schema, eligibility_result_id included), df_candidates
    the match candidates clean wrote for the same run, df_cnaf_table export_cnaf_candidats.sql's
    output. The allocataire JSON gains matricule and code_organisme, adresse_allocataire is
    replaced by the CNAF's address. Every other row comes back unchanged.
    """
    caf_ids = df_psp.loc[select_caf(df_psp), 'eligibility_result_id']
    df_candidates = df_candidates[df_candidates['eligibility_result_id'].isin(caf_ids)]
    report = match_cnaf(df_candidates, df_cnaf_table)

    found = report[completable(report)].set_index('eligibility_result_id')
    df = df_psp.copy()
    to_complete = df['eligibility_result_id'].isin(found.index)
    rows = found.loc[df.loc[to_complete, 'eligibility_result_id']]
    df.loc[to_complete, 'allocataire'] = [
        _complete_allocataire(allocataire, matricule, code_organisme)
        for allocataire, matricule, code_organisme in zip(
            df.loc[to_complete, 'allocataire'], rows['matricule'], rows['code_organisme'])]
    df.loc[to_complete, 'adresse_allocataire'] = [_cnaf_address(row) for _, row in rows.iterrows()]

    return df, report[REPORT_COLUMNS]


def existing_codes(report: pd.DataFrame) -> pd.DataFrame:
    """The 'unique' rows whose child already holds a code under the CNAF matricule, with the
    oldest of its codes (id_psp_en_base is ordered by created_at)."""
    # astype: without any CNAF pair the column is all NaN, float64, which .str refuses
    en_base = report['id_psp_en_base'].fillna('').astype(str)
    found = (report['verdict'] == 'unique') & en_base.ne('')
    return pd.DataFrame({'eligibility_result_id': report.loc[found, 'eligibility_result_id'],
                         'id_psp': en_base[found].str.split('|').str[0]},
                        columns=CONFIRMED_COLUMNS)


def without_own_code(report: pd.DataFrame, codes: pd.DataFrame) -> pd.DataFrame:
    """The report of already minted codes, with each one's own code taken out of id_psp_en_base.

    codes holds the eligibility_result_id;id_psp of every code. Once repaired, a code carries
    its matricule and export_cnaf_candidats.sql lists it among the codes already there: a
    replay must not take it for a duplicate of itself.
    """
    report = report.merge(codes, on='eligibility_result_id', how='left', validate='one_to_one')
    en_base = report['id_psp_en_base'].fillna('').astype(str)
    report['id_psp_en_base'] = [
        '|'.join(code for code in others.split('|') if code and code != own)
        for others, own in zip(en_base, report['id_psp'].fillna(''))]
    report['deja_en_base'] = report['id_psp_en_base'] != ''
    return report


def repair_rows(codes: pd.DataFrame, df_complete: pd.DataFrame,
                report: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The REPAIR_COLUMNS row of every minted code, and the DUPLICATE_COLUMNS of the duplicates.

    codes holds every code (eligibility_result_id;id_psp), df_complete and report are enrich's
    output on the codes clean kept, report passed through without_own_code. A completable code
    gets the CNAF matricule, code organisme and address enrich wrote; any other code, among them
    a 'unique' reached through the conjoint and those clean left out, gets empty values: only its
    origine is written. Every 'unique' duplicate is listed, complete telling whether it got them.
    """
    found = report[completable(report)]
    adresses = df_complete.set_index('eligibility_result_id')['adresse_allocataire']
    completed = pd.DataFrame({
        'eligibility_result_id': found['eligibility_result_id'],
        'matricule': found['matricule'],
        'code_organisme': found['code_organisme'],
        'adresse_allocataire': adresses.reindex(found['eligibility_result_id']).to_numpy(),
    })
    rows = codes.merge(completed, on='eligibility_result_id', how='left', validate='one_to_one')
    rows = rows[REPAIR_COLUMNS].fillna('')

    unique = report.assign(complete=completable(report))
    unique = unique[unique['verdict'] == 'unique']
    duplicates = unique[unique['deja_en_base'].eq(True)].reindex(columns=DUPLICATE_COLUMNS)
    return rows, duplicates


def summarize(report: pd.DataFrame) -> dict:
    """Counts only, for the cron log."""
    unique = report[report['verdict'] == 'unique']
    return {
        'candidats_caf': len(report),
        'completes': int(completable(report).sum()),
        'ambigus': int((report['verdict'] == 'ambigu').sum()),
        'aucun': int((report['verdict'] == 'aucun').sum()),
        'enfant_seul_allocataire_different': int(
            ((report['verdict'] == 'aucun') & (report['enfant_seul_matricules'] > 0)).sum()),
        'non_completes_via_conjoint': int(unique['via_conjoint'].eq(True).sum()),
        'codes_redonnes': len(existing_codes(report)),
    }
