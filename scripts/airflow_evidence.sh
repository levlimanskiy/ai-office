#!/usr/bin/env bash
# airflow_evidence.sh (PLAN.md §12, P10 acceptance).
#
# Captures the §12 demonstrations under artifacts/airflow/:
#   1. dependencies  - `airflow dags show intake_release` (task graph)
#   2. success       - v2-structured / eval_v1 -> all four tasks `success`,
#                      releases/current.json updated
#   3. blocked       - v3-fast / eval_v2 (long/noisy) -> validate `failed`,
#                      publish `upstream_failed`; asserts current.json
#                      byte-identical (v3-fast passes eval_v1, so the blocked
#                      run uses the long/noisy eval_v2 set)
#   4. rerun         - re-trigger same params -> same run_key, evaluate skips
#                      inference (new MLflow run tagged rerun_of), publish
#                      reports already-published, current.json unchanged
#
# (The §12 transient-Ollama-failure retry demo is not driven here: in the DAG
# `evaluate` runs in eval mode, which catches LLM transport errors and falls
# back to needs_review, so a transient outage does not fail the task; and after
# demo 2 the run dir is complete so evaluate skips inference. retries=2 is still
# configured on the task.)
#
# Usage (HUMAN, live backend — the agent NEVER runs this, §0.2):
#   export ALLOW_LIVE_LLM=1 OLLAMA_BASE_URL=http://localhost:11434
#   bash scripts/airflow_evidence.sh
#
# The script drives the DAG via the Airflow CLI (docker compose run) and the
# pipeline CLIs run inside /opt/intake-venv.
set -euo pipefail

# --- config -----------------------------------------------------------------
DAG="intake_release"
OUT="artifacts/airflow"
CURRENT="releases/current.json"
COMPOSE="docker compose --profile orchestration"
RUN_TIMEOUT="${RUN_TIMEOUT:-1800}"   # seconds to wait for one DAG run (30 min)
POLL="${POLL:-8}"                    # seconds between state polls

# --- helpers ----------------------------------------------------------------
log() { echo "[$(date +%H:%M:%S)] $*"; }
die() { echo "ERROR: $*" >&2; exit 1; }

# Run an Airflow CLI command; print its output (compose noise stripped);
# return the command's exit code.
af() {
  local out rc
  out=$($COMPOSE run --rm airflow airflow "$@" 2>&1)
  rc=$?
  echo "$out" | grep -vE '^(Container|Network) |Waiting|Healthy|Permission denied|log folder' || true
  return $rc
}

# Trigger the DAG with a conf JSON; print the new run_id.
trigger() {
  local conf=$1 out
  out=$(af dags trigger "$DAG" -c "$conf" -o json)
  echo "$out" | grep '^\[' | python3 -c "import json,sys; print(json.load(sys.stdin)[-1]['dag_run_id'])"
}

# Wait for a DAG run to reach a terminal state; print the final state.
wait_run() {
  local run_id=$1 start now state
  start=$(date +%s)
  while :; do
    # `airflow dags state` prints "<state>,<conf-json>"; take the first field.
    state=$(af dags state "$DAG" "$run_id" 2>/dev/null | tail -1 | cut -d, -f1 | tr -d '[:space:]' || true)
    case "$state" in success|failed) echo "$state"; return 0 ;; esac
    now=$(date +%s)
    if (( now - start > RUN_TIMEOUT )); then
      echo "TIMEOUT waiting for run $run_id (last state: ${state:-unknown})" >&2
      return 1
    fi
    sleep "$POLL"
  done
}

# Capture `airflow tasks states-for-dag-run` for a run into a file.
capture_states() {
  local run_id=$1 file=$2
  af tasks states-for-dag-run "$DAG" "$run_id" | tee "$file"
}

# sha256 of releases/current.json (empty string if the file is absent).
sha() { [ -f "$CURRENT" ] && sha256sum "$CURRENT" | awk '{print $1}' || echo "absent"; }

# --- preconditions ----------------------------------------------------------
[ -f "$CURRENT" ] || die "$CURRENT not found (run a release first?)"
command -v docker >/dev/null || die "docker not found"

# Ensure airflow_home is host-writable (Docker may have created it as root).
if [ -d airflow_home ] && [ ! -w airflow_home ]; then
  log "airflow_home is not writable by uid $(id -u); fixing ownership (may need sudo)..."
  sudo chown -R "$(id -u):$(id -g)" airflow_home
fi
mkdir -p airflow_home "$OUT"

# Bring the stack up (mlflow + airflow scheduler/webserver) and unpause the DAG.
log "Starting stack (mlflow + airflow)..."
$COMPOSE up -d airflow
log "Waiting for the scheduler to register the DAG..."
sleep 25
af dags unpause "$DAG" -y

# --- Demo 1: dependencies ---------------------------------------------------
log "Demo 1: dependency graph"
af dags show "$DAG" | tee "$OUT/01_dependencies.txt"

# --- Demo 2: successful run (v2-structured / eval_v1) -----------------------
log "Demo 2: successful run (v2-structured / eval_v1)"
before=$(sha)
run2=$(trigger '{"release_config":"v2-structured","eval_version":"eval_v1","gate_profile":"release"}')
log "run_id=$run2"
state2=$(wait_run "$run2")
capture_states "$run2" "$OUT/02_success_states.txt"
after=$(sha)
printf 'current.json before=%s\nafter   =%s\n' "$before" "$after" > "$OUT/02_success_current.json.sha256"
[ "$state2" = "success" ] || die "Demo 2: run state=$state2 (want success)"
log "Demo 2: SUCCESS (all four tasks)"

# --- Demo 3: blocked run (v3-fast / eval_v2, long/noisy) --------------------
log "Demo 3: blocked run (v3-fast / eval_v2 — expected to FAIL the gate)"
before=$(sha)
run3=$(trigger '{"release_config":"v3-fast","eval_version":"eval_v2","gate_profile":"release"}')
log "run_id=$run3"
state3=$(wait_run "$run3")
capture_states "$run3" "$OUT/03_blocked_states.txt"
after=$(sha)
printf 'current.json before=%s\nafter   =%s\n' "$before" "$after" > "$OUT/03_blocked_current.json.sha256"
[ "$before" = "$after" ] || die "Demo 3: current.json CHANGED (before=$before after=$after)"
log "Demo 3: run state=$state3 (expect failed at validate); current.json byte-identical"

# --- Demo 4: idempotent rerun (same params) ---------------------------------
log "Demo 4: idempotent rerun (same params -> same run_key, no recompute)"
before=$(sha)
run4=$(trigger '{"release_config":"v2-structured","eval_version":"eval_v1","gate_profile":"release"}')
log "run_id=$run4"
state4=$(wait_run "$run4")
capture_states "$run4" "$OUT/04_rerun_states.txt"
after=$(sha)
printf 'current.json before=%s\nafter   =%s\n' "$before" "$after" > "$OUT/04_rerun_current.json.sha256"
[ "$before" = "$after" ] || die "Demo 4: current.json CHANGED (before=$before after=$after)"
log "Demo 4: run state=$state4; current.json unchanged"

log "ALL DEMOS CAPTURED under $OUT/"
log "Files:"
ls -1 "$OUT"
