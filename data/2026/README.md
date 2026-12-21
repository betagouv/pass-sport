# Data flow

Notebook paths below are relative to [partners/](partners/), except ⑨ which is relative to
this folder. Each partner owns a subfolder holding its notebooks, its extracted library, its
tests and its data files.

What the partners routed through qf-batch have in common — the eligibility windows, the
quotient-familial threshold, the deduplication key, the JSON output schema and the route
selection — lives once in [partners/partners_lib.py](partners/partners_lib.py) (tests in
[partners/test_partners_lib.py](partners/test_partners_lib.py)). A partner's own module only
holds what its file looks like: its raw column names, its date and genre encodings, its
quirks.

Step ③ works the same way: the campaign's default columns and the code generation live in
[partners/generate_codes_lib.py](partners/generate_codes_lib.py), on top of the year-agnostic
drawing and bookkeeping of [utils/codes_utils.py](../utils/codes_utils.py).

CNOUS is the one source with no ③ after it. A boursier is their own allocataire, so there is
no household to resolve, no `quotient_familial` call and no qf-batch checkpoint: its single
notebook ④ runs from the raw export to the injectable file, calling those very same
default-column and code-drawing functions at the end. It seeds the drawing with
`EXISTING_CODES_PATHFILE_2026` and rewrites it exactly as ③ does, so codes stay unique across
the campaign whichever notebook drew them.

The CNOUS/MSE delivery of 2026-10-27 — seven files, many boursiers already coded in September —
goes through [partners/cnous/run_cnous_boursiers.sh](partners/cnous/run_cnous_boursiers.sh)
instead, a one-shot run (stop the FranceConnect and Grist/DN crons first). Its Python script,
[27_10_2026_clean_cnous_boursiers.py](partners/cnous/27_10_2026_clean_cnous_boursiers.py), cleans
each file like ④ (`clean_cnous_lib.clean_cnous_rows`), completes the birth countries MSE left
empty from `v_pays_territoire_2026.csv`, and sets aside the boursiers lamp01 already holds (INE,
courriel or identity). The script then drops the coded file in `/nfs/run` and injects lamp01 once
production holds it, as `run_grist_dn.sh` does. A later CNOUS delivery in the same format goes
through the same runner, its files given as arguments (`./run_cnous_boursiers.sh <fichier.csv>`):
the boursiers an earlier run injected are in the fresh lamp01 export, and set aside on the same
criteria.

The CNOUS export of 2026-12-21 is another format — 38 named columns, ISO-8859-1 — and goes through
[run_cnous_december_2026.sh](partners/cnous/2026-12-21-cnous/run_cnous_december_2026.sh) (⑦), a
one-shot run (stop the FranceConnect and Grist/DN crons first):

```bash
/srv/pass-sport/data/2026/partners/cnous/2026-12-21-cnous/run_cnous_december_2026.sh --dry-run
```

It reads `/srv/pass-sport/data/2026/partners/cnous/2026_12_21_export.csv`, or the absolute path
given as argument.
[cnous_pipeline_december_2026.py](partners/cnous/2026-12-21-cnous/cnous_pipeline_december_2026.py)
brings the export to the 19 columns of ④ and cleans it the same way, keeping the first prénom
only. Dropped to `rejets.csv`: a `Radiation` other than `N`, no birthdate, born after 2010-12-31,
a duplicate. The bourse statuses are only counted in the run log. Who already holds a code is set
aside by `match_beneficiaires.sql`, then on INE, courriel or identity (`deja-en-base.csv`); who
the SQL reaches without a single answer gets no code either (`a-verifier.csv`). Once production
then lamp01 hold the codes, the runner executes ⑨ and leaves `link-mobility.csv`, the file to hand
over to Link Mobility, in its run directory: the boursiers without an email hold a code but are
not in it.

The CPS de Saint-Pierre-et-Miquelon file of 2026-11-17 goes through
[partners/spm/run_spm.sh](partners/spm/run_spm.sh), a one-shot run of the same shape (stop the
FranceConnect and Grist/DN crons first). Its rows are filed as MSA under code organisme 459. The
CPS flags no situation, so
[18_11_2026_clean_spm.py](partners/spm/18_11_2026_clean_spm.py) reads it off the row:

- allocataire = bénéficiaire → AAH;
- otherwise, a quotient familial given → jeune (QF < 700);
- otherwise → AEEH.

It then applies the shared windows, sets aside who lamp01 already holds, and draws the codes.
Unlike the CNOUS run, the runner also mails them once lamp01 holds them, through
`pnpm codes:partner-emails`: `code_direct_aah`, or `code_indirect` for a parent. See
[partners/spm/README.md](partners/spm/README.md).

Steps ⑩ ③ ⑪ are also driven unattended, by
[partners/franceconnect/run_fc_pipeline.sh](partners/franceconnect/run_fc_pipeline.sh) — the
only source whose input is a live table rather than a frozen export, hence a cron rather than
a one-shot notebook run. It calls the very same functions the notebooks do.

Step ⑫ is the only one outside the chain: it produces nothing the campaign consumes and draws
no code. `DB_CNAF_EXPORT_2026` carries the 8 site-facing columns and nothing else, so a code
handed out at ③ has lost its matricule, its address lines and its ORIGINESELECTION. ⑫ replays
①a from the raw CNAF file without any of its column drops and merges the result onto the coded
rows, giving each `id_psp` those columns back. It is safe to run at any time and as often as
needed — it writes no qf-batch input, touches no parquet and rewrites no code list.

## Running a notebook without a graphical interface

The processing machine is headless, so the notebooks are executed with `nbconvert` rather
than opened. They are **not** converted to `.py`: the business logic already lives in the
tested `*_lib.py` modules, and what remains in the `.ipynb` is the run-by-run reporting —
rejected rows, padded INSEE codes, birth-country labels without a COG match — which
`nbconvert` preserves and a conversion would discard.

`nb <notebook.ipynb>` is a shell function predefined for every operator session (see below) —
there is nothing to source or redefine, it is already there on login:

```bash
cd data/2026/partners
nb msa/clean_msa_1_before_qf_batch.ipynb   # ②a writes the qf-batch input + the parquet
systemctl start pass-sport-qf-batch@msa    #    the API batch, detached (up to a week)
nb msa/clean_msa_2_after_qf_batch.ipynb    # ②b joins the verdict, writes DB_MSA_EXPORT_2026
```

`--inplace` makes the executed notebook *be* the run's report, read exactly as if it had run
on screen: `data/.gitignore` does not cover `.ipynb`, so `git diff` shows the counts and
`git checkout` puts the notebook back when you would rather not keep them.
`--ExecutePreprocessor.timeout=-1` lifts the 30 s per-cell default, which would otherwise kill
the read of a several-hundred-thousand-row export. For a report to `scp` back, `--to html` on
the already-executed notebook (so without `--execute`).

Three prerequisites, all handled by [deploy/ansible/](../../deploy/ansible/): the `data/.venv`
virtualenv, its Jupyter kernel registered under the name `python3` — the name all 15 notebooks
declare, without which `nbconvert` fails on `No such kernel named python3` — and the `nb`
function itself, dropped at `/etc/profile.d/pass-sport-nb.sh` and scoped to the operator group
(see [deploy/ansible/README.md](../../deploy/ansible/README.md)). Being a `/etc/profile.d`
script, it only loads in a *login* shell — same caveat as the sibling `umask 007`.

```mermaid
flowchart TB
    classDef rawFile fill:#d4e6f1,stroke:#2980b9,color:#000
    classDef cleanedFile fill:#d5f5e3,stroke:#27ae60,color:#000
    classDef finalFile fill:#a9dfbf,stroke:#1e8449,color:#000
    classDef campaignFile fill:#fdebd0,stroke:#e67e22,color:#000
    classDef sharedInput fill:#e8daef,stroke:#8e44ad,color:#000

    EXISTING_CODES[("Existing codes\n2026")]:::sharedInput

    CNAF_RAW[("CNAF_PATHFILE_2026\nCSV / ASCII / sep=;")]:::rawFile
    CNAF_RAW_10_06[("CNAF_PATHFILE_10_06_2026\nCSV / ASCII / sep=;\nARS/AEEH only, no AAH")]:::rawFile
    MSA_RAW[("MSA_PATHFILE_2026\nCSV / utf-8-sig / sep=;")]:::rawFile
    CNOUS_RAW[("CNOUS_PATHFILE_2026\nCSV / UTF-8 / sep=;")]:::rawFile
    CNOUS_DEC_RAW[("cnous/2026_12_21_export.csv\nCSV / ISO-8859-1 / sep=; / 38 columns")]:::rawFile

    subgraph CNAF_NB1["①a cnaf/clean_cnaf_1_before_qf_batch.ipynb"]
        c1["Load CSV · drop last row\nstrip whitespace\nextract postal + commune from ADRLIG5"]
        c2["Map columns → PSP schema · organisme='CAF'\nsituation = CNAF's own ORIGINESELECTION\n(AAH/ARS→jeune/AEEH), no more DOB+name guessing"]
        c2b["Dedup ARS rows by allocataire (1 quotient_familial\ncall per household, not per child) → qf-batch input CSV"]
        c3["Remove rows missing nom/prenom/dob/genre\nage floor 1996 · fix phone numbers · drop duplicates"]
        c4["Serialize allocataire + adresse_allocataire → JSON"]
        c1-->c2-->c2b-->c3-->c4
    end

    subgraph CNAF_NB2["①b cnaf/clean_cnaf_2_after_qf_batch.ipynb"]
        c4b["Join qf-batch verdict back onto every child\nof its allocataire (by matricule + code_organisme)"]
        c5["Select QF route\n6-17 ans + quotient < 700"]
        c4b-->c5
    end

    subgraph CNAF_NB2A["①b-bis cnaf/clean_cnaf_2a_aah_aeeh.ipynb  ·  no qf-batch, runs right after ①a"]
        c5aa["Select AAH (16-30) + AEEH (6-19)\nsituation already flagged by CNAF, no quotient_familial call"]
    end

    subgraph CNAF_AEEH_NB["①c cnaf/10_06_2026_clean_cnaf_aeeh.ipynb  ·  2026-10-06 export, no qf-batch"]
        ca1["Load CSV · strip whitespace\nmap columns → PSP schema · organisme='CAF'\nsituation = CNAF's own DRT (ARS→jeune/AEEH)"]
        ca2["Remove rows missing nom/prenom/dob/genre\nage floor 1996 · fix phone numbers · drop duplicates\nserialize allocataire + adresse_allocataire → JSON"]
        c5a["Select AEEH (6-19)\nsituation already flagged by CNAF, no quotient_familial call"]
        ca1-->ca2-->c5a
    end

    CNAF_RAW --> c1
    c2b -->|"CSV"| QF_BATCH[("qf-batch.ts\ndetached process, up to a week")]:::rawFile
    QF_BATCH -->|"CSV: qf_value/qf_status/qf_error"| c4b
    c4 -->|"CNAF_INTERMEDIATE_PATHFILE_2026\nParquet: cleaned benef rows waiting for the verdict"| c4b
    c4 -->|"CNAF_INTERMEDIATE_PATHFILE_2026"| c5aa
    CNAF_RAW_10_06 --> ca1

    c5 -->|"QF 6-17 + quotient < 700"| DB_CNAF[("DB_CNAF_EXPORT_2026\nCSV")]:::cleanedFile
    c5aa --> DB_CNAF_AAH_AEEH[("DB_CNAF_EXPORT_2026_AAH_AEEH\nCSV")]:::cleanedFile
    c5a --> DB_CNAF_AEEH_RAW[("DB_CNAF_EXPORT_2026_AEEH\nCSV")]:::cleanedFile

    subgraph CNAF_AEEH_DEDUP["①d cnaf/10_06_2026_cnaf_aeeh_deduplication.ipynb"]
        cd1["Drop beneficiaries already in LAMP\nkey: child nom/prenom/date de naissance/genre\n+ allocataire nom/prenom, LAMP-normalised"]
    end

    LAMP_EXPORT[("LAMP_BENEFICIAIRES_EXPORT_PATHFILE_2026\npublic.beneficiaires export")]:::rawFile
    DB_CNAF_AEEH_RAW --> cd1
    LAMP_EXPORT --> cd1
    cd1 --> DB_CNAF_AEEH[("DB_CNAF_EXPORT_2026_AEEH_DEDUPLICATED\nCSV")]:::cleanedFile

    subgraph MSA_NB1["②a msa/clean_msa_1_before_qf_batch.ipynb"]
        m1["Load CSV · strip whitespace\nmap 29 columns → PSP schema · organisme='MSA'\ngenre 1/2→M/F · dates %Y%m%d · pad INSEE & postal codes\nsituation = MSA's own prestation (ARS→jeune, AEH→AEEH)"]
        m2b["Dedup ARS rows by allocataire (1 quotient_familial\ncall per household, not per child) → qf-batch input CSV\nnom_usage = nom_destinataire, except under guardianship"]
        m3["Remove rows missing nom/prenom/dob/genre\nage floor 1996 · fix phone numbers · drop duplicates"]
        m4["Serialize allocataire + adresse_allocataire → JSON\n(+ birth details and nom_adresse_postale, MSA only)"]
        m1-->m2b-->m3-->m4
    end

    subgraph MSA_NB2["②b msa/clean_msa_2_after_qf_batch.ipynb"]
        m4b["Join qf-batch verdict back onto every child\nof its allocataire (by matricule + code_organisme)"]
        m5["Select QF route\n6-17 ans + quotient < 700"]
        m4b-->m5
    end

    subgraph MSA_NB2A["②b-bis msa/clean_msa_2a_aah_aeeh.ipynb  ·  no qf-batch, runs right after ②a"]
        m5a["Select AAH (16-30) + AEEH (6-19)\nsituation already flagged by MSA, no quotient_familial call"]
    end

    MSA_RAW --> m1
    m2b -->|"CSV"| QF_BATCH
    QF_BATCH -->|"CSV: qf_value/qf_status/qf_error"| m4b
    m4 -->|"MSA_INTERMEDIATE_PATHFILE_2026\nParquet: cleaned benef rows waiting for the verdict"| m4b
    m4 -->|"MSA_INTERMEDIATE_PATHFILE_2026"| m5a

    m5 -->|"QF 6-17 + quotient < 700"| DB_MSA[("DB_MSA_EXPORT_2026\nCSV")]:::cleanedFile
    m5a --> DB_MSA_AAH_AEEH[("DB_MSA_EXPORT_2026_AAH_AEEH\nCSV")]:::cleanedFile

    subgraph FC_NB["⑩ franceconnect/  ·  pas un fichier partenaire : une requête sur la prod"]
        fc0["export_eligible_pending.sql (tunnel Scalingo)\nverdict='eligible_pending' · dernier run par sub\nexclut ceux déjà servis (eligible_confirmed + code)"]
        fc1["clean_franceconnect.ipynb\nsituation redéduite des payloads API Particulier\ngenre des enfants retrouvé dans la réponse QF"]
        fc2["Serialize allocataire + adresse_allocataire → JSON\ndédup sur l'identité seule (un enfant, deux parents)"]
        fc0-->fc1-->fc2
    end

    ELIG_RESULTS[("eligibility_results\nPostgres Scalingo (prod)")]:::rawFile
    ELIG_RESULTS --> fc0
    fc2 -->|"DB_FC_EXPORT_2026\nCSV + eligibility_result_id"| DB_FC[("DB_FC_EXPORT_2026\nCSV")]:::cleanedFile

    subgraph FC_WB["⑪ franceconnect/writeback_codes.ipynb + writeback_verdict.sql"]
        wb1["Découpe le CSV daté en deux :\nfc_2026_writeback.csv (id + code)\net le CSV de prod, sans colonne technique"]
        wb2["UPDATE eligibility_results\nverdict → 'eligible_confirmed' · pass_sport_code"]
        wb3["check_writeback.sql : 0 bénéficiaire du passage\nencore en 'eligible_pending' — sinon rien n'est déposé"]
        wb1-->wb2-->wb3
    end

    subgraph MERGE_NB["③ generate_new_codes.ipynb  ·  run once per cleaned file"]
        mg1["Load ONE cleaned file (SOURCE = CNAF | CNAF_AAH_AEEH | CNAF_AEEH |\nMSA | MSA_AAH_AEEH | FC)\nexercice_id=5 · timestamps\nzrr/qpv/a_valider/refuser = False"]
        mg2["Generate unique id_psp codes\nformat: YY-XXXX-XXXX\nseeded with the existing codes"]
        mg3["Write YYYY-MM-DD-source-with-codes.csv\nrewrite the existing codes file with the new ones"]
        mg1-->mg2-->mg3
    end

    DB_CNAF --> mg1
    DB_CNAF_AAH_AEEH --> mg1
    DB_CNAF_AEEH --> mg1
    DB_MSA --> mg1
    DB_MSA_AAH_AEEH --> mg1
    DB_FC --> mg1
    EXISTING_CODES -.->|"seed"| mg2

    mg3 --> FINAL_DB[("one file per source\nCSV + id_psp")]:::finalFile
    mg3 -.->|"track used codes"| EXISTING_CODES

    %% Hors chaîne : ne produit rien que la campagne consomme, ne tire aucun code. Rend aux
    %% codes déjà distribués les colonnes que l'export ①a/①b avait laissées derrière lui.
    subgraph RECON_NB["⑫ cnaf/reconcile_cnaf_raw_with_codes.ipynb  ·  read-only, run at any time"]
        r1["Replay ①a dropping no column at all\n(NOMCOMPLET, ADRLIG1..6, allocataire-*, situation_origine)\nno qf-batch input written, no parquet touched"]
        r2["Merge onto the coded rows, keyed on the 8 columns\nthe export kept = the dedup key, allocataire half\nfolded into its JSON column"]
        r1-->r2
    end

    CNAF_RAW --> r1
    FINAL_DB -->|"CNAF + CNAF_AAH_AEEH"| r2
    r2 --> DB_CNAF_RECON[("CNAF_RECONCILED_PATHFILE_2026\nCSV: 1 row per code\nbeneficiaires columns + beneficiaire_cnaf_extra_field columns\n→ lamp01/inject_csv.sh")]:::finalFile

    %% La boucle de retour, propre à la source FC : sans elle le prochain export reprendrait
    %% les mêmes bénéficiaires et leur fabriquerait un second code.
    mg3 -->|"FC uniquement"| wb1
    wb2 -.->|"marque les servis"| ELIG_RESULTS
    wb3 -->|"dépôt en dernier, une fois le marquage vérifié"| FC_DROP[("FC_PROD_DROP_DIR\n/nfs/run")]:::finalFile

    %% Le boursier est son propre allocataire : pas de foyer à résoudre, donc pas d'appel
    %% quotient_familial, donc pas de point d'arrêt qf-batch. Un seul notebook mène l'export
    %% brut jusqu'au fichier injectable, codes compris — il n'a pas d'étape ③ après lui.
    subgraph CNOUS_NB["④ cnous/clean_cnous.ipynb  ·  run once per file"]
        cn1["Load CSV (20 colonnes pour 19 noms d'en-tête :\nl'échelon de bourse n'en a pas)\nmap → schéma PSP · organisme='cnous' · situation='boursier'"]
        cn2["Parse dates (bénéf. ISO, alloc. %d/%m/%Y)\npays de naissance depuis le code ISO · pad INSEE & code postal\nfilter DOB 1998-2026 · remove invalid rows · add 4h"]
        cn3["Dedup INE puis courriel (les lignes sans clé restent)\nserialize allocataire + adresse_allocataire → JSON"]
        cn4["Colonnes de prod (exercice_id=5, timestamps, flags)\net codes id_psp — mêmes fonctions que ③"]
        cn1-->cn2-->cn3-->cn4
    end

    CNOUS_RAW --> cn1
    EXISTING_CODES -.->|"seed"| cn4
    cn4 --> DB_CNOUS[("DB_CNOUS_EXPORT_2026\nCSV + id_psp")]:::finalFile
    cn4 -.->|"track used codes"| EXISTING_CODES

    subgraph CNOUS_DEC["⑦ cnous/2026-12-21-cnous/run_cnous_december_2026.sh  ·  one-shot run"]
        f1["Load the 38 columns by name\nmap → the 19 columns of ④, same cleaning\nkeep Radiation = N, born by 2010-12-31 · dedup INE, courriel, identity"]
        f2["Set aside who lamp01 already holds\nmatch_beneficiaires.sql, then INE / courriel / identity"]
        f3["Production columns and id_psp codes\nsame functions as ③"]
        f4["Drop in /nfs/run · wait for production\ninject lamp01 · execute ⑨"]
        f1-->f2-->f3-->f4
    end

    CNOUS_DEC_RAW --> f1
    EXISTING_CODES -.->|"seed"| f3
    f3 -.->|"track used codes"| EXISTING_CODES
    f3 --> DB_CNOUS_DEC[("cnous-december-2026.csv\nCSV + id_psp")]:::finalFile

    subgraph EMAIL_NB["⑨ linkmobility/1_email_campaign.ipynb  ·  run once per source, like ③"]
        e1["Load ONE *-with-codes.csv (CAMPAIGN_INPUT_PATHFILE_2026)\noptional: drop codes listed in CAMPAIGN_EXCLUDED_CODES_PATHFILE_2026\nunwrap allocataire JSON · filter: keep rows with email only"]
        e2["Map + rename columns (id_psp → code)\nformat names & birth date text"]
        e3{"Split by\nallocataire vs benef"}
        e1-->e2-->e3
    end

    %% Reads generate_new_codes.ipynb's own dated output (FINAL_DB), one source per run: the
    %% campaign needs id_psp (kept as `code`), but no production DB id (see
    %% 1_email_campaign.ipynb summary).
    FINAL_DB -->|"CNAF/CNAF_AAH_AEEH/CNAF_AEEH/\nMSA/MSA_AAH_AEEH"| e1
    DB_CNOUS_DEC --> e1
    e3 -->|"allocataire = benef"| CAMP_B[("Campaign CSV B\ndirect beneficiaries")]:::campaignFile
    e3 -->|"allocataire ≠ benef"| CAMP_BA[("Campaign CSV B+A\nindirect beneficiaries")]:::campaignFile

```
