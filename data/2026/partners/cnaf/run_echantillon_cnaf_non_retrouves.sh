#!/usr/bin/env bash
#
# Draws the sample of the CAF inscrits without a matricule found nowhere
# (08_12_2026_echantillon_cnaf_non_retrouves.py), with what the FranceConnect worker database
# knows of them: opens a Scalingo tunnel to that database, runs the script, closes the tunnel.
#
#   run_echantillon_cnaf_non_retrouves.sh <cnaf-non-retrouves-AAAA-MM-JJTHH-MM-SS.csv>
#
# The tunnel's own output goes to <input>.tunnel.log, next to the input.
#
# Variables read from data/.env, the environment winning over it:
#   SCALINGO_APP                  app hosting the worker database        (required)
#   SCALINGO_API_TOKEN            API token, for a non-interactive `scalingo`
#   SCALINGO_SSH_IDENTITY         SSH private key for db-tunnel           (optional)
#   CNAF_ECHANTILLON_TUNNEL_PORT  local Postgres tunnel port              (default 10003, apart
#                                 from the FranceConnect cron's 10000/10001 and the dashboard's
#                                 10002 so all can run at once)

set -Eeuo pipefail
# The sample carries identities.
umask 007

CNAF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA_DIR="$(cd "$CNAF_DIR/../../.." && pwd)"

log() { printf '%s  %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"; }
die() { log "ERREUR : $*" >&2; exit 1; }

# open_tunnel, close_tunnels, tunnel_database_url
# shellcheck source=../../../utils/scalingo_tunnel.sh
. "$DATA_DIR/utils/scalingo_tunnel.sh"

(( $# == 1 )) || die "usage : $0 <cnaf-non-retrouves-AAAA-MM-JJTHH-MM-SS.csv>"
[[ -f "$1" ]] || die "fichier introuvable : $1"
INPUT="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"

# --- Configuration ------------------------------------------------------------------

CONFIG_VARS=(SCALINGO_APP SCALINGO_API_TOKEN SCALINGO_SSH_IDENTITY CNAF_ECHANTILLON_TUNNEL_PORT)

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

CNAF_ECHANTILLON_TUNNEL_PORT="${CNAF_ECHANTILLON_TUNNEL_PORT:-10003}"
LOG_FILE="$INPUT.tunnel.log"

[[ -n "${SCALINGO_APP:-}" ]] || die "variable d'environnement manquante : SCALINGO_APP"
command -v psql >/dev/null     || die "psql introuvable"
command -v scalingo >/dev/null || die "scalingo introuvable"

# --- Tunnel and sample --------------------------------------------------------------

trap close_tunnels EXIT

open_tunnel SCALINGO_POSTGRESQL_URL "$CNAF_ECHANTILLON_TUNNEL_PORT"
tunnel_database_url "$CNAF_ECHANTILLON_TUNNEL_PORT" FC_DATABASE_URL
export FC_DATABASE_URL

"$DATA_DIR/.venv/bin/python" "$CNAF_DIR/08_12_2026_echantillon_cnaf_non_retrouves.py" "$INPUT"
