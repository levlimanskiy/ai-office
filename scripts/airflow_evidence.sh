#!/usr/bin/env bash
# airflow_evidence.sh (PLAN.md §12, P10 acceptance).
#
# Captures the four §12 demonstrations under artifacts/airflow/:
#   1. dependencies  - `airflow dags show intake_release` (task graph)
#   2. success       - v2-structured / eval_v1 -> all four tasks `success`,
#                      releases/current.json updated
#   3. blocked       - v3-fast / eval_v1 -> validate `failed`, publish
#                      `upstream_failed`; asserts current.json byte-identical
#   4. retry / rerun - (a) transient Ollama outage -> evaluate retried, succeeds
#                      (b) re-trigger same params -> same run_key, evaluate skips
#                          inference (new MLflow run tagged rerun_of), publish
#                          reports already-published, current.json unchanged
#
# Usage (HUMAN, live backend — the agent NEVER runs this, §0.2):
#   export ALLOW_LIVE_LLM=1 OLLAMA_BASE_URL=http://localhost:11434
#   bash scripts/airflow_evidence.sh
#
# The script drives the DAG via the Airflow CLI (docker compose run) and the
# pipeline CLIs run inside /opt/intake-venv. It stops/starts the host Ollama
# service for demo 4a; override OLLAMA_STOP / OLLAMA_START if your setup differs.
set -euo pipefail

# --- config -----------------------------------------------------------------
DAG="intake_release"
OUT="artifacts/airflow"
CURRENT="releases/current.json"
COMPOSE="docker compose --profile orchestration"
RUN_TIMEOUT="${RUN_TIMEOUT:-1800}"   # seconds to wait for one DAG run (30 min)
POLL="${POLL:-8}"                    # seconds between state polls

# Ollama stop/start for the transient-failure demo (demo 4a). Override to match
# your host (e.g. `sudo systemctl stop ollama` if it is a system service).
OLLAMA_STOP="${OLLAMA_STOP:-systemctl stop ollama}"
OLLAMA_START="${OLLAMA_START:-systemctl start ollama}"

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

# Safety: make sure Ollama is left running even if the script dies mid-demo-4a.
cleanup() {
  local rc=$?
  if [ "${OLLAMA_DOWN:-0}" = "1" ]; then
    log "cleanup: Ollama was stopped; restarting it..."
    $OLLAMA_START || true
  fi
  exit "$rc"
}
trap cleanup EXIT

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

# --- Demo 3: blocked run (v3-fast / eval_v1) --------------------------------
log "Demo 3: blocked run (v3-fast / eval_v1 — expected to FAIL the gate)"
before=$(sha)
run3=$(trigger '{"release_config":"v3-fast","eval_version":"eval_v1","gate_profile":"release"}')
log "run_id=$run3"
state3=$(wait_run "$run3")
capture_states "$run3" "$OUT/03_blocked_states.txt"
after=$(sha)
printf 'current.json before=%s\nafter   =%s\n' "$before" "$after" > "$OUT/03_blocked_current.json.sha256"
[ "$before" = "$after" ] || die "Demo 3: current.json CHANGED (before=$before after=$after)"
log "Demo 3: run state=$state3 (expect failed at validate); current.json byte-identical"

# --- Demo 4a: transient Ollama failure -> evaluate retried, succeeds --------
log "Demo 4a: transient Ollama outage (stop Ollama, let evaluate fail once, restart)"
$OLLAMA_STOP
OLLAMA_DOWN=1
run4a=$(trigger '{"release_config":"v2-structured","eval_version":"eval_v1","gate_profile":"release"}')
log "run_id=$run4a (Ollama is DOWN)"
# Wait until evaluate's first attempt has failed (state up_for_retry), then bring
# Ollama back up inside the 30 s retry_delay window so the retry succeeds.
tstate=""
for _ in $(seq 1 60); do
  tstate=$(af tasks state "$DAG" evaluate "$run4a" 2>/dev/null | tail -1 | tr -d '[:space:]' || true)
  [ "$tstate" = "up_for_retry" ] && break
  sleep 5
done
log "evaluate state=$tstate; restarting Ollama"
$OLLAMA_START
OLLAMA_DOWN=0
state4a=$(wait_run "$run4a")
capture_states "$run4a" "$OUT/04a_retry_states.txt"
[ "$state4a" = "success" ] || die "Demo 4a: run state=$state4a (want success via retry)"
log "Demo 4a: SUCCESS (evaluate retried after transient Ollama outage)"

# --- Demo 4b: idempotent rerun (same params) --------------------------------
log "Demo 4b: idempotent rerun (same params -> same run_key, no recompute)"
before=$(sha)
run4b=$(trigger '{"release_config":"v2-structured","eval_version":"eval_v1","gate_profile":"release"}')
log "run_id=$run4b"
state4b=$(wait_run "$run4b")
capture_states "$run4b" "$OUT/04b_rerun_states.txt"
after=$(sha)
printf 'current.json before=%s\nafter   =%s\n' "$before" "$after" > "$OUT/04b_rerun_current.json.sha256"
[ "$before" = "$after" ] || die "Demo 4b: current.json CHANGED (before=$before after=$after)"
log "Demo 4b: run state=$state4b; current.json unchanged"

log "ALL DEMOS CAPTURED under $OUT/"
log "Files:"
ls -1 "$OUT"
