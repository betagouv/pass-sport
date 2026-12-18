#!/usr/bin/env bash
# Full run: QPV/FRR referentials -> geocoding -> address import -> qpv/zrr computation -> prod export.
# Each step calls a package.json pnpm command (also usable on its own).
# File names (input, geocoding output, referentials, export) are read from package.json.
# All output is also written to logs/traitement-AAAAMMJJ-HHMMSS.log.
#
# Usage: cd scripts && pnpm traitement

set -uo pipefail

cd "$(dirname "$0")"

# Timestamp shared by the log and the export file (used by the export:qpv-zrr command)
export HORODATAGE
HORODATAGE=$(date +%Y%m%d-%H%M%S)

LOG_DIR="logs"
LOG="$LOG_DIR/traitement-$HORODATAGE.log"
mkdir -p "$LOG_DIR"
exec > >(tee -a "$LOG") 2>&1

TOTAL=5
DEBUT=$SECONDS

log() { printf '[%s] %s\n' "$(date +%H:%M:%S)" "$*"; }
ok()  { printf '           ✓ %s\n' "$*"; }
ko()  { printf '           ✗ %s\n' "$*"; }
warn(){ printf '           ⚠ %s\n' "$*"; }

trap 'log "⛔ Interrompu"; exit 130' INT TERM

# Runs a step, prints its start, duration and outcome; stops everything on the first failure.
run_step() {
  local num="$1" label="$2"; shift 2
  local start=$SECONDS code
  echo
  log "▶ $num/$TOTAL $label"
  "$@"
  code=$?
  if [ "$code" -ne 0 ]; then
    log "❌ $num/$TOTAL $label : ÉCHEC (code $code, $((SECONDS - start))s)"
    log "   Traitement arrêté. Log complet : scripts/$LOG"
    exit "$code"
  fi
  log "✅ $num/$TOTAL $label ($((SECONDS - start))s)"
}

# Data rows of a CSV (header excluded, a last line without newline included)
nb_lignes() { awk 'END { print (NR > 0 ? NR - 1 : 0) }' "$1"; }

pkg_script() { node -p "require('./package.json').scripts['$1'] || ''"; }

# ---------------------------------------------------------------------------
# Pre-checks
# ---------------------------------------------------------------------------
verifications() {
  local erreurs=0 c

  for c in pnpm node psql pg_isready ogr2ogr curl; do
    command -v "$c" >/dev/null || { ko "commande introuvable : $c"; erreurs=1; }
  done
  [ "$erreurs" -eq 0 ] && ok "outils présents (pnpm, node, psql, ogr2ogr, curl)"

  if [ -x node_modules/.bin/addok-geocode ]; then
    ok "addok-geocode installé"
  else
    ko "addok-geocode absent : lancer 'pnpm install' dans scripts/"; erreurs=1
  fi

  # File names read from package.json
  local start import_adresse export ref
  start=$(pkg_script start)
  import_adresse=$(pkg_script import:adresse)
  export=$(pkg_script export:qpv-zrr)
  INPUT=$(sed -nE 's/^cat ([^ |]+).*/\1/p' <<<"$start")
  GEOCODE=$(sed -nE 's/.*> *([^ >]+)$/\1/p' <<<"$start")
  IMPORT_SRC=$(sed -nE 's/.*< *([^ <]+)$/\1/p' <<<"$import_adresse")
  # Export path is a template holding ${HORODATAGE:-...}, resolved with this run's timestamp
  EXPORT=$(sed -nE 's/.*> *(.+)$/\1/p' <<<"$export")
  [ -n "$EXPORT" ] && EXPORT=$(eval "printf '%s' \"$EXPORT\"")
  ADDOK_URL=$(sed -nE 's/.*--service "?([^" ]+)"?.*/\1/p' <<<"$start")

  if [ -z "$INPUT" ] || [ -z "$GEOCODE" ] || [ -z "$IMPORT_SRC" ] || [ -z "$EXPORT" ] || [ -z "$ADDOK_URL" ]; then
    ko "impossible de lire les fichiers dans package.json (commandes start, import:adresse, export:qpv-zrr)"; erreurs=1
  elif [ "$GEOCODE" != "$IMPORT_SRC" ]; then
    ko "package.json incohérent : start écrit '$GEOCODE' mais import:adresse lit '$IMPORT_SRC'"; erreurs=1
  else
    ok "package.json cohérent (sortie géocodage : $GEOCODE)"
  fi

  if [ -n "$INPUT" ] && [ -s "$INPUT" ]; then
    NB_ENTREE=$(nb_lignes "$INPUT")
    ok "fichier d'entrée : $INPUT ($NB_ENTREE adresses)"
  else
    ko "fichier d'entrée absent ou vide : ${INPUT:-?}"; erreurs=1
  fi

  # Referentials are not versioned: downloaded by hand (see README)
  for ref in $(grep -oE '\.\./latest-[a-z]+/[^ "]+' <<<"$(pkg_script import:qpv) $(pkg_script import:frr)"); do
    if [ -s "$ref" ]; then
      ok "référentiel présent : ${ref#../}"
    else
      ko "référentiel absent : ${ref#../} (à télécharger, voir README)"; erreurs=1
    fi
  done

  if pg_isready -q -h localhost -p 9000; then
    ok "PostGIS joignable (localhost:9000)"
  else
    ko "PostGIS injoignable sur localhost:9000 : lancer 'docker compose up -d'"; erreurs=1
  fi

  if [ -n "$ADDOK_URL" ] && curl -sf -m 10 "$ADDOK_URL/search/?q=paris&limit=1" | grep -q '"features"'; then
    ok "addok répond ($ADDOK_URL)"
  else
    ko "addok ne répond pas (${ADDOK_URL:-?}) : vérifier 'docker compose logs addok'"; erreurs=1
  fi

  return "$erreurs"
}

# ---------------------------------------------------------------------------
# Steps
# ---------------------------------------------------------------------------
geocodage() {
  pnpm start || return $?
  if [ ! -s "$GEOCODE" ]; then
    ko "fichier géocodé vide : $GEOCODE"; return 1
  fi
  local nb
  nb=$(nb_lignes "$GEOCODE")
  if [ "$nb" -ne "$NB_ENTREE" ]; then
    warn "$nb lignes en sortie pour $NB_ENTREE en entrée"
  else
    ok "$nb adresses géocodées → $GEOCODE"
  fi
}

export_prod() {
  pnpm export:qpv-zrr || return $?
  local nb
  nb=$(nb_lignes "$EXPORT")
  if [ "$nb" -eq 0 ]; then
    warn "aucune adresse en QPV ou ZRR exportée"
  else
    ok "$nb adresses exportées → $EXPORT"
  fi
}

# ---------------------------------------------------------------------------
log "Traitement complet — log : scripts/$LOG"
run_step 0 "Vérifications préalables" verifications
run_step 1 "Import des référentiels QPV + FRR" pnpm import:all
run_step 2 "Géocodage ($NB_ENTREE adresses)" geocodage
run_step 3 "Import des adresses géocodées" pnpm import:adresse
run_step 4 "Calcul des colonnes qpv / zrr" pnpm update:all
run_step 5 "Export CSV pour la prod" export_prod

echo
log "🏁 Traitement terminé avec succès en $((SECONDS - DEBUT))s"
PGPASSWORD=password psql -X -x -q -h localhost -p 9000 -U gis -d postgres -f ../sql/bilan.sql
log "Fichier à injecter en prod : ${EXPORT#../} — log : scripts/$LOG"
log "À reporter dans sql/import-updated-qpv-frr.sql : '/csv/$(basename "$EXPORT")'"
