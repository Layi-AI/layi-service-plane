#!/usr/bin/env python3
"""Use ordinary models with signed synthetic callbacks for an isolated direct-company fixture."""

import hmac
import json
import os
from pathlib import Path
import secrets
import sys

import odoo
import odoo.init  # Odoo 20 uses a namespace package; initialize its registered shortcuts.
from odoo import Command

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import render_config
import odoo.cli.server




def main():
    required = ('MODULE42_COMPANY_ID', 'MODULE42_APPLICATION_ID', 'MODULE42_DATABASE_REF', 'MODULE42_ACTOR_ID',
                'MODULE42_BRAND_NAME', 'LAYI_ODOO_DB_NAME', 'LAYI_ODOO_POSTGRES_PASSWORD')
    missing = [key for key in required if not os.environ.get(key)]
    if missing:
        raise ValueError('Missing synthetic fixture inputs: ' + ', '.join(missing))
    if os.environ.get('MODULE42_SYNTHETIC_FIXTURE') != 'true' or os.environ.get('LAYI_ODOO_ENVIRONMENT') != 'local':
        raise RuntimeError('Requires local MODULE42_SYNTHETIC_FIXTURE=true')
    for key in ('ODOO_NATIVE_PASSWORD', 'LAYI_ODOO_MASTER_PASSWORD', 'MODULE42_HANDOFF_SECRET'):
        if len(os.environ.get(key, '')) < 16:
            raise ValueError(key + ' requires explicit nondefault secret input')
    import uuid
    for key in ('COMPANY_ID', 'APPLICATION_ID', 'DATABASE_REF'):
        try:
            value = str(uuid.UUID(os.environ['MODULE42_' + key]))
        except ValueError as error:
            raise ValueError('Expected UUID4 for ' + key) from error
        if value != os.environ['MODULE42_' + key] or value[14] != '4':
            raise ValueError('Expected canonical UUID4 for ' + key)
    company_uuid, database_ref = os.environ['MODULE42_COMPANY_ID'], os.environ['MODULE42_DATABASE_REF']
    application_id, actor_id = os.environ['MODULE42_APPLICATION_ID'], os.environ['MODULE42_ACTOR_ID']
    database, relay_key = os.environ['LAYI_ODOO_DB_NAME'], os.environ['MODULE42_HANDOFF_SECRET'].encode()
    expected = {'companyId': company_uuid, 'applicationId': application_id,
                'customerProjectId': None, 'serviceKey': 'sales', 'purpose': 'configure'}
    render_config()
    from odoo.tools import config
    config.parse_config(['-c', os.environ['ODOO_RC'], '-d', database, '--no-http', '--stop-after-init'])
    from odoo.modules import initialize_sys_path
    initialize_sys_path()
    from odoo.addons.layi_workspace_auth import relay
    from odoo.addons.layi_workspace_brand.models.config import DEFAULT_PATHS
    odoo.cli.server.report_configuration()
    consumed = set()
    with odoo.modules.registry.Registry(database).cursor() as cr:
        env = odoo.api.Environment(cr, odoo.SUPERUSER_ID, {})
        company = env.ref('base.main_company')
        company.write({'layi_company_uuid': company_uuid})
        login = os.environ.get('MODULE42_ODOO_LOGIN', 'pilot.native@synthetic.invalid')
        user = env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Synthetic mapped native staff', 'login': login,
            'password': os.environ['ODOO_NATIVE_PASSWORD'],
            'company_id': company.id, 'company_ids': [Command.link(company.id)],
            'group_ids': [Command.set([env.ref('base.group_user').id,
                                       env.ref('layi_workspace_auth.group_layi_workspace_browse').id])],
        })
        environment = env(user=user.id, su=False)
        mapping = env['layi.workspace.mapping'].create({
            'native_user_id': user.id, 'actor_user_id': actor_id, 'native_database_ref': database_ref,
            'company_id': company.id, 'application_id': application_id, 'service_key': 'sales',
            'customer_project_id': False, 'mapped_roles': ['browse'],
        })
        mapping = mapping.with_user(user)
        mapping._validate_grants('sales', 'browse')
        if user.has_group('base.group_system') or user.has_group('base.group_erp_manager') or user.share:
            raise RuntimeError('Native actor unexpectedly has admin/portal groups')

        from odoo.addons.layi_workspace_auth import authority
        import uuid
        config[relay.ADAPTER_PATH] = authority.HTTP_CALLBACK
        config[authority.ENDPOINT_PARAMETER] = 'https://localhost/layi/internal/odoo/workspace/consume'
        config[authority.HOST_PARAMETER] = 'localhost'
        config[relay.SECRET_PATH] = relay.encode_key(relay_key)
        config['layi_workspace_auth.native_database_ref'] = database_ref
        consumed = []
        from unittest.mock import patch
        from functools import partial

        from email.message import Message
        class SignedFixtureResponse:
            status = 200
            def __init__(self, http_request):
                self.headers = Message()
                self.headers['Content-Type'] = 'application/json'
                raw = http_request.data
                command = json.loads(raw)
                supplied = http_request.get_header('X-layi-workspace-signature', '')
                signature = supplied.rsplit('.', 1)[-1]
                if not hmac.compare_digest(signature, relay.sign_blob(raw, relay_key)) or command['ticket'] in consumed:
                    raise ValueError('Synthetic callback/signature/replay rejected')
                if http_request.full_url != config[authority.ENDPOINT_PARAMETER]:
                    raise ValueError('Synthetic callback origin rejected')
                consumed.append(command['ticket'])
                nonce = command['nonce']
                context = {
                    'contractVersion': relay.CONTRACT_VERSION, 'transport': 'context_only',
                    'challengeId': str(uuid.uuid4()), 'companyId': company_uuid,
                    'applicationId': application_id, 'serviceKey': 'sales',
                    'customerProjectId': None, 'actorUserId': actor_id,
                    'odooNativeUserId': user.id, 'nativeDatabaseRef': database_ref,
                    'roles': ['browse', 'operate', 'configure'], 'purpose': 'configure', 'authorityRevision': None,
                }
                response = {'contractVersion': relay.CONTRACT_VERSION, 'transport': 'native_workspace_proof', 'nonce': nonce, 'context': context}
                self.raw = relay._canonical(response)
                self.headers['X-Layi-Workspace-Signature'] = f'{self.raw.decode()}.{relay.sign_blob(self.raw, relay_key)}'
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def geturl(self):
                return config[authority.ENDPOINT_PARAMETER]
            def read(self, size=-1):
                return self.raw if size < 0 else self.raw[:size]

        class SignedTransport:
            def open(self, request, timeout=5):
                if request.full_url != config[authority.ENDPOINT_PARAMETER]:
                    raise ValueError('Synthetic transport blocked any other endpoint')
                return SignedFixtureResponse(request)
        callback_patch = patch.object(authority, 'consume_http', partial(authority.consume_http, opener=SignedTransport()))
        callback_patch.start()
        try:
            ticket = 'pcp_odoo_' + secrets.token_urlsafe(33)[:43].ljust(43, 'A')
            assertion = relay.issue_assertion(ticket, expected, relay_key, database_ref, actor={'userId': actor_id})
            # The registered ceiling and current groups change atomically within this fixture transaction.
            user.group_ids = [Command.link(env.ref('layi_workspace_auth.group_layi_workspace_operate').id),
                              Command.link(env.ref('layi_workspace_auth.group_layi_workspace_configure').id)]
            mapping.sudo().mapped_roles = ['browse', 'operate', 'configure']
            user.group_ids = [Command.link(env.ref('layi_workspace_brand.group_brand_provisioner').id)]
            payload = {'tokenHash': relay.ticket_hash(ticket), 'brand': {
                'display_name': os.environ['MODULE42_BRAND_NAME'],
                'short_name': os.environ.get('MODULE42_BRAND_SHORT_NAME', os.environ['MODULE42_BRAND_NAME'][:32]),
                'support_message': os.environ.get('MODULE42_SUPPORT_MESSAGE', 'Synthetic pilot support only.'),
            }, 'assets': DEFAULT_PATHS}
            brand = environment['layi.workspace.brand.config'].with_context(
                layi_brand_operator_provision=True, layi_brand_source_company_id=company.id,
            ).provision(assertion, payload)
            public = env['layi.workspace.brand'].public()
            if public['display_name'] != os.environ['MODULE42_BRAND_NAME']:
                raise RuntimeError('Saved brand did not read back')
            from hashlib import sha256
            digests = {}
            for kind in ('icon', 'logo'):
                asset = env['layi.workspace.brand'].asset(kind, public[kind + '_version'])
                if not asset or sha256(asset[0]).hexdigest() != public[kind + '_version']:
                    raise RuntimeError('Saved ' + kind + ' did not read back')
                digests[kind] = public[kind + '_version']
        finally:
            callback_patch.stop()
            # Native browser is fixed to its declared browse-only mapped current user.
            user.group_ids = [Command.set([env.ref('base.group_user').id,
                                           env.ref('layi_workspace_auth.group_layi_workspace_browse').id])]
            mapping.sudo().mapped_roles = ['browse']
        print(json.dumps({'status': 'provisioned', 'native_login': login, 'native_uid': user.id,
                          'allowed_groups': ['base.group_user', 'layi_workspace_auth.group_layi_workspace_browse'],
                          'superuser': False, 'brand_revision': brand['revision'],
                          'asset_digests': digests, 'signed_roundtrip': len(consumed) == 1,
                          'external_calls': False}), flush=True)


if __name__ == '__main__':
    main()
