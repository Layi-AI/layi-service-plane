#!/usr/bin/env bash
# Task 47 / blocker B3-fix — Module-45 committed native sub-cycle regression runner.
#
# Re-runs the Module 45 committed shell proof after the B3 company-fence fix so
# the fix is proven not to regress the native read/write/delivery sub-cycle. The
# proof itself lives in tests/evidence/committed_harness.py (Task 47 artifact).
#
# Requires Docker and the locally built Odoo image `layi-m42-qualified-native:configured`.
# Creates a DISPOSABLE Postgres on loopback port 5592 and a DISPOSABLE Odoo
# database `module45_native_http_t47b3fix`, runs the harness, then removes ONLY
# its own `t47b3fix-` containers. No product code is modified here.
#
# Usage:  bash odoo/layi_addons/layi_native_workspace/tests/evidence/run_committed_harness_regression.sh
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../.." && pwd)"
IMAGE="${LAYI_PROBE_IMAGE:-layi-m42-qualified-native:configured}"
PG_PORT="${LAYI_HARNESS_PG_PORT:-5592}"
DB_NAME="module45_native_http_t47b3fix"
ADDONS_DIR="$REPO_ROOT/odoo/layi_addons"
WORKDIR="$(mktemp -d "$REPO_ROOT/.t47b3fix-run.XXXXXX")"

cleanup() {
  docker rm -f t47b3fix-shell t47b3fix-init 2>/dev/null || true
  docker rm -f t47b3fix-pg 2>/dev/null || true
  rm -rf "$WORKDIR"
}
trap cleanup EXIT

cat > "$WORKDIR/run_harness.py" <<'PY'
import runpy
_ns = runpy.run_path("/mnt/layi_current/layi_native_workspace/tests/evidence/committed_harness.py",
                     init_globals={"env": env, "__name__": "__main__"})
_ns["shot"](env)
PY

echo "== starting disposable postgres on 127.0.0.1:${PG_PORT} =="
docker rm -f t47b3fix-pg >/dev/null 2>&1 || true
docker run -d --rm --name t47b3fix-pg \
  -e POSTGRES_PASSWORD=x -e POSTGRES_USER=t47db -p "${PG_PORT}:5432" \
  postgres:17-alpine >/dev/null
for _ in $(seq 1 30); do
  docker exec t47b3fix-pg pg_isready -U t47db >/dev/null 2>&1 && break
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
docker run --name t47b3fix-init "${common_env[@]}" \
  -v "$ADDONS_DIR:/mnt/layi_current:ro" --entrypoint sh "$IMAGE" -euc "
    $render
    /app/odoo-bin -c /tmp/odoo.conf -d ${DB_NAME} \
      -i base,mail,project,layi_native_workspace,layi_project_workspace --without-demo=True --stop-after-init
  " >/dev/null 2>&1

echo "== running Module-45 committed proof =="
set +e
docker run --name t47b3fix-shell "${common_env[@]}" \
  -v "$ADDONS_DIR:/mnt/layi_current:ro" -v "$WORKDIR:/mnt/t47b3fix:ro" --entrypoint sh "$IMAGE" -euc "
    $render
    /app/odoo-bin shell -c /tmp/odoo.conf -d ${DB_NAME} --no-http < /mnt/t47b3fix/run_harness.py
  " > "$WORKDIR/harness.log" 2>&1
shell_exit=$?
set -e
grep -E 'MODULE45_COMMITTED_PROOF_JSON|^Traceback|^[A-Za-z.]*Error:' "$WORKDIR/harness.log" || true
echo "HARNESS_SHELL_EXIT=${shell_exit}"

echo "== harness complete; disposable t47b3fix- containers removed =="
if [ "$shell_exit" -ne 0 ]; then
  echo "HARNESS RESULT: FAIL (shell exit ${shell_exit})"
  exit "$shell_exit"
fi
echo "HARNESS RESULT: MODULE45_COMMITTED_PROOF_JSON emitted, exit 0"
