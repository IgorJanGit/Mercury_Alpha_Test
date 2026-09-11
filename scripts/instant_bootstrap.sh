#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

START_TRACKER=false
if [[ "${1:-}" == "--start-tracker" ]]; then
  START_TRACKER=true
fi

if [[ ! -d .venv ]]; then
  echo "Creating .venv..."
  python3 -m venv .venv
fi

source .venv/bin/activate

echo "Installing/updating Python deps..."
pip install -q --upgrade pip
pip install -q pyyaml requests posthog fastapi uvicorn

mkdir -p data/jobs data/contracts knowledge/experience knowledge/projects scripts/logs

if [[ ! -f data/explorer.db ]]; then
  echo "Initializing database..."
  python3 scripts/import_to_db.py
fi

if [[ ! -f knowledge/personality.yaml ]]; then
  cat > knowledge/personality.yaml <<'EOF'
questions:
  - q: "Question"
    a: "Answer"
EOF
fi

if $START_TRACKER; then
  echo "Starting tracker on http://127.0.0.1:8000"
  exec .venv/bin/uvicorn job_tracker_app:app --app-dir scripts --host 127.0.0.1 --port 8000
fi

cat <<EOF
Instant bootstrap complete.

You can now run:
  ./.venv/bin/uvicorn job_tracker_app:app --app-dir scripts --host 127.0.0.1 --port 8000
EOF
