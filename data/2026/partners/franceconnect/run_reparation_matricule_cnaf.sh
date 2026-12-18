#!/usr/bin/env bash
#
# Prepares the repair of the codes this pipeline minted before the origine marker and the CNAF
# complement: opens a Scalingo tunnel to the worker database, exports every minted code with
# the identities it was minted on (export_codes_fabriques.sql), closes the tunnel, cleans them
# as the cron does (fc_pipeline.py matricules-cnaf-prepare), looks the CAF ones up in lamp01's
# raw CNAF files (export_cnaf_candidats.sql, read-only) and builds fc_2026_codes_fc.csv
# (fc_pipeline.py matricules-cnaf-build).
#
#   run_reparation_matricule_cnaf.sh
#
# Everything lands in run/reparation-matricule-cnaf-<AAAA-MM-JJTHH-MM-SS>/. The script writes no
# database: it ends by printing the psql commands that apply the CSV to lamp01 and to the LCA
# database (reparation_codes_fc_lamp01.sql, reparation_codes_fc_lca.sql), to be run by hand
# from that folder, with -v dry_run=1 first.
#
# Variables read from data/.env, the environment winning over it:
#   SCALINGO_APP                 app hosting the worker database       (required)
#   SCALINGO_API_TOKEN           API token, for a non-interactive `scalingo`
#   SCALINGO_SSH_IDENTITY        SSH private key for db-tunnel          (optional)
#   LAMP_DB_PASSWORD             local lamp01 database                  (required)
#   LAMP_DB_HOST/PORT/USER/NAME  (defaults 127.0.0.1 / 55432 / u_passsport / passsport)
#   FC_EXERCICE_ID               campaign of the codes already there    (default 5)
#   FC_RUN_DIR                   where the repair folder is created     (default: run/ here)
#   FC_REPARATION_TUNNEL_PORT    local Postgres tunnel port             (default 10005, apart
#                                from the FranceConnect cron's 10000/10001, the dashboard's
#                                10002, the CNAF sample's 10003 and the address repair's 10004)

set -Eeuo pipefail
# The worker export carries identities.
umask 007

FC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA_DIR="$(cd "$FC_DIR/../../.." && pwd)"

log() { printf '%s  %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"; }
die() { log "ERREUR : $*" >&2; exit 1; }

# open_tunnel, close_tunnels, tunnel_database_url
# shellcheck source=../../../utils/scalingo_tunnel.sh
. "$DATA_DIR/utils/scalingo_tunnel.sh"

(( $# == 0 )) || die "usage : $0"

# --- Configuration ------------------------------------------------------------------

CONFIG_VARS=(SCALINGO_APP SCALINGO_API_TOKEN SCALINGO_SSH_IDENTITY FC_RUN_DIR FC_REPARATION_TUNNEL_PORT
             LAMP_DB_PASSWORD LAMP_DB_HOST LAMP_DB_PORT LAMP_DB_USER LAMP_DB_NAME FC_EXERCICE_ID)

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

FC_REPARATION_TUNNEL_PORT="${FC_REPARATION_TUNNEL_PORT:-10005}"
FC_EXERCICE_ID="${FC_EXERCICE_ID:-5}"
FC_RUN_DIR="${FC_RUN_DIR:-$FC_DIR/run}"
# data/.env paths are relative to data/, like every other FC_* path.
[[ "$FC_RUN_DIR" = /* ]] || FC_RUN_DIR="$DATA_DIR/$FC_RUN_DIR"

[[ -n "${SCALINGO_APP:-}" ]]     || die "variable d'environnement manquante : SCALINGO_APP"
[[ -n "${LAMP_DB_PASSWORD:-}" ]] || die "LAMP_DB_PASSWORD manquant — voir lamp01/README.md"
command -v psql >/dev/null       || die "psql introuvable"
command -v scalingo >/dev/null   || die "scalingo introuvable"

# Never logged: it carries the password.
LAMP_DATABASE_URL="postgresql://${LAMP_DB_USER:-u_passsport}:${LAMP_DB_PASSWORD}@${LAMP_DB_HOST:-127.0.0.1}:${LAMP_DB_PORT:-55432}/${LAMP_DB_NAME:-passsport}"

REPAIR_DIR="$FC_RUN_DIR/reparation-matricule-cnaf-$(date '+%Y-%m-%dT%H-%M-%S')"
mkdir -p "$REPAIR_DIR"
LOG_FILE="$REPAIR_DIR/tunnel.log"
WORKER_CSV="$REPAIR_DIR/codes_fabriques_worker.csv"
CNAF_CANDIDATS_CSV="$REPAIR_DIR/cnaf_candidats.csv"

# --- Worker export, through the tunnel ----------------------------------------------

trap close_tunnels EXIT

open_tunnel SCALINGO_POSTGRESQL_URL "$FC_REPARATION_TUNNEL_PORT"
tunnel_database_url "$FC_REPARATION_TUNNEL_PORT" FC_DATABASE_URL

log "export des codes fabriqués"
psql "$FC_DATABASE_URL" -X -q -v ON_ERROR_STOP=1 -f "$FC_DIR/export_codes_fabriques.sql" >"$WORKER_CSV"
unset FC_DATABASE_URL
close_tunnels
TUNNEL_PIDS=()

# --- Clean, then the CNAF lookup on lamp01, read-only -------------------------------

"$DATA_DIR/.venv/bin/python" "$FC_DIR/fc_pipeline.py" matricules-cnaf-prepare \
  --input "$WORKER_CSV" --dir "$REPAIR_DIR"

# export_cnaf_candidats.sql reads fc_2026_non_apparies.csv from the current directory.
log "lignes CNAF des codes CAF (lamp01)"
(cd "$REPAIR_DIR" && psql "$LAMP_DATABASE_URL" -X -q -v ON_ERROR_STOP=1 \
  -v out="$CNAF_CANDIDATS_CSV" -v exercice="$FC_EXERCICE_ID" \
  -f "$FC_DIR/export_cnaf_candidats.sql")

"$DATA_DIR/.venv/bin/python" "$FC_DIR/fc_pipeline.py" matricules-cnaf-build \
  --dir "$REPAIR_DIR" --cnaf-candidats "$CNAF_CANDIDATS_CSV"

cat <<EOF

Prêt : $REPAIR_DIR/fc_2026_codes_fc.csv
Doublons à examiner : $REPAIR_DIR/doublons_cnaf.csv

Depuis ce dossier, à blanc d'abord (-v dry_run=1), puis pour de bon :
  cd "$REPAIR_DIR"
  psql <lamp01>      -X -v ON_ERROR_STOP=1 -v dry_run=1 -f "$FC_DIR/reparation_codes_fc_lamp01.sql"
  psql <LCA preprod> -X -v ON_ERROR_STOP=1 -v dry_run=1 -f "$FC_DIR/reparation_codes_fc_lca.sql"
  psql <LCA prod>    -X -v ON_ERROR_STOP=1 -v dry_run=1 -f "$FC_DIR/reparation_codes_fc_lca.sql"
EOF
