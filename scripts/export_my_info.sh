#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT_DIR="${1:-$ROOT_DIR/portable/my-info}"

rm -rf "$OUT_DIR"
mkdir -p "$OUT_DIR"

copy_if_exists() {
  local src="$1"
  local dst="$2"
  if [[ -e "$src" ]]; then
    mkdir -p "$(dirname "$dst")"
    cp -a "$src" "$dst"
  fi
}

echo "Exporting personal workspace info to: $OUT_DIR"

copy_if_exists "$ROOT_DIR/.env" "$OUT_DIR/.env"
copy_if_exists "$ROOT_DIR/knowledge/profile.yaml" "$OUT_DIR/knowledge/profile.yaml"
copy_if_exists "$ROOT_DIR/knowledge/skills.yaml" "$OUT_DIR/knowledge/skills.yaml"
copy_if_exists "$ROOT_DIR/knowledge/personality.yaml" "$OUT_DIR/knowledge/personality.yaml"
copy_if_exists "$ROOT_DIR/knowledge/credentials.yaml" "$OUT_DIR/knowledge/credentials.yaml"
copy_if_exists "$ROOT_DIR/knowledge/experience" "$OUT_DIR/knowledge/experience"
copy_if_exists "$ROOT_DIR/knowledge/projects" "$OUT_DIR/knowledge/projects"

copy_if_exists "$ROOT_DIR/data/jobs" "$OUT_DIR/data/jobs"
copy_if_exists "$ROOT_DIR/data/contracts" "$OUT_DIR/data/contracts"
copy_if_exists "$ROOT_DIR/data/explorer.db" "$OUT_DIR/data/explorer.db"
copy_if_exists "$ROOT_DIR/data/schema.sql" "$OUT_DIR/data/schema.sql"
copy_if_exists "$ROOT_DIR/data/jobs/scout-state.yaml" "$OUT_DIR/data/jobs/scout-state.yaml"

cat > "$OUT_DIR/manifest.txt" <<EOF
exported_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)
exported_by=$(whoami)
hostname=$(hostname)
repo=Mercury_Alpha_Test
EOF

cat <<EOF
Done.

Portable folder created at:
  $OUT_DIR

Move this folder to the other computer, then run:
  ./scripts/import_my_info.sh "$OUT_DIR"
  ./scripts/instant_bootstrap.sh --start-tracker
EOF
