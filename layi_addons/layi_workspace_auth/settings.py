# SPDX-License-Identifier: LGPL-3.0-or-later
"""Bind the deployed direct workspace to an explicitly configured Layi authority."""
import re
from urllib.parse import urlsplit

from . import authority, relay


def workspace_settings(env):
    if env.get('LAYI_ODOO_INTERACTIVE_HANDOFF', '').strip().lower() != 'true':
        return {}
    origin = env.get('PAPERCLIP_AUTH_PUBLIC_BASE_URL', '').strip().rstrip('/')
    host = urlsplit(origin).hostname
    if not host or not re.fullmatch('[a-z0-9.-]+', host) or origin != f'https://{host}':
        raise ValueError('Workspace handoff requires the HTTPS control-plane origin')
    database = env.get('LAYI_ODOO_PILOT_DATABASE_REF', '').strip()
    provisioner = env.get('LAYI_ODOO_PILOT_PROVISIONER_USER_ID', '').strip()
    issuers = re.split(r'[\s,]+', env.get('LAYI_ODOO_ENTRA_ISSUERS', '').strip())
    if (not relay._uuid(database) or not relay._string(provisioner)
            or not all(item.startswith('https://') and urlsplit(item).hostname for item in issuers)):
        raise ValueError('Workspace database, provisioner and trusted identity issuers are required')
    key = env.get('LAYI_ODOO_PILOT_SECRET', '').strip().encode()
    operator_key = env.get('LAYI_ODOO_PILOT_OPERATION_SECRET', '').strip().encode()
    if len(key) < 32 or len(operator_key) < 32 or key == operator_key:
        raise ValueError('Separate workspace and operator signing keys of at least 32 bytes are required')
    result = {
        relay.ADAPTER_PATH: authority.HTTP_CALLBACK,
        relay.SECRET_PATH: relay.encode_key(key),
        authority.HOST_PARAMETER: host,
        authority.ENDPOINT_PARAMETER: origin + '/api/layi/internal/odoo/workspace/consume',
        authority.CURRENT_CALLBACK_PARAMETER: origin + '/api/layi/internal/odoo/workspace/current-member',
        'layi_workspace_auth.interactive_handoff': True,
        'layi_workspace_auth.native_database_ref': database,
        'layi_marketing_workspace.native_database_ref': database,
        'layi_workspace_auth.provisioning_actor_user_id': provisioner,
        'layi_workspace_auth.provisioning_secret': relay.encode_key(operator_key),
        'layi_workspace_auth.human_oidc_issuers': ' '.join(issuers),
    }
    bindings = set()
    for service in ('sales', 'marketing'):
        binding = env.get(f'LAYI_ODOO_{service.upper()}_BINDING_ID', '').strip()
        if binding:
            if not relay._uuid(binding) or binding in bindings:
                raise ValueError('Each configured service requires a distinct binding UUID')
            bindings.add(binding)
            result[f'layi_workspace_auth.{service}_service_binding_id'] = binding
    if not bindings:
        raise ValueError('A direct service binding is required for workspace handoff')
    registry = env.get('LAYI_ODOO_SCOPE_REGISTRY_REF', '').strip()
    if registry:
        if not relay._uuid(registry):
            raise ValueError('Invalid Sales registry reference')
        result['layi_workspace_auth.scope_registry_ref'] = registry
    return result
