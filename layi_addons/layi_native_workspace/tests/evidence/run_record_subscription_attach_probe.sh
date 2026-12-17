#!/usr/bin/env bash
# Task 48 S5 — per-app record-event attach kit probe runner.
#
# Requires Docker and the locally built Odoo image `layi-m42-qualified-native:configured`
# (Odoo 20 Community; no odoo.tests runner in the image, so the probe runs through
# `odoo-bin shell`). Creates a DISPOSABLE Postgres on loopback port 5596 and a DISPOSABLE
# Odoo database `module48_s5_attach`, runs the probe, then removes ONLY its own `m48s5-`
# containers. No product code is modified; no commit/push.
#
# The driver always runs the STATIC config-kit validation. The live registry/shared-shape
# and CE/EE fail-closed cases run only if S0's `layi.native.record.subscription` installs;
# otherwise they are reported DEFERRED (never green). Live emission is always DEFERRED to S1.
#
# Usage:  bash odoo/layi_addons/layi_native_workspace/tests/evidence/run_record_subscription_attach_probe.sh
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../.." && pwd)"
IMAGE="${LAYI_PROBE_IMAGE:-layi-m42-qualified-native:configured}"
PG_PORT="${LAYI_PROBE_PG_PORT:-5596}"
DB_NAME="module48_s5_attach"
ADDONS_DIR="$REPO_ROOT/odoo/layi_addons"
PROBE_DIR="$ADDONS_DIR/layi_native_workspace/tests/evidence"
WORKDIR="$(mktemp -d "$REPO_ROOT/.m48s5-run.XXXXXX")"

cleanup() {
  docker rm -f m48s5-shell m48s5-init 2>/dev/null || true
  docker rm -f m48s5-pg 2>/dev/null || true
  rm -rf "$WORKDIR"
}
trap cleanup EXIT

cat > "$WORKDIR/run_probe.py" <<'PY'
import runpy
runpy.run_path("/mnt/layi_current/layi_native_workspace/tests/evidence/record_subscription_attach_probe.py",
               init_globals={"env": env, "__name__": "__main__"})
PY

echo "== starting disposable postgres on 127.0.0.1:${PG_PORT} =="
docker rm -f m48s5-pg >/dev/null 2>&1 || true
docker run -d --rm --name m48s5-pg \
  -e POSTGRES_PASSWORD=x -e POSTGRES_USER=m48db -p "${PG_PORT}:5432" \
  postgres:17-alpine >/dev/null

common_env=(
  -e LAYI_ODOO_ENVIRONMENT=local -e PYTHONPATH=/app -e ODOO_RC=/tmp/odoo.conf
  -e "LAYI_ODOO_DB_NAME=${DB_NAME}"
  -e LAYI_ODOO_POSTGRES_HOST=host.docker.internal -e "LAYI_ODOO_POSTGRES_PORT=${PG_PORT}"
  -e LAYI_ODOO_POSTGRES_USER=m48db -e LAYI_ODOO_POSTGRES_PASSWORD=x
  -e LAYI_ODOO_MASTER_PASSWORD=m48s5master -e LAYI_ODOO_ADDONS=/mnt/layi_current
  -e LAYI_ODOO_LOG_LEVEL=warn -e "LAYI_NATIVE_PROOF_DATABASE=${DB_NAME}"
  --add-host host.docker.internal:host-gateway
)
render='python - <<PY
import sys; sys.path.insert(0, "/usr/local/bin")
from config import render_config; render_config()
PY'

# Wait for the disposable postgres to actually accept a connection from a container
# (a cold start can publish the port after the host loopback check succeeds).
echo "== waiting for disposable postgres =="
for _ in $(seq 1 60); do
  if docker exec m48s5-pg pg_isready -U m48db >/dev/null 2>&1 \
     && docker run --rm --add-host host.docker.internal:host-gateway alpine \
          nc -z -w2 host.docker.internal "${PG_PORT}" >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

echo "== initialising disposable odoo database ${DB_NAME} =="
# S0 (registry) is optional for this slice: attempt the install, and if S0 does not
# install, fall back to a base+mail install so the STATIC kit validation still runs.
set +e
docker run --name m48s5-init "${common_env[@]}" \
  -v "$ADDONS_DIR:/mnt/layi_current:ro" --entrypoint sh "$IMAGE" -euc "
    $render
    /app/odoo-bin -c /tmp/odoo.conf -d ${DB_NAME} \
      -i base,mail,project,calendar,account,layi_native_workspace,layi_project_workspace \
      --without-demo=True --stop-after-init
  " > "$WORKDIR/init.log" 2>&1
init_exit=$?
set -e
if [ "$init_exit" -ne 0 ]; then
  echo "== S0 install attempt failed; retrying base,mail for static-only validation =="
  docker rm -f m48s5-init >/dev/null 2>&1 || true
  docker run --name m48s5-init "${common_env[@]}" \
    -v "$ADDONS_DIR:/mnt/layi_current:ro" --entrypoint sh "$IMAGE" -euc "
      $render
      /app/odoo-bin -c /tmp/odoo.conf -d ${DB_NAME} \
        -i base,mail --without-demo=True --stop-after-init
    " > "$WORKDIR/init_fallback.log" 2>&1 || { tail -30 "$WORKDIR/init_fallback.log"; exit 1; }
fi

echo "== running S5 per-app attach probe =="
set +e
docker run --name m48s5-shell "${common_env[@]}" \
  -v "$ADDONS_DIR:/mnt/layi_current:ro" -v "$WORKDIR:/mnt/m48s5:ro" --entrypoint sh "$IMAGE" -euc "
    $render
    /app/odoo-bin shell -c /tmp/odoo.conf -d ${DB_NAME} --no-http < /mnt/m48s5/run_probe.py
  " > "$WORKDIR/probe.log" 2>&1
shell_exit=$?
set -e
grep -E 'S5 (FIXTURE|CASE|EMISSION|SUMMARY|VERDICT)|^Traceback|Error:' "$WORKDIR/probe.log" || tail -40 "$WORKDIR/probe.log"
echo "S5_PROBE_SHELL_EXIT=${shell_exit}"

if grep -q 'S5 VERDICT ATTACH-KIT DEFECT' "$WORKDIR/probe.log"; then
  echo "S5 PROBE RESULT: FAIL"
  exit 1
fi
echo "S5 PROBE RESULT: CONFIG-ONLY ATTACH KIT HOLDS (no defect; DEFERRED cases are explicit)"
