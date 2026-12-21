#!/usr/bin/env bash
#
# One-shot run for the CNOUS boursiers export of 2026-12-21 (38 columns, ISO-8859-1): lamp01
# export, cleaning, match_beneficiaires.sql, codes, lamp01 injection check, /nfs/run drop, wait
# for production's injector, lamp01 injection, Link Mobility CSV.
#
#   run_cnous_december_2026.sh [--dry-run] [/absolute/path/export.csv]
#
# Without a file: $PASS_SPORT_DIR/data/2026/partners/cnous/2026_12_21_export.csv
#
# Every path derives from PASS_SPORT_DIR and is absolute, whatever the caller's directory.
#
# No lock: stop the FranceConnect and Grist/DN crons first, they draw from the same code list
# and drop into the same directory. Production's /nfs/run injector must keep running, this
# run waits for it.
#
# ORDER — as run_cnous_boursiers.sh: lamp01 injection played then rolled back, /nfs/run,
# production, then lamp01 for real. lamp01 never holds a code production does not.
#
# A real run that drops its file writes run/a-reprendre, removed once lamp01 is injected.
# While it exists, or the one of run_cnous_boursiers.sh, every real run refuses to start:
# drawing again would hand the same boursiers a second code, lamp01 not knowing them yet.
#
# DRY RUN: codes drawn on a copy of EXISTING_CODES_PATHFILE_2026, lamp01 injection rolled
# back, nothing dropped. Its Link Mobility CSV holds fake codes and is named accordingly.
#
# Each run gets run/<AAAA-MM-JJTHH-MM-SS>[-dry-run]/:
#   cnous-december-2026.csv   the production file
#   link-mobility.csv         the file to hand over to Link Mobility
#   rejets.csv, deja-en-base.csv, a-verifier.csv   who got no code, and why
#   run.log                   this script's report
#
# Variables ($PASS_SPORT_DIR/data/.env, the caller's environment wins):
#   PASS_SPORT_DIR                  repository root, caller's environment only (default /srv/pass-sport)
#   EXISTING_CODES_PATHFILE_2026    codes already handed out                 (required)
#   LAMP_DB_PASSWORD                lamp01 database                          (required)
#   LAMP_DB_HOST/PORT/USER/NAME     (defaults 127.0.0.1 / 55432 / u_passsport / passsport)
#   FC_EXERCICE_ID                  campaign exercice            (default 5)
#   FC_PROD_DROP_DIR                drop directory               (default /nfs/run)
#   CNOUS_ATTENTE_PROD_MIN          longest wait for production  (default 240)
#   CNOUS_ATTENTE_PAS_S             polling interval, seconds    (default 30)

set -Eeuo pipefail
# The files below carry identities and email addresses.
umask 007

PASS_SPORT_DIR="${PASS_SPORT_DIR:-/srv/pass-sport}"
DATA_DIR="$PASS_SPORT_DIR/data"
PARTNERS_DIR="$DATA_DIR/2026/partners"
CNOUS_DIR="$PARTNERS_DIR/cnous"
PIPELINE_DIR="$CNOUS_DIR/2026-12-21-cnous"

INPUT_CSV="$CNOUS_DIR/2026_12_21_export.csv"
PIPELINE="$PIPELINE_DIR/cnous_pipeline_december_2026.py"
COG_PAYS_CSV="$PARTNERS_DIR/v_pays_territoire_2026.csv"
MATCH_SQL="$PARTNERS_DIR/franceconnect/match_beneficiaires.sql"
LINK_MOBILITY_NOTEBOOK="$DATA_DIR/2026/linkmobility/1_email_campaign.ipynb"
PYTHON="$DATA_DIR/.venv/bin/python"
JUPYTER="$DATA_DIR/.venv/bin/jupyter"
LAMP_INJECT="$PASS_SPORT_DIR/lamp01/inject_csv.sh"

RUNS_DIR="$PIPELINE_DIR/run"
RESUME_MARKER="$RUNS_DIR/a-reprendre"
OTHER_RESUME_MARKER="$CNOUS_DIR/run/a-reprendre"

log() { printf '%s  %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"; }
die() { log "ERREUR : $*" >&2; exit 1; }

DRY_RUN=0
input_given=0
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1 ;;
    /*)
      (( input_given == 0 )) || die "un seul fichier à la fois"
      INPUT_CSV="$arg"
      input_given=1
      ;;
    -*) die "usage : $PIPELINE_DIR/run_cnous_december_2026.sh [--dry-run] [/chemin/absolu/export.csv]" ;;
    *) die "chemin absolu attendu : $arg" ;;
  esac
done

[[ "$PASS_SPORT_DIR" == /* && -d "$PASS_SPORT_DIR" ]] \
  || die "dépôt pass Sport introuvable : $PASS_SPORT_DIR (PASS_SPORT_DIR, chemin absolu)"
[[ -f "$INPUT_CSV" ]] || die "export CNOUS introuvable : $INPUT_CSV"

# --- Environment (as run_cnous_boursiers.sh) -----------------------------------------

CONFIG_VARS=(
  EXISTING_CODES_PATHFILE_2026 FC_EXERCICE_ID FC_PROD_DROP_DIR
  CNOUS_ATTENTE_PROD_MIN CNOUS_ATTENTE_PAS_S
  LAMP_DB_HOST LAMP_DB_PORT LAMP_DB_USER LAMP_DB_NAME LAMP_DB_PASSWORD
)

declare -A caller_env=()
for var in "${CONFIG_VARS[@]}"; do
  if [[ -n "${!var:-}" ]]; then caller_env["$var"]="${!var}"; fi
done

if [[ -f "$DATA_DIR/.env" ]]; then
  set -a
  # shellcheck source=/dev/null
  . "$DATA_DIR/.env"
  set +a
fi

for var in "${!caller_env[@]}"; do
  printf -v "$var" '%s' "${caller_env[$var]}"
  export "${var?}"
done

FC_PROD_DROP_DIR="${FC_PROD_DROP_DIR:-/nfs/run}"
FC_EXERCICE_ID="${FC_EXERCICE_ID:-5}"
CNOUS_ATTENTE_PROD_MIN="${CNOUS_ATTENTE_PROD_MIN:-240}"
CNOUS_ATTENTE_PAS_S="${CNOUS_ATTENTE_PAS_S:-30}"
export LAMP_DB_HOST="${LAMP_DB_HOST:-127.0.0.1}"
export LAMP_DB_PORT="${LAMP_DB_PORT:-55432}"
export LAMP_DB_USER="${LAMP_DB_USER:-u_passsport}"
export LAMP_DB_NAME="${LAMP_DB_NAME:-passsport}"

[[ -n "${EXISTING_CODES_PATHFILE_2026:-}" ]] || die "variable d'environnement manquante : EXISTING_CODES_PATHFILE_2026"
[[ -n "${LAMP_DB_PASSWORD:-}" ]] || die "LAMP_DB_PASSWORD manquant — voir $PASS_SPORT_DIR/lamp01/README.md"
[[ "$FC_EXERCICE_ID" =~ ^[0-9]+$ ]] || die "FC_EXERCICE_ID invalide : $FC_EXERCICE_ID"
[[ "$FC_PROD_DROP_DIR" == /* ]] || die "chemin absolu attendu pour FC_PROD_DROP_DIR : $FC_PROD_DROP_DIR"
command -v psql >/dev/null || die "psql introuvable"
[[ -x "$PYTHON" ]] || die "virtualenv absent : $PYTHON"
[[ -x "$JUPYTER" ]] || die "jupyter absent : $JUPYTER"
[[ -x "$LAMP_INJECT" ]] || die "injecteur de la base bénéficiaires absent : $LAMP_INJECT"
for file in "$PIPELINE" "$COG_PAYS_CSV" "$MATCH_SQL" "$LINK_MOBILITY_NOTEBOOK"; do
  [[ -f "$file" ]] || die "fichier absent : $file"
done

# data/.env may name it relative to data/, as the other runners read it.
case "$EXISTING_CODES_PATHFILE_2026" in
  /*) CODES_CSV="$EXISTING_CODES_PATHFILE_2026" ;;
  *)  CODES_CSV="$DATA_DIR/${EXISTING_CODES_PATHFILE_2026#./}" ;;
esac
# An absent list would start the campaign's codes over from nothing.
[[ -f "$CODES_CSV" ]] || die "liste des codes déjà distribués introuvable : $CODES_CSV"

# --- Preflight -----------------------------------------------------------------------

warn_or_die() {
  if (( DRY_RUN )); then log "ATTENTION : $1 — un passage réel s'arrêterait ici"; else die "$1"; fi
}

for marker in "$RESUME_MARKER" "$OTHER_RESUME_MARKER"; do
  if [[ -f "$marker" ]]; then
    warn_or_die "le passage $(cat "$marker") a déposé son fichier sans injecter lamp01 — le terminer (voir son run.log), puis supprimer $marker"
  fi
done

shopt -s nullglob
backlog=("$FC_PROD_DROP_DIR"/beneficiaires-insertion-*.csv "$FC_PROD_DROP_DIR"/.*.csv.partiel)
shopt -u nullglob
if (( ${#backlog[@]} > 0 )); then
  warn_or_die "dépôt précédent non consommé dans $FC_PROD_DROP_DIR : ${backlog[*]}"
fi

# --- Run directory -------------------------------------------------------------------

TS="$(date '+%Y-%m-%dT%H-%M-%S')"
RUN_NAME="$TS"
if (( DRY_RUN )); then RUN_NAME+="-dry-run"; fi
RUN_DIR="$RUNS_DIR/$RUN_NAME"
mkdir -p "$RUN_DIR"

exec > >(tee -a "$RUN_DIR/run.log") 2>&1

LAMP_EXPORT_CSV="$RUN_DIR/lamp01-beneficiaires.csv"
CLEANED_CSV="$RUN_DIR/cnous-clean.csv"
MATCHED_CSV="$RUN_DIR/apparies.csv"
UNMATCHED_CSV="$RUN_DIR/non-apparies-ids.csv"
INCONCLUSIVE_CSV="$RUN_DIR/inconcluants-ids.csv"
OUTPUT_CSV="$RUN_DIR/cnous-december-2026.csv"
INDIRECTS_CSV="$RUN_DIR/link-mobility-indirects.csv"
LINK_MOBILITY_CSV="$RUN_DIR/link-mobility.csv"
if (( DRY_RUN )); then LINK_MOBILITY_CSV="$RUN_DIR/link-mobility-DRY-RUN.csv"; fi

rows() { echo $(( $(wc -l < "$1") - 1 )); }

lamp_psql() {
  PGPASSWORD="$LAMP_DB_PASSWORD" psql -h "$LAMP_DB_HOST" -p "$LAMP_DB_PORT" -U "$LAMP_DB_USER" \
    -d "$LAMP_DB_NAME" -v ON_ERROR_STOP=1 "$@"
}

log "=== passage boursiers CNOUS de décembre 2026 ($INPUT_CSV), dossier $RUN_DIR"
if (( DRY_RUN )); then
  log "=== DRY-RUN : codes tirés sur une copie, injection lamp01 annulée, aucun dépôt"
fi

# --- 1: lamp01 export ----------------------------------------------------------------

log "étape 1/8 — export de la base bénéficiaires ($LAMP_DB_NAME sur $LAMP_DB_HOST:$LAMP_DB_PORT)"
# \copy is a psql meta-command: it ends at the first line break.
export_query="select id_psp, nom, prenom, date_naissance, genre, organisme, allocataire_matricule, allocataire_courriel from beneficiaires where exercice_id = $FC_EXERCICE_ID"
lamp_psql -c "\copy ($export_query) to '$LAMP_EXPORT_CSV' with (format csv, header true, delimiter ';')"
nb_lamp="$(rows "$LAMP_EXPORT_CSV")"
log "$nb_lamp bénéficiaire(s) exporté(s)"
(( nb_lamp > 0 )) || die "aucun bénéficiaire de l'exercice $FC_EXERCICE_ID dans cette base : tout l'export recevrait un second code"

# --- 2: cleaning ---------------------------------------------------------------------

log "étape 2/8 — nettoyage -> $CLEANED_CSV"
# The candidates' file name is fixed by match_beneficiaires.sql.
"$PYTHON" "$PIPELINE" clean \
  --input "$INPUT_CSV" --cog-pays "$COG_PAYS_CSV" --output "$CLEANED_CSV" \
  --match-out "$RUN_DIR/fc_2026_match_candidates.csv" --rejects-out "$RUN_DIR/rejets.csv"

# --- 3: matching ---------------------------------------------------------------------

log "étape 3/8 — rapprochement avec lamp01 ($MATCH_SQL)"
# From the run directory: its \copy reads the candidates in the current one.
( cd "$RUN_DIR" && lamp_psql -v "apparies=$MATCHED_CSV" -v "non_apparies=$UNMATCHED_CSV" \
    -v "inconcluants=$INCONCLUSIVE_CSV" -v "exercice=$FC_EXERCICE_ID" -f "$MATCH_SQL" )

# --- 4: codes ------------------------------------------------------------------------

codes_memory="$CODES_CSV"
if (( DRY_RUN )); then
  codes_memory="$RUN_DIR/existing-codes-dry-run.csv"
  cp "$CODES_CSV" "$codes_memory"
fi

log "étape 4/8 — tri et codes -> $OUTPUT_CSV"
"$PYTHON" "$PIPELINE" codes \
  --input "$CLEANED_CSV" --lamp "$LAMP_EXPORT_CSV" --matched "$MATCHED_CSV" \
  --unmatched "$UNMATCHED_CSV" --inconclusive "$INCONCLUSIVE_CSV" \
  --existing-codes "$codes_memory" --output "$OUTPUT_CSV" \
  --known-out "$RUN_DIR/deja-en-base.csv" --to-review-out "$RUN_DIR/a-verifier.csv"

if (( DRY_RUN )); then rm -f "$codes_memory"; fi

nb_codes="$(rows "$OUTPUT_CSV")"
nb_emails="$(grep -c '""courriel""' "$OUTPUT_CSV" || true)"
log "$nb_codes code(s) tiré(s), dont $nb_emails avec un email"
if (( nb_codes == 0 )); then
  log "=== rien à déposer"
  exit 0
fi

# --- 5: lamp01, rolled back ----------------------------------------------------------

log "étape 5/8 — contrôle de l'injection dans lamp01, jouée puis annulée"
"$LAMP_INJECT" --dry-run --port "$LAMP_DB_PORT" "$OUTPUT_CSV" \
  || die "injection lamp01 refusée — rien n'est déposé"

nom_depose="beneficiaires-insertion-$nb_codes-$TS.csv"
depose="$FC_PROD_DROP_DIR/$nom_depose"

# --- Link Mobility (step 8, and the end of a dry run) --------------------------------

# PYTHONPATH: the notebook finds data/utils even when the virtualenv holds a package named utils.
# The empty exclusion list wins over one left in data/.env.
link_mobility_command=(
  env "PYTHONPATH=$DATA_DIR"
  "CAMPAIGN_INPUT_PATHFILE_2026=$OUTPUT_CSV"
  "CAMPAIGN_CSV_OUTPUT_B=$LINK_MOBILITY_CSV"
  "CAMPAIGN_CSV_OUTPUT_B_AND_A=$INDIRECTS_CSV"
  "CAMPAIGN_EXCLUDED_CODES_PATHFILE_2026="
  "$JUPYTER" nbconvert --to notebook --execute --ExecutePreprocessor.timeout=-1
  --output-dir "$RUN_DIR" --output 1_email_campaign.ipynb "$LINK_MOBILITY_NOTEBOOK"
)
link_mobility_replay="$(printf '%q ' "${link_mobility_command[@]}")"

# The notebook drops the rows without an email: one line for each of the others is all of them.
write_link_mobility_csv() {
  if (( nb_emails == 0 )); then
    log "aucun email parmi les codes : pas de CSV Link Mobility"
    return 0
  fi
  "${link_mobility_command[@]}" || return 1
  [[ "$(rows "$INDIRECTS_CSV")" == 0 && "$(rows "$LINK_MOBILITY_CSV")" == "$nb_emails" ]] \
    || { log "$(rows "$LINK_MOBILITY_CSV") ligne(s) directe(s) et $(rows "$INDIRECTS_CSV") indirecte(s) pour $nb_emails email(s)"; return 1; }
}

if (( DRY_RUN )); then
  if [[ ! -d "$FC_PROD_DROP_DIR" || ! -w "$FC_PROD_DROP_DIR" ]]; then
    log "ATTENTION : dossier de dépôt absent ou non inscriptible : $FC_PROD_DROP_DIR — un passage réel échouerait ici"
  fi
  log "étape 8/8 — essai du CSV Link Mobility (codes fictifs, à ne pas transmettre) -> $LINK_MOBILITY_CSV"
  write_link_mobility_csv || die "CSV Link Mobility incorrect"
  log "=== dry-run : un passage réel déposerait $depose, attendrait la production puis injecterait lamp01"
  exit 0
fi

# --- 6: /nfs/run ---------------------------------------------------------------------
# From here on, production may take the codes: a failure is finished by hand, never replayed.

log "étape 6/8 — dépôt du CSV de production -> $depose"
temporaire="$FC_PROD_DROP_DIR/.$nom_depose.partiel"
[[ -d "$FC_PROD_DROP_DIR" && -w "$FC_PROD_DROP_DIR" ]] \
  || die "dossier de dépôt absent ou non inscriptible : $FC_PROD_DROP_DIR — rien n'est déposé"

printf '%s\n' "$RUN_DIR" >"$RESUME_MARKER"
not_dropped="rien n'est déposé : supprimer $temporaire s'il existe et $RESUME_MARKER, puis relancer"
cp "$OUTPUT_CSV" "$temporaire" || die "copie impossible — $not_dropped"
[[ "$(wc -c < "$temporaire")" == "$(wc -c < "$OUTPUT_CSV")" ]] || die "copie incomplète — $not_dropped"
chmod 640 "$temporaire" || die "$not_dropped"
mv "$temporaire" "$depose" || die "$not_dropped"
log "déposé ($nb_codes bénéficiaire(s))"

lamp_replay="$LAMP_INJECT --port $LAMP_DB_PORT $OUTPUT_CSV && rm $RESUME_MARKER && $link_mobility_replay"

filed_drop() {
  for path in "$1/${2%.csv}/$2" "$1/$2"; do
    if [[ -e "$path" ]]; then printf '%s\n' "$path"; return 0; fi
  done
  return 1
}

log "attente de l'injection en production (au plus $CNOUS_ATTENTE_PROD_MIN min)"
fin=$(( SECONDS + CNOUS_ATTENTE_PROD_MIN * 60 ))
until rangement="$(filed_drop "$FC_PROD_DROP_DIR/succes" "$nom_depose")"; do
  if rangement="$(filed_drop "$FC_PROD_DROP_DIR/failed" "$nom_depose")"; then
    die "$nom_depose refusé par l'injecteur de production ($rangement) : rien dans lamp01. Lire son log : si la préproduction l'a pris, reprise à la main ; sinon corriger, supprimer $RESUME_MARKER et relancer"
  fi
  (( SECONDS < fin )) \
    || die "$nom_depose toujours pas rangé au bout de $CNOUS_ATTENTE_PROD_MIN min — une fois dans $FC_PROD_DROP_DIR/succes/ : $lamp_replay"
  sleep "$CNOUS_ATTENTE_PAS_S"
done
log "injecté en production : $rangement"

# --- 7: lamp01 -----------------------------------------------------------------------

log "étape 7/8 — injection dans lamp01 ($LAMP_DB_NAME sur $LAMP_DB_HOST:$LAMP_DB_PORT)"
"$LAMP_INJECT" --port "$LAMP_DB_PORT" "$OUTPUT_CSV" \
  || die "injection lamp01 refusée alors que la production détient les codes — corriger, puis : $lamp_replay"
rm -f "$RESUME_MARKER"

# --- 8: Link Mobility ----------------------------------------------------------------

log "étape 8/8 — CSV Link Mobility -> $LINK_MOBILITY_CSV"
write_link_mobility_csv \
  || die "CSV Link Mobility incorrect, ne pas le transmettre ; production et lamp01 sont à jour, ne pas relancer ce script — corriger, puis : $link_mobility_replay"

log "=== $nb_codes code(s) en production ($nom_depose) et dans lamp01"
if (( nb_emails > 0 )); then
  log "=== à transmettre à Link Mobility : $LINK_MOBILITY_CSV ($nb_emails boursier(s))"
fi
