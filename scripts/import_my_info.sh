#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
IN_DIR="${1:-$ROOT_DIR/portable/my-info}"

if [[ ! -d "$IN_DIR" ]]; then
  echo "Info folder not found: $IN_DIR" >&2
  exit 1
fi

echo "Importing personal workspace info from: $IN_DIR"

mkdir -p "$ROOT_DIR/knowledge/experience" "$ROOT_DIR/knowledge/projects"
mkdir -p "$ROOT_DIR/data/jobs" "$ROOT_DIR/data/contracts"

copy_back() {
  local src="$1"
  local dst="$2"
  if [[ -e "$src" ]]; then
    mkdir -p "$(dirname "$dst")"
    cp -a "$src" "$dst"
  fi
}

copy_back "$IN_DIR/.env" "$ROOT_DIR/.env"
copy_back "$IN_DIR/knowledge/profile.yaml" "$ROOT_DIR/knowledge/profile.yaml"
copy_back "$IN_DIR/knowledge/skills.yaml" "$ROOT_DIR/knowledge/skills.yaml"
copy_back "$IN_DIR/knowledge/personality.yaml" "$ROOT_DIR/knowledge/personality.yaml"
copy_back "$IN_DIR/knowledge/credentials.yaml" "$ROOT_DIR/knowledge/credentials.yaml"
copy_back "$IN_DIR/knowledge/experience/." "$ROOT_DIR/knowledge/experience/"
copy_back "$IN_DIR/knowledge/projects/." "$ROOT_DIR/knowledge/projects/"

copy_back "$IN_DIR/data/jobs/." "$ROOT_DIR/data/jobs/"
copy_back "$IN_DIR/data/contracts/." "$ROOT_DIR/data/contracts/"
copy_back "$IN_DIR/data/explorer.db" "$ROOT_DIR/data/explorer.db"
copy_back "$IN_DIR/data/schema.sql" "$ROOT_DIR/data/schema.sql"
copy_back "$IN_DIR/data/jobs/scout-state.yaml" "$ROOT_DIR/data/jobs/scout-state.yaml"

echo "Import complete."
echo "Next: ./scripts/instant_bootstrap.sh --start-tracker"
