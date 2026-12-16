#!/usr/bin/env bash
#
# Prepares the repair of the address of the codes this pipeline minted with an empty
# adresse_allocataire: opens a Scalingo tunnel to the worker database, exports each minted
# code's QF household address (export_adresses_qf.sql), closes the tunnel, and builds
# fc_2026_adresses_qf.csv (fc_pipeline.py adresses-qf).
#
#   run_reparation_adresse_qf.sh
#
# Everything lands in run/reparation-adresse-qf-<AAAA-MM-JJTHH-MM-SS>/. The script writes no
# database: it ends by printing the psql commands that apply the CSV to lamp01 and to the LCA
# database (reparation_adresse_qf_lamp01.sql, reparation_adresse_qf_lca.sql), to be run by hand
# from that folder, with -v dry_run=1 first.
#
# Variables read from data/.env, the environment winning over it:
#   SCALINGO_APP               app hosting the worker database        (required)
#   SCALINGO_API_TOKEN         API token, for a non-interactive `scalingo`
#   SCALINGO_SSH_IDENTITY      SSH private key for db-tunnel           (optional)
#   FC_RUN_DIR                 where the repair folder is created      (default: run/ here)
#   FC_REPARATION_TUNNEL_PORT  local Postgres tunnel port              (default 10004, apart
#                              from the FranceConnect cron's 10000/10001, the dashboard's 10002
#                              and the CNAF sample's 10003 so all can run at once)

set -Eeuo pipefail
# The worker export carries addresses.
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

CONFIG_VARS=(SCALINGO_APP SCALINGO_API_TOKEN SCALINGO_SSH_IDENTITY FC_RUN_DIR FC_REPARATION_TUNNEL_PORT)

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

FC_REPARATION_TUNNEL_PORT="${FC_REPARATION_TUNNEL_PORT:-10004}"
FC_RUN_DIR="${FC_RUN_DIR:-$FC_DIR/run}"
# data/.env paths are relative to data/, like every other FC_* path.
[[ "$FC_RUN_DIR" = /* ]] || FC_RUN_DIR="$DATA_DIR/$FC_RUN_DIR"

[[ -n "${SCALINGO_APP:-}" ]] || die "variable d'environnement manquante : SCALINGO_APP"
command -v psql >/dev/null     || die "psql introuvable"
command -v scalingo >/dev/null || die "scalingo introuvable"

REPAIR_DIR="$FC_RUN_DIR/reparation-adresse-qf-$(date '+%Y-%m-%dT%H-%M-%S')"
mkdir -p "$REPAIR_DIR"
LOG_FILE="$REPAIR_DIR/tunnel.log"
WORKER_CSV="$REPAIR_DIR/adresses_qf_worker.csv"
ADRESSES_CSV="$REPAIR_DIR/fc_2026_adresses_qf.csv"

# --- Worker export, through the tunnel ----------------------------------------------

trap close_tunnels EXIT

open_tunnel SCALINGO_POSTGRESQL_URL "$FC_REPARATION_TUNNEL_PORT"
tunnel_database_url "$FC_REPARATION_TUNNEL_PORT" FC_DATABASE_URL

log "export des adresses QF des codes fabriqués"
psql "$FC_DATABASE_URL" -X -q -v ON_ERROR_STOP=1 -f "$FC_DIR/export_adresses_qf.sql" >"$WORKER_CSV"
unset FC_DATABASE_URL
close_tunnels
TUNNEL_PIDS=()

# --- PSP addresses ------------------------------------------------------------------

"$DATA_DIR/.venv/bin/python" "$FC_DIR/fc_pipeline.py" adresses-qf \
  --input "$WORKER_CSV" --output "$ADRESSES_CSV"

cat <<EOF

Prêt : $ADRESSES_CSV

Depuis ce dossier, à blanc d'abord (-v dry_run=1), puis pour de bon :
  cd "$REPAIR_DIR"
  psql <lamp01>      -X -v ON_ERROR_STOP=1 -v dry_run=1 -f "$FC_DIR/reparation_adresse_qf_lamp01.sql"
  psql <LCA preprod> -X -v ON_ERROR_STOP=1 -v dry_run=1 -f "$FC_DIR/reparation_adresse_qf_lca.sql"
  psql <LCA prod>    -X -v ON_ERROR_STOP=1 -v dry_run=1 -f "$FC_DIR/reparation_adresse_qf_lca.sql"
EOF
