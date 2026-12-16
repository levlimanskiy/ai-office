#!/usr/bin/env bash
# preflight.sh — P0 host preflight for the LLM Document Intake Service.
#
# Verifies the host is ready for the project (PLAN.md §9.1, P0 acceptance).
# Prints PASS/FAIL for each check and exits non-zero if any CORE check fails.
#
# Usage:
#   scripts/preflight.sh            # core checks; model checks are WARN if absent
#   scripts/preflight.sh --strict   # model checks become hard FAIL (run after H1)
#
# Language: English (per PLAN.md). Only data/prompt text elsewhere is Russian.

set -u

# --- config -----------------------------------------------------------------
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_PY="$REPO_ROOT/.venv/bin/python"
OLLAMA_URL="http://localhost:11434"
MIN_DISK_GB=30          # P0 hard requirement
IDEAL_DISK_GB=100       # §9.1 ideal (else pull candidates one at a time)
CANDIDATE_MODELS=("qwen2.5:14b" "gemma4:12b" "qwen2.5:7b")
STRICT=0
[[ "${1:-}" == "--strict" ]] && STRICT=1

PASS=0; FAIL=0; WARN=0
ok()   { printf '  \033[32mPASS\033[0m  %s\n' "$1"; PASS=$((PASS+1)); }
bad()  { printf '  \033[31mFAIL\033[0m  %s\n' "$1"; FAIL=$((FAIL+1)); }
warn() { printf '  \033[33mWARN\033[0m  %s\n' "$1"; WARN=$((WARN+1)); }
info() { printf '         %s\n' "$1"; }

echo "LLM Intake Service — host preflight (PLAN.md P0)"
echo "repo root: $REPO_ROOT"
echo

# --- 1. Docker --------------------------------------------------------------
echo "[docker]"
if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
  ok "docker daemon reachable ($(docker --version 2>&1))"
else
  bad "docker not installed or daemon not reachable"
fi
if docker compose version >/dev/null 2>&1; then
  ok "docker compose ($(docker compose version --short 2>/dev/null))"
else
  bad "docker compose not available"
fi
if id -nG 2>/dev/null | tr ' ' '\n' | grep -qx docker; then
  ok "current user in 'docker' group"
else
  warn "current user NOT in 'docker' group (re-login needed after usermod)"
fi

# --- 2. GPU -----------------------------------------------------------------
echo "[gpu]"
if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi >/dev/null 2>&1; then
  ok "nvidia-smi: $(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader 2>/dev/null)"
else
  bad "nvidia-smi not available (no GPU / driver)"
fi

# --- 3. Ollama --------------------------------------------------------------
echo "[ollama]"
if command -v ollama >/dev/null 2>&1; then
  ok "ollama CLI: $(ollama --version 2>&1 | head -1)"
else
  bad "ollama CLI not installed"
fi
if ver=$(curl -s --max-time 3 "$OLLAMA_URL/api/version" 2>/dev/null); then
  ok "ollama API: $ver"
else
  bad "ollama API not reachable at $OLLAMA_URL"
fi
bindline=$(ss -ltn 2>/dev/null | grep ':11434' | head -1)
if echo "$bindline" | grep -qE '(\*|0\.0\.0\.0):11434'; then
  ok "ollama bound to wildcard (container path OK, §9.2 rung 2)"
elif echo "$bindline" | grep -q '127.0.0.1:11434'; then
  warn "ollama bound to 127.0.0.1 only — containers will NOT reach it (set OLLAMA_HOST=0.0.0.0)"
else
  warn "could not determine ollama bind address"
fi

# --- 4. Ports ---------------------------------------------------------------
echo "[ports]"
for p in 8000 5000 8080; do
  if ss -ltn 2>/dev/null | awk '{print $4}' | grep -qE "[:.]$p\$"; then
    warn "port $p is IN USE (expected free before starting services)"
  else
    ok "port $p free"
  fi
done

# --- 5. Disk ----------------------------------------------------------------
echo "[disk]"
avail_kb=$(df --output=avail -k "$REPO_ROOT" 2>/dev/null | tail -1 | tr -d ' ')
if [[ "$avail_kb" =~ ^[0-9]+$ ]]; then
  avail_gb=$((avail_kb / 1024 / 1024))
  if (( avail_gb >= IDEAL_DISK_GB )); then
    ok "disk free: ${avail_gb} GB (>= ${IDEAL_DISK_GB} GB ideal)"
  elif (( avail_gb >= MIN_DISK_GB )); then
    warn "disk free: ${avail_gb} GB (>= ${MIN_DISK_GB} GB min, < ${IDEAL_DISK_GB} GB ideal — consider pulling models one at a time)"
  else
    bad "disk free: ${avail_gb} GB (< ${MIN_DISK_GB} GB min)"
  fi
else
  bad "could not determine free disk"
fi

# --- 6. Python 3.12 venv ----------------------------------------------------
echo "[python]"
if command -v uv >/dev/null 2>&1 || [[ -x "$HOME/.local/bin/uv" ]]; then
  ok "uv available"
else
  warn "uv not found on PATH (needed to manage the 3.12 venv)"
fi
if [[ -x "$VENV_PY" ]]; then
  vpy=$("$VENV_PY" --version 2>&1)
  if [[ "$vpy" == Python\ 3.12* ]]; then
    ok "venv python: $vpy"
  else
    bad "venv python is '$vpy' (plan requires 3.12)"
  fi
else
  bad "no .venv python at $VENV_PY (run: uv venv --python 3.12 .venv)"
fi

# --- 7. Candidate models (H1) ----------------------------------------------
echo "[models]  (required after H1; WARN before)"
for m in "${CANDIDATE_MODELS[@]}"; do
  if ollama list 2>/dev/null | awk '{print $1}' | grep -qxF "$m"; then
    ok "model present: $m"
  else
    if (( STRICT )); then bad "model MISSING: $m"; else warn "model not pulled yet: $m"; fi
  fi
done
if (( STRICT )); then
  if ollama ps 2>/dev/null | grep -qi '100% GPU'; then
    ok "ollama ps shows 100% GPU"
  else
    bad "ollama ps does not show 100% GPU (load a model to verify)"
  fi
else
  info "ollama ps GPU check skipped (re-run with --strict after H1)"
fi

# --- summary ----------------------------------------------------------------
echo
echo "==================================================="
printf 'PASS: %d   FAIL: %d   WARN: %d\n' "$PASS" "$FAIL" "$WARN"
if (( FAIL > 0 )); then
  echo "RESULT: FAIL — fix the FAIL items above."
  exit 1
fi
echo "RESULT: OK — core checks passed."
(( WARN > 0 )) && echo "(WARN items are expected before H1; re-run with --strict after pulling models.)"
exit 0
