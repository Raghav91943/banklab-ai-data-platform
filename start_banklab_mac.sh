#!/usr/bin/env bash
# Local Mac launcher for a previously populated, synthetic BankLab demonstration.
# Starts existing Docker containers only; NEVER creates ledgers, volumes or databases.
set -euo pipefail

project_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$project_dir"

usage() {
  cat <<'EOF'
Usage:
  ./start_banklab_mac.sh --enable-demo-execution
  ./start_banklab_mac.sh

--enable-demo-execution : Explicitly opt in to the existing read-only synthetic
                          financial sandbox and observed-group demonstration.
No flag                : Browse/discover only; financial sandbox execution OFF.

Use BANKLAB_PRIVATE_ENV_FILE=/path/to/private/.env for a nondefault secret file.
Use BANKLAB_MODEL_OVERRIDE=MODEL for an explicit Gemini model override.
EOF
}

mode='browse'
case "${1:-}" in
  '') ;;
  --enable-demo-execution) mode='demo' ;;
  -h|--help) usage; exit 0 ;;
  *) usage >&2; exit 2 ;;
esac
if (( $# > 1 )); then usage >&2; exit 2; fi

die() { printf 'BankLab startup stopped: %s\n' "$*" >&2; exit 1; }

# Local private credentials are NOT stored or copied into the repository.
private_env="${BANKLAB_PRIVATE_ENV_FILE:-}"
if [[ -z "$private_env" ]]; then
  if [[ -f "$HOME/bank-data-lab/banklab_poc_addon/.env" ]]; then
    private_env="$HOME/bank-data-lab/banklab_poc_addon/.env"
  elif [[ -f .env ]]; then
    private_env="$project_dir/.env"
  fi
fi
if [[ -n "$private_env" ]]; then
  [[ -f "$private_env" ]] || die "Specified private environment file does not exist."
  set -a
  # shellcheck source=/dev/null
  source "$private_env"
  set +a
fi

# This model was confirmed to work in the user's recovered December 2026 demo.
# It intentionally overrides an obsolete model name in the old private .env.
export BANKLAB_GEMINI_MODEL="${BANKLAB_MODEL_OVERRIDE:-gemini-3.5-flash-lite}"
export BANKLAB_STAGE4_FLUREE_URL='http://127.0.0.1:8091'
export BANKLAB_FLUREE_BASE='http://127.0.0.1:8090'

if [[ "$mode" == 'demo' ]]; then
  export BANKLAB_ENABLE_STAGE5C_SANDBOX_EXECUTION=1
  export BANKLAB_ENABLE_STAGE5C_OBSERVED_GROUP_EXECUTION=1
else
  # Browse-only mode must not inherit old demo opt-ins from a private .env.
  unset BANKLAB_ENABLE_STAGE5C_SANDBOX_EXECUTION
  unset BANKLAB_ENABLE_STAGE5C_OBSERVED_GROUP_EXECUTION
fi

[[ -n "${BANKLAB_PG_DSN:-}" ]] || die 'BANKLAB_PG_DSN is missing. Load your existing private BankLab .env.'
[[ -n "${GEMINI_API_KEY:-}${GOOGLE_API_KEY:-}" ]] || die 'Gemini credentials are missing from the private environment.'

# Activate the exact existing environment that ran the smoke-tested demo.
if [[ -f .venv/bin/activate ]]; then
  # shellcheck source=/dev/null
  source .venv/bin/activate
elif [[ -f "$HOME/bank-data-lab/banklab_poc_addon/.venv/bin/activate" ]]; then
  # shellcheck source=/dev/null
  source "$HOME/bank-data-lab/banklab_poc_addon/.venv/bin/activate"
fi
command -v python >/dev/null 2>&1 || die 'Python not found; activate an environment with Streamlit.'
python -c 'import streamlit' >/dev/null 2>&1 || die 'Streamlit not installed in the selected Python environment.'

# Start ONLY previously existing containers. No docker run/create or bootstrap.
command -v docker >/dev/null 2>&1 || die 'Docker CLI is missing. Install/start Docker Desktop.'
if ! docker info >/dev/null 2>&1; then
  if command -v open >/dev/null 2>&1; then
    echo 'Starting Docker Desktop...'
    open -a Docker || true
  fi
  for (( i=0; i<30; i++ )); do
    docker info >/dev/null 2>&1 && break
    sleep 2
  done
  docker info >/dev/null 2>&1 || die 'Docker Engine is unavailable; start Docker Desktop and retry.'
fi
for container in bank_postgres bank_fluree bank_fluree_stage4; do
  docker container inspect "$container" >/dev/null 2>&1 || die "Missing existing container: $container. See LOCAL_MAC_RUNBOOK.md."
  running="$(docker inspect --format '{{.State.Running}}' "$container")"
  if [[ "$running" != 'true' ]]; then
    echo "Starting existing container: $container"
    docker start "$container" >/dev/null || die "Cannot start $container"
  fi
done

# A repeat of the original --memory mistake would silently lose graph state.
cmd="$(docker inspect --format '{{json .Config.Cmd}}' bank_fluree_stage4)"
[[ "$cmd" != *--memory* ]] || die 'Stage 4 Fluree uses --memory; refusing to use an ephemeral knowledge graph.'
mount="$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/var/lib/fluree"}}{{.Name}}{{end}}{{end}}' bank_fluree_stage4)"
[[ "$mount" == 'banklab_stage4_persistent' ]] || die "Stage 4 is not using the validated persistent volume 'banklab_stage4_persistent' (found: ${mount:-none})."

command -v curl >/dev/null 2>&1 || die 'curl is missing.'
ready=0
for (( i=0; i<20; i++ )); do
  if curl -fsS --max-time 2 'http://127.0.0.1:8091/health' >/dev/null 2>&1; then
    ready=1; break
  fi
  sleep 1
done
(( ready == 1 )) || die 'Persistent Stage 4 Fluree not healthy on localhost:8091.'

ledger_json="$(curl -fsS --max-time 5 'http://127.0.0.1:8091/v1/fluree/ledgers')" || die 'Cannot list Fluree ledgers.'
printf '%s' "$ledger_json" | python -c '
import json, sys
try:
    ledgers=json.load(sys.stdin)
    good=any(isinstance(x,dict) and x.get("name")=="banklab-stage4-sandbox-v052"
             and x.get("branch")=="main" and isinstance(x.get("t"),int) and x["t"]>=4
             for x in ledgers)
except (ValueError,TypeError):
    good=False
if not good:
    sys.stderr.write("Required Stage 4 ledger at t>=4 missing. Do NOT bootstrap blindly; see LOCAL_MAC_RUNBOOK.md.\n")
    sys.exit(1)
' || die 'Fluree ledger verification failed.'

printf 'Ready: PostgreSQL, original Fluree, persistent Stage 4 Fluree (t >= 4).\n'
printf 'Mode: %s | Gemini model: %s | http://127.0.0.1:%s\n' "$mode" "$BANKLAB_GEMINI_MODEL" "${BANKLAB_STREAMLIT_PORT:-8505}"
printf 'Stop with Ctrl+C. If Streamlit reports the port in use, stop the older server first.\n'
exec python -m streamlit run app_redesign.py \
  --server.address 127.0.0.1 \
  --server.port "${BANKLAB_STREAMLIT_PORT:-8505}"
