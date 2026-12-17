#!/usr/bin/env bash
# Task 49 T0 — app_tool_action metadata-reader shell-driver probe runner.
#
# Requires Docker and the locally built Odoo image `layi-m42-qualified-native:configured`
# (Odoo 20 Community; no odoo.tests runner in the image, so the probe runs through
# `odoo-bin shell`). Creates a DISPOSABLE Postgres on loopback port 5596 and a
# DISPOSABLE Odoo database `module49_app_tool_action`, runs the probe, then removes
# ONLY its own `m49t0-` containers. No product code is modified; no commit/push.
#
# The addons directory is shimmed so the committed module + probe are exactly the
# working-tree source, not whatever the prebuilt image happens to contain.
#
# Usage:  bash odoo/layi_addons/layi_app_tool_action/tests/evidence/run_app_tool_action_probe.sh
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../.." && pwd)"
IMAGE="${LAYI_PROBE_IMAGE:-layi-m42-qualified-native:configured}"
PG_PORT="${LAYI_PROBE_PG_PORT:-5596}"
DB_NAME="module49_app_tool_action"
ADDONS_DIR="$REPO_ROOT/odoo/layi_addons"
WORKDIR="$(mktemp -d "$REPO_ROOT/.m49t0-run.XXXXXX")"
SHIM_DIR="$WORKDIR/addons"

cleanup() {
  docker rm -f m49t0-shell m49t0-init 2>/dev/null || true
  docker rm -f m49t0-pg 2>/dev/null || true
  rm -rf "$WORKDIR"
}
trap cleanup EXIT

cp -R "$ADDONS_DIR" "$SHIM_DIR"
# The image's /app/layi_addons is a symlink into the imported source; drop the
# read-only copy's duplicate so the shim is the sole layi_addons provider.
if [ -L "$SHIM_DIR/layi_native_workspace" ] || [ ! -d "$SHIM_DIR/layi_native_workspace" ]; then
  echo "== ERROR: layi_addons shim is incomplete ==" >&2
  exit 1
fi

cat > "$WORKDIR/probe.py" <<'PY'
# ``odoo-bin shell`` reads this from stdin with ``env`` in scope.
import runpy
runpy.run_path(
    "/mnt/layi_current/layi_app_tool_action/tests/evidence/app_tool_action_probe.py",
    init_globals={"env": env},
)
PY

echo "== starting disposable postgres on 127.0.0.1:${PG_PORT} =="
docker rm -f m49t0-pg >/dev/null 2>&1 || true
docker run -d --name m49t0-pg \
  -e POSTGRES_PASSWORD=x -e POSTGRES_USER=m49db -p "${PG_PORT}:5432" \
  postgres:17-alpine >/dev/null
for _ in $(seq 1 30); do
  docker exec m49t0-pg pg_isready -U m49db >/dev/null 2>&1 && break
  sleep 1
done

common_env=(
  -e LAYI_ODOO_ENVIRONMENT=local -e PYTHONPATH=/app -e ODOO_RC=/tmp/odoo.conf
  -e "LAYI_ODOO_DB_NAME=${DB_NAME}"
  -e LAYI_ODOO_POSTGRES_HOST=host.docker.internal -e "LAYI_ODOO_POSTGRES_PORT=${PG_PORT}"
  -e LAYI_ODOO_POSTGRES_USER=m49db -e LAYI_ODOO_POSTGRES_PASSWORD=x
  -e LAYI_ODOO_MASTER_PASSWORD=m49t0master -e LAYI_ODOO_ADDONS=/mnt/layi_current
  -e LAYI_ODOO_LOG_LEVEL=warn -e "LAYI_TOOL_ACTION_PROOF_DATABASE=${DB_NAME}"
  --add-host host.docker.internal:host-gateway
)
render='python - <<PY
import sys; sys.path.insert(0, "/usr/local/bin")
from config import render_config; render_config()
PY'

echo "== initialising disposable odoo database ${DB_NAME} =="
docker run --rm --name m49t0-init "${common_env[@]}" \
  -v "$SHIM_DIR:/mnt/layi_current:ro" --entrypoint sh "$IMAGE" -euc "
    $render
    /app/odoo-bin -c /tmp/odoo.conf -d ${DB_NAME} \
      -i base,mail,project,calendar,sale,crm,layi_native_workspace,layi_service_operation_registry,layi_app_tool_action \
      --without-demo=True --stop-after-init
  " > "$WORKDIR/init.log" 2>&1 || { tail -60 "$WORKDIR/init.log"; exit 1; }

echo "== running T0 app_tool_action metadata-reader probe =="
set +e
docker run --rm --name m49t0-shell "${common_env[@]}" \
  -v "$SHIM_DIR:/mnt/layi_current:ro" -v "$WORKDIR:/mnt/m49t0:ro" --entrypoint sh "$IMAGE" -euc "
    $render
    /app/odoo-bin shell -c /tmp/odoo.conf -d ${DB_NAME} --no-http < /mnt/m49t0/probe.py
  " > "$WORKDIR/probe.log" 2>&1
shell_exit=$?
set -e
grep -E 'T0 (FIXTURE|ASSERT|CACHE_KEY|SUMMARY|VERDICT)|^Traceback|Error:' "$WORKDIR/probe.log" || tail -60 "$WORKDIR/probe.log"
echo "T0_PROBE_SHELL_EXIT=${shell_exit}"

if [ "$shell_exit" -ne 0 ] || ! grep -q 'T0 VERDICT METADATA READER HOLDS' "$WORKDIR/probe.log"; then
  echo "T0 PROBE RESULT: FAIL"
  exit 1
fi
echo "T0 PROBE RESULT: METADATA READER HOLDS (exit 0)"
