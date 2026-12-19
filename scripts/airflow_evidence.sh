#!/usr/bin/env bash
set -euo pipefail

DAG="intake_release"
OUT="artifacts/airflow"
CURRENT="releases/current.json"
COMPOSE="docker compose --profile orchestration"
RUN_TIMEOUT="${RUN_TIMEOUT:-1800}"
POLL="${POLL:-8}"

log() { echo "[$(date +%H:%M:%S)] $*"; }
die() { echo "ERROR: $*" >&2; exit 1; }

af() {
  local out rc
  out=$($COMPOSE run --rm airflow airflow "$@" 2>&1)
  rc=$?
  echo "$out" | grep -vE '^(Container|Network) |Waiting|Healthy|Permission denied|log folder' || true
  return $rc
}

trigger() {
  local conf=$1 out
  out=$(af dags trigger "$DAG" -c "$conf" -o json)
  echo "$out" | grep '^\[' | python3 -c "import json,sys; print(json.load(sys.stdin)[-1]['dag_run_id'])"
}

wait_run() {
  local run_id=$1 start now state
  start=$(date +%s)
  while :; do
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

capture_states() {
  local run_id=$1 file=$2
  af tasks states-for-dag-run "$DAG" "$run_id" | tee "$file"
}

sha() { [ -f "$CURRENT" ] && sha256sum "$CURRENT" | awk '{print $1}' || echo "absent"; }

[ -f "$CURRENT" ] || die "$CURRENT not found (run a release first?)"
command -v docker >/dev/null || die "docker not found"

if [ -d airflow_home ] && [ ! -w airflow_home ]; then
  log "airflow_home is not writable by uid $(id -u); fixing ownership (may need sudo)..."
  sudo chown -R "$(id -u):$(id -g)" airflow_home
fi
mkdir -p airflow_home "$OUT"

log "Starting stack (mlflow + airflow)..."
$COMPOSE up -d airflow
log "Waiting for the scheduler to register the DAG..."
sleep 25
af dags unpause "$DAG" -y

log "Demo 1: dependency graph"
af dags show "$DAG" | tee "$OUT/01_dependencies.txt"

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
