# SPDX-License-Identifier: LGPL-3.0-or-later
"""Bounded effect concurrency locking; callers need not trust an HMAC alone."""
import uuid

from odoo.addons.layi_crm_scope.models.operation import advisory_key
from odoo.exceptions import AccessDenied


def lock_effect(scoped, command):
    body = command['body']
    reference = body.get('effect_reference') if isinstance(body, dict) else None
    try:
        effect = str(uuid.UUID(reference))
    except (TypeError, ValueError):
        raise AccessDenied('Original effect reference must be UUID') from None
    try:
        catalogue = str(uuid.UUID(scoped.env.context['layi_company_uuid']))
    except (KeyError, TypeError, ValueError):
        raise AccessDenied('Current company registration is required') from None
    # The service identity comes from the gateway, never a model argument.
    token = str(uuid.uuid5(uuid.UUID(catalogue), effect))
    scoped.env.cr.execute('SELECT pg_advisory_lock(%s)', [
        advisory_key(command['database_ref'], token),
    ])
