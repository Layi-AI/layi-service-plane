#!/usr/bin/env bash
# Task 48 S0 — record-event subscription registry shell-driver probe runner.
#
# Requires Docker and the locally built Odoo image `layi-m42-qualified-native:configured`
# (Odoo 20 Community; no odoo.tests runner in the image, so the probe runs
# through `odoo-bin shell`). Creates a DISPOSABLE Postgres on loopback port 5595
# and a DISPOSABLE Odoo database `module48_record_subs`, runs the probe, then
# removes ONLY its own `m48s0-` containers. No product code is modified; no commit/push.
#
# Usage:  bash odoo/layi_addons/layi_native_workspace/tests/evidence/run_record_subscription_probe.sh
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../.." && pwd)"
IMAGE="${LAYI_PROBE_IMAGE:-layi-m42-qualified-native:configured}"
PG_PORT="${LAYI_PROBE_PG_PORT:-5595}"
DB_NAME="module48_record_subs"
ADDONS_DIR="$REPO_ROOT/odoo/layi_addons"
WORKDIR="$(mktemp -d "$REPO_ROOT/.m48s0-run.XXXXXX")"
SHIM_DIR="$WORKDIR/addons"

cleanup() {
  docker rm -f m48s0-shell m48s0-init 2>/dev/null || true
  docker rm -f m48s0-pg 2>/dev/null || true
  rm -rf "$WORKDIR"
}
trap cleanup EXIT

# ---- source is already Odoo-20 (`list`) — no rewrite needed; fail loudly if it regresses ----
cp -R "$ADDONS_DIR" "$SHIM_DIR"
VIEW="$SHIM_DIR/layi_native_workspace/views/native_workspace_views.xml"
if grep -q '<tree\|</tree>\|tree,form' "$VIEW" 2>/dev/null; then
  echo "== ERROR: Odoo-20 view tag regression: 'tree' found in $VIEW (must be 'list') ==" >&2
  exit 1
fi

cat > "$WORKDIR/run_probe.py" <<'PY'
import runpy
runpy.run_path("/mnt/layi_current/layi_native_workspace/tests/evidence/record_subscription_probe.py",
               init_globals={"env": env, "__name__": "__main__"})
PY

echo "== starting disposable postgres on 127.0.0.1:${PG_PORT} =="
docker rm -f m48s0-pg >/dev/null 2>&1 || true
docker run -d --name m48s0-pg \
  -e POSTGRES_PASSWORD=x -e POSTGRES_USER=m48db -p "${PG_PORT}:5432" \
  postgres:17-alpine >/dev/null
for _ in $(seq 1 30); do
  docker exec m48s0-pg pg_isready -U m48db >/dev/null 2>&1 && break
  sleep 1
done

common_env=(
  -e LAYI_ODOO_ENVIRONMENT=local -e PYTHONPATH=/app -e ODOO_RC=/tmp/odoo.conf
  -e "LAYI_ODOO_DB_NAME=${DB_NAME}"
  -e LAYI_ODOO_POSTGRES_HOST=host.docker.internal -e "LAYI_ODOO_POSTGRES_PORT=${PG_PORT}"
  -e LAYI_ODOO_POSTGRES_USER=m48db -e LAYI_ODOO_POSTGRES_PASSWORD=x
  -e LAYI_ODOO_MASTER_PASSWORD=m48s0master -e LAYI_ODOO_ADDONS=/mnt/layi_current
  -e LAYI_ODOO_LOG_LEVEL=warn -e "LAYI_NATIVE_PROOF_DATABASE=${DB_NAME}"
  --add-host host.docker.internal:host-gateway
)
render='python - <<PY
import sys; sys.path.insert(0, "/usr/local/bin")
from config import render_config; render_config()
PY'

echo "== initialising disposable odoo database ${DB_NAME} =="
docker run --name m48s0-init "${common_env[@]}" \
  -v "$SHIM_DIR:/mnt/layi_current:ro" --entrypoint sh "$IMAGE" -euc "
    $render
    /app/odoo-bin -c /tmp/odoo.conf -d ${DB_NAME} \
      -i base,mail,project,layi_native_workspace,layi_project_workspace --without-demo=True --stop-after-init
  " > "$WORKDIR/init.log" 2>&1 || { tail -40 "$WORKDIR/init.log"; exit 1; }

echo "== running S0 record-event subscription probe =="
set +e
docker run --name m48s0-shell "${common_env[@]}" \
  -v "$SHIM_DIR:/mnt/layi_current:ro" -v "$WORKDIR:/mnt/m48s0:ro" --entrypoint sh "$IMAGE" -euc "
    $render
    /app/odoo-bin shell -c /tmp/odoo.conf -d ${DB_NAME} --no-http < /mnt/m48s0/run_probe.py
  " > "$WORKDIR/probe.log" 2>&1
shell_exit=$?
set -e
grep -E 'S0 (FIXTURE|ASSERT|SUMMARY|VERDICT)|^Traceback|Error:' "$WORKDIR/probe.log" || tail -50 "$WORKDIR/probe.log"
echo "S0_PROBE_SHELL_EXIT=${shell_exit}"

if [ "$shell_exit" -ne 0 ] || ! grep -q 'S0 VERDICT REGISTRY ATTACH MODEL HOLDS' "$WORKDIR/probe.log"; then
  echo "S0 PROBE RESULT: FAIL"
  exit 1
fi
echo "S0 PROBE RESULT: REGISTRY ATTACH MODEL HOLDS (exit 0)"
