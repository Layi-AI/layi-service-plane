# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later

from odoo.addons.layi_workspace_auth import relay
from odoo.addons.layi_workspace_auth.tests import common as auth_common
from odoo.exceptions import AccessDenied


def _test_exchange(handoff, assertion, token_hash):
    claims = relay.decode_and_verify(assertion, relay.decode_key(), token_hash)
    expected = {**claims['expected'], 'nativeDatabaseRef': claims['nativeDatabaseRef']}
    command = relay.build_consume_command(claims)
    consumed = handoff.env['layi.workspace.handoff']._consume({
        'command': command, 'assertion': assertion,
    })
    context, mapping = handoff.env['layi.workspace.handoff']._validate_response(consumed, command)
    relay.validate_context(context, expected, claims['actor']['userId'])
    mapping = handoff.env['layi.workspace.mapping'].bind(
        claims['actor']['userId'], claims['nativeDatabaseRef'], context['roles'],
        company_uuid=context['companyId'], project_id=context['customerProjectId'],
    )
    if (mapping.application_id != expected['applicationId']
            or mapping.service_key != expected['serviceKey']
            or mapping.native_user_id.id != context['odooNativeUserId']):
        raise AccessDenied('Native application credentials mismatch')
    user, company = mapping.with_user(mapping.native_user_id)._validate_grants(expected['serviceKey'], expected['purpose'])
    if user.id != context['odooNativeUserId'] or user.company_id != company:
        raise AccessDenied('Company/UID authority mismatch')
    return {'context': context, 'sessionIssued': False}


def _proof_exchange(self, assertion, token_hash):
    return _test_exchange(self, assertion, token_hash)
