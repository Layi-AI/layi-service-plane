#!/usr/bin/env python3
"""Install a versioned application manifest once through Odoo's native CLI."""

import json
import os
from pathlib import Path
import subprocess
import sys

import psycopg2

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import render_config as config_renderer

BOOTSTRAP_MARKER = os.environ.get("LAYI_ODOO_BOOTSTRAP_FILE", "/var/lib/odoo/bootstrap.json")
DB = os.environ.get("LAYI_ODOO_DB_NAME", "layi")
ADMIN_PASSWORD = os.environ.get("LAYI_ODOO_ADMIN_PASSWORD", "")

app_list = json.loads(os.environ.get("LAYI_ODOO_MODULES", '["crm"]'))
if not isinstance(app_list, list) or not app_list or any(not isinstance(app, str) for app in app_list):
    raise ValueError("LAYI_ODOO_MODULES must contain a JSON array of module names")
if any(not app for app in app_list):
    raise ValueError("Empty Odoo module name")

config_file = config_renderer()
base_command = ["/app/odoo-bin", "--config", config_file, "-d", DB, "--stop-after-init", "--no-http"]
def native_install(modules):
    command = [*base_command, "-i", modules]
    print("LAYI_ODOO_BOOTSTRAP: install native module selection", modules, flush=True)
    subprocess.run(command, check=True, cwd="/app")

def connect(database):
    connection = psycopg2.connect(
        dbname=database,
        user=os.environ["LAYI_ODOO_POSTGRES_USER"],
        password=os.environ["LAYI_ODOO_POSTGRES_PASSWORD"],
        host=os.environ.get("LAYI_ODOO_POSTGRES_HOST", "layi-service-db"),
        port=os.environ.get("LAYI_ODOO_POSTGRES_PORT", "5432"),
    )
    connection.autocommit = True
    return connection

if os.environ.get("LAYI_ODOO_BOOTSTRAP_ON_START", "false").lower() != "true":
    raise RuntimeError("Refusing module/database mutation: explicitly pass ODOO_BOOTSTRAP_ON_START=true for a reviewed bootstrap operation")

lock_connection = connect("postgres")
with lock_connection:
    lock_connection.autocommit = True
    with lock_connection.cursor() as cursor:
        cursor.execute("SET statement_timeout = '600s'; SELECT pg_advisory_lock(hashtext('layi_odoo_bootstrap_' || %s))", (DB,))
        cursor.fetchone()
        print("LAYI_ODOO_BOOTSTRAP: database initialization lock acquired", flush=True)

if os.path.isfile(BOOTSTRAP_MARKER):
    with open(BOOTSTRAP_MARKER, encoding="utf-8") as stream:
        marker = json.load(stream)
    if marker.get("database") != DB or marker.get("modules") != app_list:
        raise RuntimeError("bootstrap data does not match configured database/app manifest; run a reviewed explicit migration")
    with connect(DB) as existing:
        with existing.cursor() as cursor:
            cursor.execute("SELECT to_regclass('public.ir_module_module') IS NOT NULL")
            initialized = cursor.fetchone()[0]
            if not initialized:
                raise RuntimeError("Persisted bootstrap marker has no initialized application database; review bootstrap atomicity before proceeding")
            cursor.execute("SELECT name FROM ir_module_module WHERE name = ANY(%s) AND state != 'installed'", (app_list,))
            missing = [row[0] for row in cursor.fetchall()]
    if not missing:
        print("LAYI_ODOO_BOOTSTRAP: selected module manifest already verified", flush=True)
        raise SystemExit(0)
    print("LAYI_ODOO_BOOTSTRAP: repairing missing native application modules", missing, flush=True)

with lock_connection.cursor() as cursor:
    cursor.execute("SELECT 1 FROM pg_database WHERE datname = %s", (DB,))
    database_exists = cursor.fetchone() is not None

connection = connect(DB) if database_exists else None
if connection is not None:
    with connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT to_regclass('public.ir_module_module') IS NOT NULL")
            initialized = cursor.fetchone()[0]
else:
    initialized = False
if not initialized:
    native_install("base")
native_install(",".join(app_list))

connection = connect(DB)
with connection:
    with connection.cursor() as cursor:
        if os.environ.get("LAYI_ODOO_ENVIRONMENT", "local") != "local" and ADMIN_PASSWORD:
            raise ValueError("LAYI_ODOO_ADMIN_PASSWORD is local fixture configuration only; configure native Layi SSO for deployed use")
        if ADMIN_PASSWORD:
            if len(ADMIN_PASSWORD) < 16:
                raise ValueError("LAYI_ODOO_ADMIN_PASSWORD must contain at least 16 characters")
            from passlib.context import CryptContext
            password_hash = CryptContext(['pbkdf2_sha512']).hash(ADMIN_PASSWORD)
            cursor.execute("UPDATE res_users SET password = %s WHERE id = 2 AND login = 'admin'", (password_hash,))
        else:
            print("LAYI_ODOO_BOOTSTRAP: existing Odoo admin credentials retained; use Odoo password reset", flush=True)
        cursor.execute("SELECT name FROM ir_module_module WHERE name = ANY(%s) AND state != 'installed'", (app_list,))
        missing = [row[0] for row in cursor.fetchall()]
        if missing:
            raise RuntimeError(f"selected apps are not installed: {', '.join(missing)}")
with open(BOOTSTRAP_MARKER, "w", encoding="utf-8") as marker:
    json.dump({"database": DB, "modules": app_list}, marker)
os.chmod(BOOTSTRAP_MARKER, 0o600)
print("LAYI_ODOO_BOOTSTRAP: selected application manifest committed", flush=True)
