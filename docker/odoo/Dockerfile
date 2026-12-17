# syntax=docker/dockerfile:1.7
FROM python:3.12-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_ROOT_USER_ACTION=ignore

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential libsasl2-dev libldap2-dev zlib1g-dev libjpeg62-turbo-dev libpq-dev curl \
    gettext-base postgresql-client \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN python -m pip install --disable-pip-version-check --no-cache-dir -r /app/requirements.txt psycopg2-binary
COPY . /app
# Upstream and every selected Layi addon belong to the image; local mounts are not a release input.
COPY layi_addons /mnt/extra-addons
COPY docker/odoo/create_role.py /usr/local/bin/module42-create-role
COPY docker/odoo/inspect_runtime.py /usr/local/bin/module42-inspect-runtime

RUN useradd --create-home --shell /bin/sh --uid 10001 odoo \
    && mkdir -p /var/lib/odoo /etc/odoo \
    && chown -R odoo:odoo /var/lib/odoo /etc/odoo
COPY --chown=root:root docker/odoo/config.py /usr/local/bin/config.py
COPY --chown=root:root docker/odoo/bootstrap.py /usr/local/bin/layi-odoo-bootstrap
COPY --chown=root:root docker/odoo/fixture_provision.py /usr/local/bin/layi-odoo-fixture-provision
COPY --chown=root:root docker/odoo/entrypoint.py /usr/local/bin/layi-odoo-entrypoint
RUN chmod 0555 /usr/local/bin/layi-odoo-bootstrap /usr/local/bin/layi-odoo-fixture-provision /usr/local/bin/layi-odoo-entrypoint

USER odoo
ENV ODOO_RC=/etc/odoo/odoo.conf
EXPOSE 8069
HEALTHCHECK --interval=5s --timeout=3s --retries=50 CMD curl --fail --silent --show-error --output /dev/null http://localhost:8069/web/health || exit 1
LABEL com.azure.containerizationassist.createdby="containerization-assist"
ENTRYPOINT ["python", "/usr/local/bin/layi-odoo-entrypoint"]
