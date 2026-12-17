#!/usr/bin/env python3
"""Render service-local configuration and run optional selective Bootstrap before serving."""

import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import render_config


def bootstrap_path():
    mounted = Path(__file__).with_name("bootstrap.py")
    return mounted if mounted.is_file() else Path("/usr/local/bin/layi-odoo-bootstrap")


def main():
    render_config()
    if os.environ.get("LAYI_ODOO_BOOTSTRAP_ON_START", "false").lower() == "true":
        subprocess.run([sys.executable, str(bootstrap_path())], check=True)
    os.execv("/app/odoo-bin", ["/app/odoo-bin", "-d", os.environ.get("LAYI_ODOO_DB_NAME", "layi")])


if __name__ == "__main__":
    main()
