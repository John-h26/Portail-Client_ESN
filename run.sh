#!/usr/bin/env bash
# Lancement simple du Portail Client ESN (PostgreSQL embarqué + FastAPI).
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -x ".venv/bin/python" ]; then
  echo "→ Création de l'environnement virtuel…"
  python3 -m venv .venv
fi

if ! .venv/bin/python -c "import fastapi, psycopg, pgserver" >/dev/null 2>&1; then
  echo "→ Installation des dépendances…"
  if command -v uv >/dev/null 2>&1; then
    VIRTUAL_ENV=.venv uv pip install -r requirements.txt
  elif [ -x ".venv/bin/pip" ]; then
    .venv/bin/pip install -r requirements.txt
  else
    .venv/bin/python -m ensurepip --upgrade
    .venv/bin/python -m pip install -r requirements.txt
  fi
fi

exec .venv/bin/python manage.py run --port "${PORT:-8000}"
