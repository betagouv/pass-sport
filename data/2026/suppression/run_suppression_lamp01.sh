#!/usr/bin/env bash
#
# Removes from lamp01 the beneficiaries production deleted. The beneficiaires-suppression-*.csv
# drops are put in /nfs/run by hand (see lamp01/expression-besoin-suppression-beneficiaires.md);
# production's injector files each one in /nfs/run/succes/ next to its log. This cron reads the
# PRODUCTION section of that log and removes from lamp01 the codes marked `supprime` or
# `introuvable`. The codes production kept (`inscrit`, `bloque`) stay in lamp01: without them, a
# later FranceConnect request from the same person would go unmatched and get a second code.
#
#   ./run_suppression_lamp01.sh [--dry-run]
#
# Every 10 minutes. Drops are applied oldest first and recorded in appliques.csv, each once. A
# drop whose log is missing, or does not give one status to every code of its CSV, stops the run
# before lamp01 is touched for it: the next run retries it. Drops in failed/ are ignored,
# production having kept every code.
#
# No FC_LOCK_FILE: no code drawn, nothing dropped. A run still going makes the next one skip,
# exit 0. Nothing to apply: exit 0, no run directory.
#
# One directory per run with work, run/<YYYY-MM-DDTHH-MM-SS>[-dry-run]/: run.log and, per drop,
# the production statuses read and the lamp01 result. passages.log lists those runs, run/latest
# points at the last one.
#
# DRY RUN: the lamp01 deletion is rolled back and appliques.csv is left untouched.
#
# Variables (data/.env, the caller's environment wins):
#   LAMP_DB_PASSWORD             lamp01 database                           (required)
#   LAMP_DB_HOST/PORT/USER/NAME  (defaults 127.0.0.1 / 55432 / u_passsport / passsport)
#   FC_PROD_DROP_DIR             drop directory          (default /nfs/run)
#   SUPPRESSION_RUN_DIR          run directories         (default <this dir>/run)

set -Eeuo pipefail
umask 007

PIPELINE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA_DIR="$(cd "$PIPELINE_DIR/../.." && pwd)"

log() { printf '%s  %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"; }
die() { RUN_ERROR="$*"; log "ERREUR : $*" >&2; exit 1; }

DRY_RUN=0
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1 ;;
    *) die "argument inconnu : $arg — usage : $0 [--dry-run]" ;;
  esac
done

resolve_path() {
  case "$1" in
    /*) printf '%s\n' "$1" ;;
    *)  printf '%s\n' "$DATA_DIR/${1#./}" ;;
  esac
}

# --- Environment (as run_dn_doublons.sh) ---------------------------------------------

CONFIG_VARS=(
  FC_PROD_DROP_DIR SUPPRESSION_RUN_DIR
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
export LAMP_DB_HOST="${LAMP_DB_HOST:-127.0.0.1}"
export LAMP_DB_PORT="${LAMP_DB_PORT:-55432}"
export LAMP_DB_USER="${LAMP_DB_USER:-u_passsport}"
export LAMP_DB_NAME="${LAMP_DB_NAME:-passsport}"

SUCCESS_DIR="$FC_PROD_DROP_DIR/succes"
WORK_DIR="$(resolve_path "${SUPPRESSION_RUN_DIR:-$PIPELINE_DIR/run}")"
APPLIED="$WORK_DIR/appliques.csv"
RUNS_INDEX="$WORK_DIR/passages.log"
NAME_PATTERN='^beneficiaires-suppression-[0-9]+-([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}-[0-9]{2}-[0-9]{2})$'

mkdir -p "$WORK_DIR"
if [[ ! -f "$APPLIED" ]]; then
  printf 'fichier;applique_le;retires_lamp01;absents_lamp01;gardes_production\n' >"$APPLIED"
fi

record_run() {
  local line
  printf -v line '%s  %-13s  %3s  %s' "$(date '+%Y-%m-%dT%H:%M:%S')" "$1" "$2" "${3//$'\n'/ }"
  printf '%s\n' "$line" >>"$RUNS_INDEX"
}

exec 9>"$WORK_DIR/verrou"
if ! flock -n 9; then
  record_run ignore-verrou 0 "passage précédent encore en cours"
  exit 0
fi

# --- Drops filed in succes/ and not applied yet --------------------------------------

declare -A applied=()
while IFS=';' read -r name _; do
  applied["$name"]=1
done < <(tail -n +2 "$APPLIED")

# Both layouts the injector uses: succes/<name>/<name>.csv next to its .log, or succes/<name>.csv.
declare -A drop_csv=() drop_log=()
shopt -s nullglob
for csv in "$SUCCESS_DIR"/beneficiaires-suppression-*.csv \
           "$SUCCESS_DIR"/beneficiaires-suppression-*/beneficiaires-suppression-*.csv; do
  stem="$(basename "$csv" .csv)"
  dir="$(dirname "$csv")"
  [[ "$stem" =~ $NAME_PATTERN ]] || continue
  [[ "$dir" == "$SUCCESS_DIR" || "$(basename "$dir")" == "$stem" ]] || continue
  [[ -z "${applied[$stem]:-}" ]] || continue
  drop_csv["$stem"]="$csv"
  drop_log["$stem"]="$dir/$stem.log"
done
shopt -u nullglob

(( ${#drop_csv[@]} > 0 )) || exit 0

# Oldest first, by the timestamp of the name.
mapfile -t pending < <(
  for stem in "${!drop_csv[@]}"; do
    [[ "$stem" =~ $NAME_PATTERN ]]
    printf '%s\t%s\n' "${BASH_REMATCH[1]}" "$stem"
  done | sort | cut -f2
)

# --- Run directory -------------------------------------------------------------------

RUN_NAME="$(date '+%Y-%m-%dT%H-%M-%S')"
if (( DRY_RUN )); then RUN_NAME+="-dry-run"; fi
RUN_DIR="$WORK_DIR/$RUN_NAME"
mkdir "$RUN_DIR"
ln -sfn "$RUN_NAME" "$WORK_DIR/latest"
# 9>&- : tee must not carry the lock away with it.
exec > >(tee "$RUN_DIR/run.log" 9>&-) 2>&1

RUN_ERROR=""
APPLIED_COUNT=0
on_exit() {
  local exit_code=$?
  if (( exit_code == 0 )); then
    record_run succes 0 "$APPLIED_COUNT fichier(s) — $RUN_DIR"
    log "=== statut : succes"
  else
    record_run echec "$exit_code" "${RUN_ERROR:-sortie en erreur} — $RUN_DIR"
    log "=== statut : echec — $RUNS_INDEX"
  fi
}
trap on_exit EXIT

[[ -n "${LAMP_DB_PASSWORD:-}" ]] || die "LAMP_DB_PASSWORD manquant — voir lamp01/README.md"
command -v psql >/dev/null || die "psql introuvable"

log "=== ${#pending[@]} fichier(s) de suppression à reporter dans $LAMP_DB_NAME sur $LAMP_DB_HOST:$LAMP_DB_PORT"
if (( DRY_RUN )); then
  log "=== DRY-RUN : suppression lamp01 annulée, appliques.csv inchangé"
fi

# --- Per drop ------------------------------------------------------------------------

# "statut;id_psp" for each code of the PRODUCTION section of an injector log.
production_statuses() {
  awk '
    /^--- PRODUCTION / || / --- PRODUCTION / { in_prod = 1; next }
    in_prod && (/^(---|===) / || / (---|===) /) { in_prod = 0 }
    in_prod && /^(supprime|introuvable|inscrit|bloque);/ { split($0, f, ";"); print f[1] ";" f[2] }
  ' "$1"
}

count_status() {
  awk -F';' -v wanted="$1" '$1 ~ wanted { n++ } END { print n + 0 }' "$2"
}

lamp01_sql() {
  cat <<EOF
BEGIN;
CREATE TEMP TABLE tmp_retrait (id_psp varchar(255) PRIMARY KEY) ON COMMIT DROP;
\copy tmp_retrait FROM pstdin WITH (FORMAT csv, HEADER true)
SELECT 'absent;' || t.id_psp
FROM tmp_retrait t
WHERE NOT EXISTS (SELECT 1 FROM public.beneficiaires b WHERE b.id_psp = t.id_psp)
ORDER BY 1;
WITH retires AS (
  DELETE FROM public.beneficiaires b
  USING tmp_retrait t
  WHERE b.id_psp = t.id_psp
  RETURNING b.id_psp
)
SELECT 'retire;' || id_psp FROM retires ORDER BY 1;
$1;
EOF
}

apply_drop() {
  local stem="$1"
  local csv="${drop_csv[$stem]}" log_file="${drop_log[$stem]}" out="$RUN_DIR/$stem"
  local end_tx=COMMIT removed=0 absent=0 kept

  log "--- $stem"
  [[ -f "$log_file" ]] \
    || die "$stem : log de production introuvable ($log_file) — repris au prochain passage"
  [[ "$(head -n 1 "$csv")" == "id_psp" ]] || die "$stem : en-tête id_psp attendu dans $csv"

  mkdir "$out"
  production_statuses "$log_file" >"$out/statuts-production.csv"
  if ! cmp -s <(tail -n +2 "$csv" | sort) <(cut -d';' -f2 "$out/statuts-production.csv" | sort); then
    die "$stem : la section PRODUCTION de $log_file ne donne pas un statut, et un seul, à chaque code du CSV — rien n'est retiré de lamp01"
  fi

  {
    echo id_psp
    awk -F';' '$1 == "supprime" || $1 == "introuvable" { print $2 }' "$out/statuts-production.csv"
  } >"$out/a-retirer.csv"
  kept="$(count_status '^(inscrit|bloque)$' "$out/statuts-production.csv")"

  if (( $(awk 'END { print NR }' "$out/a-retirer.csv") > 1 )); then
    if (( DRY_RUN )); then end_tx=ROLLBACK; fi
    PGPASSWORD="$LAMP_DB_PASSWORD" psql -h "$LAMP_DB_HOST" -p "$LAMP_DB_PORT" -U "$LAMP_DB_USER" \
      -d "$LAMP_DB_NAME" -X -q -A -t -v ON_ERROR_STOP=1 \
      -f <(lamp01_sql "$end_tx") <"$out/a-retirer.csv" >"$out/lamp01.csv" \
      || die "$stem : suppression lamp01 refusée, rien n'est retiré"
    removed="$(count_status '^retire$' "$out/lamp01.csv")"
    absent="$(count_status '^absent$' "$out/lamp01.csv")"
  fi

  log "$stem : $removed retiré(s) de lamp01, $absent déjà absent(s), $kept gardé(s) par la production"
  if (( ! DRY_RUN )); then
    printf '%s;%s;%s;%s;%s\n' "$stem" "$(date '+%Y-%m-%dT%H:%M:%S')" "$removed" "$absent" "$kept" >>"$APPLIED"
  fi
  APPLIED_COUNT=$(( APPLIED_COUNT + 1 ))
}

for stem in "${pending[@]}"; do
  apply_drop "$stem"
done
