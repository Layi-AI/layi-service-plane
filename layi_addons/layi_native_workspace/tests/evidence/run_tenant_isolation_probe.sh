#!/usr/bin/env bash
# Task 47 / blocker B3 — reproducible cross-company tenant-isolation probe runner.
#
# Requires Docker and the locally built Odoo image `layi-m42-qualified-native:configured`
# (Odoo 20 Community; no odoo.tests HTTP runner in the image, so the probe runs
# through `odoo-bin shell`). Creates a DISPOSABLE Postgres on loopback port 5591
# and a DISPOSABLE Odoo database `t47b3_isolation`, runs the probe, then removes
# ONLY its own `m49t34-` containers (its own namespace; the committed probe is
# shimmed in read-only). No product code is modified; no commit/push.
#
# Usage:  bash odoo/layi_addons/layi_native_workspace/tests/evidence/run_tenant_isolation_probe.sh
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../.." && pwd)"
IMAGE="${LAYI_PROBE_IMAGE:-layi-m42-qualified-native:configured}"
PG_PORT="${LAYI_PROBE_PG_PORT:-5591}"
DB_NAME="t47b3_isolation"
ADDONS_DIR="$REPO_ROOT/odoo/layi_addons"
PROBE_DIR="$ADDONS_DIR/layi_native_workspace/tests/evidence"
WORKDIR="$(mktemp -d "$REPO_ROOT/.t47b3-run.XXXXXX")"
SHIM_ADDONS="$WORKDIR/layi_current"

cleanup() {
  docker rm -f m49t34-shell m49t34-init 2>/dev/null || true
  docker rm -f m49t34-pg 2>/dev/null || true
  rm -rf "$WORKDIR"
}
trap cleanup EXIT

# ---- source is already Odoo-20 (`list`) — no rewrite; fail loudly on regression ----
cp -R "$ADDONS_DIR" "$SHIM_ADDONS"
VIEW="$SHIM_ADDONS/layi_native_workspace/views/native_workspace_views.xml"
if grep -q '<tree\|</tree>\|tree,form' "$VIEW" 2>/dev/null; then
  echo "== ERROR: Odoo-20 view tag regression: 'tree' found in $VIEW (must be 'list') ==" >&2
  exit 1
fi

cat > "$WORKDIR/run_probe.py" <<'PY'
import runpy
runpy.run_path("/mnt/layi_current/layi_native_workspace/tests/evidence/tenant_isolation_probe.py",
               init_globals={"env": env, "__name__": "__main__"})
PY

echo "== starting disposable postgres on 127.0.0.1:${PG_PORT} =="
docker rm -f m49t34-pg >/dev/null 2>&1 || true
docker run -d --rm --name m49t34-pg \
  -e POSTGRES_PASSWORD=x -e POSTGRES_USER=t47db -p "${PG_PORT}:5432" \
  postgres:17-alpine >/dev/null
for _ in $(seq 1 30); do
  docker exec m49t34-pg pg_isready -U t47db >/dev/null 2>&1 && break
  sleep 1
done

common_env=(
  -e LAYI_ODOO_ENVIRONMENT=local -e PYTHONPATH=/app -e ODOO_RC=/tmp/odoo.conf
  -e "LAYI_ODOO_DB_NAME=${DB_NAME}"
  -e LAYI_ODOO_POSTGRES_HOST=host.docker.internal -e "LAYI_ODOO_POSTGRES_PORT=${PG_PORT}"
  -e LAYI_ODOO_POSTGRES_USER=t47db -e LAYI_ODOO_POSTGRES_PASSWORD=x
  -e LAYI_ODOO_MASTER_PASSWORD=t47b3master -e LAYI_ODOO_ADDONS=/mnt/layi_current
  -e LAYI_ODOO_LOG_LEVEL=warn -e "LAYI_NATIVE_PROOF_DATABASE=${DB_NAME}"
  --add-host host.docker.internal:host-gateway
)
render='python - <<PY
import sys; sys.path.insert(0, "/usr/local/bin")
from config import render_config; render_config()
PY'

echo "== initialising disposable odoo database ${DB_NAME} =="
docker run --name m49t34-init "${common_env[@]}" \
  -v "$SHIM_ADDONS:/mnt/layi_current:ro" --entrypoint sh "$IMAGE" -euc "
    $render
    /app/odoo-bin -c /tmp/odoo.conf -d ${DB_NAME} \
      -i base,mail,project,calendar,sale,crm,layi_native_workspace,layi_project_workspace,layi_app_tool_action,layi_app_tool_action_separation --without-demo=True --stop-after-init
  " >/dev/null 2>&1

echo "== running B3 tenant-isolation probe =="
docker run --name m49t34-shell "${common_env[@]}" \
  -v "$SHIM_ADDONS:/mnt/layi_current:ro" -v "$WORKDIR:/mnt/t47b3:ro" --entrypoint sh "$IMAGE" -euc "
    $render
    /app/odoo-bin shell -c /tmp/odoo.conf -d ${DB_NAME} --no-http < /mnt/t47b3/run_probe.py
  " 2>&1 | grep -E 'B3 (FIXTURE|ASSERT|RESULT|SUMMARY|PROGRESS|VERDICT)|Traceback|Error|AttributeError|[A-Za-z]+Error' || true

echo "== probe complete; disposable m49t34- containers removed =="
