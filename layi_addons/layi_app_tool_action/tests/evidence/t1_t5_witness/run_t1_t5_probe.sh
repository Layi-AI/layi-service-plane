#!/usr/bin/env bash
# Task 49 T1 + T5 — app_tool_action 3-app witness (T1) and auto-extension proof (T5).
#
# Requires Docker and the locally built Odoo image `layi-m42-qualified-native:configured`
# (Odoo 20 Community). Builds a DISPOSABLE addons dir from the working tree, spins a
# DISPOSABLE Postgres on loopback and a DISPOSABLE Odoo database, then runs three
# `odoo-bin shell` phases:
#
#   1. BEFORE  — derive + snapshot the digest while the T5 field is absent.
#   2. INSTALL — `-i` of a metadata-only module: Odoo's OWN installer adds ONE
#                `ir.model.fields` row (res.partner.m49t5_partner_ref). No repo edit.
#   3. AFTER   — re-derive: the field must appear and the digest must change; the
#                T1 witness runs here across three apps.
#
# NOTHING in the repository is edited and no reader code is patched; only Odoo
# metadata changes (proved by hashing the mounted reader file against the
# working-tree file). The runner removes ONLY its own `m49t15-*` containers and
# its scratch dir.
#
# Usage:  bash .m49t15-work/run_t1_t5_probe.sh
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../../.." && pwd)"
IMAGE="${LAYI_PROBE_IMAGE:-layi-m42-qualified-native:configured}"
PG_PORT="${LAYI_PROBE_PG_PORT:-5598}"
DB_NAME="module49_t1_t5"
ADDONS_DIR="$REPO_ROOT/odoo/layi_addons"
SCRATCH_SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORKDIR="$(mktemp -d "$REPO_ROOT/.m49t15-run.XXXXXX")"
SHIM_DIR="$WORKDIR/layi_current"
READER_REL="layi_app_tool_action/models/derivation.py"

cleanup() {
  docker rm -f m49t15-before m49t15-mutate m49t15-after 2>/dev/null || true
  docker rm -f m49t15-pg 2>/dev/null || true
  rm -rf "$WORKDIR"
}
trap cleanup EXIT

# ---- build the disposable addons dir: working-tree addons + the scratch fixtures ----
cp -R "$ADDONS_DIR" "$SHIM_DIR"
cp -R "$SCRATCH_SRC/m49t15-partner-field" "$SHIM_DIR/m49t15_partner_field"
cp -R "$SCRATCH_SRC/m49t15-probe" "$SHIM_DIR/m49t15_probe"
if [ -L "$SHIM_DIR/layi_native_workspace" ] || [ ! -d "$SHIM_DIR/layi_native_workspace" ]; then
  echo "== ERROR: layi_addons shim is incomplete ==" >&2
  exit 1
fi

# ---- pre-run fingerprint of the committed reader (working tree) ----
SRC_READER_HASH="$(shasum -a 256 "$REPO_ROOT/odoo/layi_addons/$READER_REL" | awk '{print $1}')"

wr() { cat > "$WORKDIR/$1" ; }

# ---- phase scripts (odoo-bin shell reads them from stdin with `env` in scope) ----
wr before.py <<'PY'
from odoo.addons.m49t15_probe.models.witness import LayiAppToolActionWitness  # noqa
env['layi.app.tool.action.witness'].before()
PY

wr after.py <<'PY'
from odoo.addons.m49t15_probe.models.witness import LayiAppToolActionWitness  # noqa
env['layi.app.tool.action.witness'].witness()
env['layi.app.tool.action.witness'].after()
PY

echo "== starting disposable postgres on 127.0.0.1:${PG_PORT} =="
docker rm -f m49t15-pg >/dev/null 2>&1 || true
docker run -d --name m49t15-pg \
  -e POSTGRES_PASSWORD=x -e POSTGRES_USER=m49db -p "${PG_PORT}:5432" \
  postgres:17-alpine >/dev/null
for _ in $(seq 1 30); do
  docker exec m49t15-pg pg_isready -U m49db >/dev/null 2>&1 && break
  sleep 1
done

common_env=(
  -e LAYI_ODOO_ENVIRONMENT=local -e PYTHONPATH=/app -e ODOO_RC=/tmp/odoo.conf
  -e "LAYI_ODOO_DB_NAME=${DB_NAME}"
  -e LAYI_ODOO_POSTGRES_HOST=host.docker.internal -e "LAYI_ODOO_POSTGRES_PORT=${PG_PORT}"
  -e LAYI_ODOO_POSTGRES_USER=m49db -e LAYI_ODOO_POSTGRES_PASSWORD=x
  -e LAYI_ODOO_MASTER_PASSWORD=m49t15master -e LAYI_ODOO_ADDONS=/mnt/layi_current
  -e LAYI_ODOO_LOG_LEVEL=warn
  -e "LAYI_TOOL_ACTION_T5_SNAPSHOT=/mnt/m49t15/t5_before.json"
  --add-host host.docker.internal:host-gateway
)
render='python - <<PY
import sys; sys.path.insert(0, "/usr/local/bin")
from config import render_config; render_config()
PY'

INIT_MODULES="base,mail,project,calendar,sale,crm,layi_native_workspace,layi_service_operation_registry,layi_app_tool_action,m49t15_probe"

echo "== phase 0: initialising disposable odoo database ${DB_NAME} (field absent) =="
docker run --rm --name m49t15-mutate "${common_env[@]}" \
  -v "$SHIM_DIR:/mnt/layi_current:ro" --entrypoint sh "$IMAGE" -euc "
    $render
    /app/odoo-bin -c /tmp/odoo.conf -d ${DB_NAME} -i ${INIT_MODULES} \
      --without-demo=True --stop-after-init
  " > "$WORKDIR/init.log" 2>&1 || { tail -80 "$WORKDIR/init.log"; exit 1; }

echo "== phase 1 (T5 BEFORE): derive while field absent =="
docker run --rm --name m49t15-before "${common_env[@]}" \
  -e LAYI_TOOL_ACTION_MODE=before \
  -v "$SHIM_DIR:/mnt/layi_current:ro" -v "$WORKDIR:/mnt/m49t15" --entrypoint sh "$IMAGE" -euc "
    $render
    /app/odoo-bin shell -c /tmp/odoo.conf -d ${DB_NAME} --no-http < /mnt/m49t15/before.py
  " > "$WORKDIR/before.log" 2>&1 || true
grep -E '^T5 (BEFORE|ASSERT|SUMMARY)' "$WORKDIR/before.log" || tail -40 "$WORKDIR/before.log"

echo "== phase 2 (T5 MUTATION): install metadata-only field module (NO repo edit) =="
docker run --rm --name m49t15-mutate "${common_env[@]}" \
  -v "$SHIM_DIR:/mnt/layi_current:ro" --entrypoint sh "$IMAGE" -euc "
    $render
    /app/odoo-bin -c /tmp/odoo.conf -d ${DB_NAME} -i m49t15_partner_field \
      --without-demo=True --stop-after-init
  " > "$WORKDIR/mutate.log" 2>&1 || { tail -80 "$WORKDIR/mutate.log"; exit 1; }

echo "== phase 3 (T1 + T5 AFTER): witness across 3 apps + field-appears proof =="
docker run --rm --name m49t15-after "${common_env[@]}" \
  -e LAYI_TOOL_ACTION_MODE=after \
  -v "$SHIM_DIR:/mnt/layi_current:ro" -v "$WORKDIR:/mnt/m49t15" --entrypoint sh "$IMAGE" -euc "
    $render
    /app/odoo-bin shell -c /tmp/odoo.conf -d ${DB_NAME} --no-http < /mnt/m49t15/after.py
  " > "$WORKDIR/after.log" 2>&1 || true
grep -E '^T1 |^T5 ' "$WORKDIR/after.log" || tail -60 "$WORKDIR/after.log"

# ---- proof: reader file byte-identical (no repo source edited) ----
echo "== proof: reader file unchanged (container blob hash vs working tree) =="
READER_HASH_IN_CONTAINER="$(docker run --rm --name m49t15-after "${common_env[@]}" \
  -v "$SHIM_DIR:/mnt/layi_current:ro" --entrypoint sh "$IMAGE" -euc \
  "sha256sum /mnt/layi_current/${READER_REL} | awk '{print \$1}'")"
echo "T5 ASSERT reader_source_byte_identical SRC=${SRC_READER_HASH} CONTAINER=${READER_HASH_IN_CONTAINER}"

echo "== proof: the field metadata row was added by Odoo's own installer =="
docker run --rm --name m49t15-after "${common_env[@]}" \
  -v "$SHIM_DIR:/mnt/layi_current:ro" --entrypoint sh "$IMAGE" -euc "
    $render
    /app/odoo-bin shell -c /tmp/odoo.conf -d ${DB_NAME} --no-http <<'PY'
field = env['ir.model.fields'].sudo().search([('model','=','res.partner'),('name','=','m49t5_partner_ref')])
print('T5 METADATA ir.model.fields row:', bool(field), '| field_description=', field.field_description, '| ttype=', field.ttype)
print('T5 METADATA installed module:', env['ir.module.module'].sudo().search([('name','=','m49t15_partner_field')]).state)
PY
  " 2>&1 | grep -E 'T5 METADATA' || true

# ---- assertions ----
ok=1
grep -q 'T1 ASSERT identical_shape PASS' "$WORKDIR/after.log" || ok=0
grep -q 'T1 ASSERT three_apps FAIL' "$WORKDIR/after.log" && ok=0
grep -q 'T1 ASSERT authority_naming PASS' "$WORKDIR/after.log" || ok=0
grep -q 'T1 ASSERT declared_verb_per_app PASS' "$WORKDIR/after.log" || ok=0
grep -q 'T1 ASSERT apps_differ PASS' "$WORKDIR/after.log" || ok=0
grep -q 'T5 ASSERT absent_then_present PASS' "$WORKDIR/after.log" || ok=0
grep -q 'T5 ASSERT digest_changed PASS' "$WORKDIR/after.log" || ok=0
grep -q 'T5 ASSERT revisionDigest_changed PASS' "$WORKDIR/after.log" || ok=0
grep -q 'T5 ASSERT derived_arg_verbatim PASS' "$WORKDIR/after.log" || ok=0
grep -q 'T5 BEFORE field=m49t5_partner_ref' "$WORKDIR/before.log" || ok=0
grep -q 'present=False' "$WORKDIR/before.log" || ok=0
[ "$READER_HASH_IN_CONTAINER" = "$SRC_READER_HASH" ] || ok=0

# ---- capture evidence logs (run-scoped, beside the runner) ----
cp "$WORKDIR/before.log" "$SCRATCH_SRC/last_run_before.log"
cp "$WORKDIR/after.log" "$SCRATCH_SRC/last_run_after.log"

if [ "$ok" -ne 1 ]; then
  echo "T1/T5 PROBE RESULT: FAIL"
  exit 1
fi
echo "T1/T5 PROBE RESULT: WITNESS HOLDS (T1 3-app identical shape + T5 auto-extension, reader source byte-identical)"
