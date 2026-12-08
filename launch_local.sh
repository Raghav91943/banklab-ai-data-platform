#!/usr/bin/env bash
# Local-only Streamlit launcher. Does not start infrastructure or source secrets.
set -euo pipefail
cd "$(dirname "$0")"
if [[ -f .venv/bin/activate ]]; then
  # shellcheck disable=SC1091
  source .venv/bin/activate
elif [[ -f "${HOME}/bank-data-lab/banklab_poc_addon/.venv/bin/activate" ]]; then
  # shellcheck disable=SC1091
  source "${HOME}/bank-data-lab/banklab_poc_addon/.venv/bin/activate"
fi
if command -v python >/dev/null 2>&1; then
  PYTHON_CMD=python
elif command -v python3 >/dev/null 2>&1; then
  PYTHON_CMD=python3
else
  echo 'Python is not installed or not on PATH.' >&2
  exit 1
fi
if ! "$PYTHON_CMD" -c 'import streamlit' >/dev/null 2>&1; then
  echo 'Streamlit unavailable in the active Python environment. Activate the existing BankLab venv or install requirements_poc.txt.' >&2
  exit 1
fi
exec "$PYTHON_CMD" -m streamlit run app_redesign.py --server.address 127.0.0.1 --server.port "${BANKLAB_STREAMLIT_PORT:-8505}"
