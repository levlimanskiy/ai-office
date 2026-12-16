#!/usr/bin/env bash
# smoke_test.sh (PLAN.md §9, P9 acceptance).
#
# Hits a RUNNING api service and verifies:
#   /health  -> 200
#   /version -> 200, release_id present
#   /predict -> 200, valid shape; golden department check (real backend only)
#
# Usage:
#   BASE_URL=http://127.0.0.1:8000 bash scripts/smoke_test.sh
#
# The golden /predict department check is enforced only when the service runs
# with the real Ollama backend (llm_backend=ollama). With LLM_BACKEND=fake the
# service returns a schema-valid but unrouted result, so the department check
# is skipped (health + version + predict-shape are still verified).
set -euo pipefail

BASE_URL="${BASE_URL:-http://127.0.0.1:8000}"
EXPECTED_DEPARTMENT="accounting"   # golden doc ev-001 (invoice)

fail() { echo "FAIL: $*" >&2; exit 1; }
pass() { echo "PASS: $*"; }
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT

# 1. /health -> 200
code=$(curl -s -o "$tmp/health.json" -w '%{http_code}' "$BASE_URL/health")
[ "$code" = "200" ] || fail "/health -> $code (want 200)"
pass "/health -> 200"

# 2. /version -> 200, release_id present
code=$(curl -s -o "$tmp/version.json" -w '%{http_code}' "$BASE_URL/version")
[ "$code" = "200" ] || fail "/version -> $code (want 200)"
read -r release_id backend <<<"$(python3 -c "import json;d=json.load(open('$tmp/version.json'));print(d['release_id'],d.get('llm_backend','?'))")"
[ -n "$release_id" ] || fail "/version has no release_id"
pass "/version -> 200 (release_id=$release_id, llm_backend=$backend)"

# 3. /predict (golden doc ev-001) -> 200, valid shape
python3 - "$BASE_URL" "$tmp/predict.json" <<'PY'
import json, sys, urllib.request
base, out = sys.argv[1], sys.argv[2]
text = ("Счёт на оплату № СЧ-188 от 03.11.2026\n"
        "Поставщик: ООО «Полюс Медиа», ИНН 7455401425\n"
        "Покупатель: ООО «Меридиан Софт», ИНН 9807315855\n"
        "Оплата за поставку офисной мебели и расходных материалов.\n"
        "Итого к оплате: 73000,00 руб.\n"
        "Срок оплаты: до 17.11.2026.\n"
        "Генеральный директор / Иванов А.П.")
req = urllib.request.Request(
    base + "/predict",
    data=json.dumps({"text": text}).encode(),
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(req, timeout=180) as r:
    open(out, "w").write(r.read().decode())
PY
dept=$(python3 -c "import json;print(json.load(open('$tmp/predict.json'))['department'])")
echo "  /predict -> department=$dept"
if [ "$backend" = "ollama" ]; then
  [ "$dept" = "$EXPECTED_DEPARTMENT" ] || fail "/predict department=$dept (want $EXPECTED_DEPARTMENT)"
  pass "/predict -> department=$dept (golden, real backend)"
else
  echo "  (llm_backend=$backend: golden department check skipped — fake backend does not route)"
  pass "/predict -> 200, valid shape (fake backend)"
fi

echo "SMOKE OK"
