#!/usr/bin/env python3
"""Render service-local configuration and run optional selective Bootstrap before serving."""

import os


def render_config():
  config = (
    "[options]\n"
    f"addons_path = {os.environ.get('LAYI_ODOO_ADDONS', '/mnt/extra-addons') + ','}/app/addons,/app/odoo/addons\n"
    f"admin_passwd = {os.environ.get('LAYI_ODOO_MASTER_PASSWORD', 'not-configured')}\n"
    f"db_host = {os.environ.get('LAYI_ODOO_POSTGRES_HOST', 'layi-service-db')}\n"
    f"db_port = {os.environ.get('LAYI_ODOO_POSTGRES_PORT', '5432')}\n"
    f"db_user = {os.environ['LAYI_ODOO_POSTGRES_USER']}\n"
    f"db_password = {os.environ['LAYI_ODOO_POSTGRES_PASSWORD']}\n"
    f"dbfilter = {os.environ.get('LAYI_ODOO_DB_NAME', 'layi')}\n"
    "list_db = False\n"
    "without_demo = True\n"
    "http_interface = 0.0.0.0\n"
    "http_port = 8069\n"
    "proxy_mode = True\n"
    f"db_name = {os.environ.get('LAYI_ODOO_DB_NAME', 'layi')}\n"
    "data_dir = /var/lib/odoo\n"
    f"workers = {os.environ.get('LAYI_ODOO_WORKERS', '0')}\n"
    f"limit_memory_soft = {os.environ.get('LAYI_ODOO_MEMORY_SOFT', '671088640')}\n"
    f"limit_memory_hard = {os.environ.get('LAYI_ODOO_MEMORY_HARD', '805306368')}\n"
    f"log_level = {os.environ.get('LAYI_ODOO_LOG_LEVEL', 'info')}\n"
)
  config_path = os.environ.get("ODOO_RC", "/etc/odoo/odoo.conf")
  with open(config_path, "w", encoding="utf-8") as stream:
    stream.write(config)
  os.chmod(config_path, 0o600)
  return config_path

