#!/usr/bin/env bash
# Task 48 / S1 — reproducible `record.changed` PRODUCER probe runner (ADR-026 D1/D3/D5).
#
# Requires Docker and the locally built Odoo image `layi-m42-qualified-native:configured`
# (Odoo 20 Community; the image strips `odoo.tests`, so the probe runs through
# `odoo-bin shell`). Creates a DISPOSABLE Postgres on loopback port 5594 and a
# DISPOSABLE Odoo database `t48s1_records`, installs the S0 registry + S1 producer
# (with `project` for a real record model), runs the probe, then removes ONLY its
# own `t48s1-` containers. No product code is modified; no commit/push.
#
# Usage:  bash odoo/layi_addons/layi_native_workspace/tests/evidence/run_record_event_probe.sh
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../.." && pwd)"
IMAGE="${LAYI_PROBE_IMAGE:-layi-m42-qualified-native:configured}"
PG_PORT="${LAYI_RECORD_PG_PORT:-5594}"
DB_NAME="t48s1_records"
ADDONS_DIR="$REPO_ROOT/odoo/layi_addons"
WORKDIR="$(mktemp -d "$REPO_ROOT/.t48s1-run.XXXXXX")"

cleanup() {
  docker rm -f t48s1-shell t48s1-init t48s1-load 2>/dev/null || true
  docker rm -f t48s1-pg 2>/dev/null || true
  rm -rf "$WORKDIR"
}
trap cleanup EXIT

cat > "$WORKDIR/run_probe.py" <<'PY'
import runpy
_ns = runpy.run_path("/mnt/layi_current/layi_native_workspace/tests/evidence/record_event_probe.py",
                     init_globals={"env": env, "__name__": "__main__"})
_ns["shot"](env)
PY

echo "== starting disposable postgres on 127.0.0.1:${PG_PORT} =="
docker rm -f t48s1-pg >/dev/null 2>&1 || true
docker run -d --rm --name t48s1-pg \
  -e POSTGRES_PASSWORD=x -e POSTGRES_USER=t48db -p "${PG_PORT}:5432" \
  postgres:17-alpine >/dev/null
for _ in $(seq 1 30); do
  docker exec t48s1-pg pg_isready -U t48db >/dev/null 2>&1 && break
  sleep 1
done

common_env=(
  -e LAYI_ODOO_ENVIRONMENT=local -e PYTHONPATH=/app -e ODOO_RC=/tmp/odoo.conf
  -e "LAYI_ODOO_DB_NAME=${DB_NAME}"
  -e LAYI_ODOO_POSTGRES_HOST=host.docker.internal -e "LAYI_ODOO_POSTGRES_PORT=${PG_PORT}"
  -e LAYI_ODOO_POSTGRES_USER=t48db -e LAYI_ODOO_POSTGRES_PASSWORD=x
  -e LAYI_ODOO_MASTER_PASSWORD=t48s1master -e LAYI_ODOO_ADDONS=/mnt/layi_current
  -e LAYI_ODOO_LOG_LEVEL=warn -e "LAYI_NATIVE_PROOF_DATABASE=${DB_NAME}"
  --add-host host.docker.internal:host-gateway
)
render='python - <<PY
import sys; sys.path.insert(0, "/usr/local/bin")
from config import render_config; render_config()
PY'

echo "== initialising disposable odoo database ${DB_NAME} =="
docker run --name t48s1-init "${common_env[@]}" \
  -v "$ADDONS_DIR:/mnt/layi_current:ro" --entrypoint sh "$IMAGE" -euc "
    $render
    /app/odoo-bin -c /tmp/odoo.conf -d ${DB_NAME} \
      -i base,mail,project --without-demo=True --stop-after-init
  " >/dev/null 2>&1

echo "== installing the S0 registry + S1 producer =="
docker run --name t48s1-load "${common_env[@]}" \
  -v "$ADDONS_DIR:/mnt/layi_current:ro" --entrypoint sh "$IMAGE" -euc "
    $render
    /app/odoo-bin -c /tmp/odoo.conf -d ${DB_NAME} \
      -i base,mail,project,crm,layi_service_operation_registry,layi_crm_scope,layi_workspace_auth,layi_native_workspace,layi_project_workspace --without-demo=True --stop-after-init
  " > "$WORKDIR/load.log" 2>&1 || true

echo "== running S1 record.changed producer probe =="
set +e
docker run --name t48s1-shell "${common_env[@]}" \
  -v "$ADDONS_DIR:/mnt/layi_current:ro" -v "$WORKDIR:/mnt/t48s1:ro" --entrypoint sh "$IMAGE" -euc "
    $render
    /app/odoo-bin shell -c /tmp/odoo.conf -d ${DB_NAME} --no-http < /mnt/t48s1/run_probe.py
  " > "$WORKDIR/probe.log" 2>&1
shell_exit=$?
set -e
grep -E 'REC46 (ASSERT|SUMMARY|FIXTURE)|^Traceback|^[A-Za-z.]*Error:' "$WORKDIR/probe.log" || true
echo "PROBE_SHELL_EXIT=${shell_exit}"
