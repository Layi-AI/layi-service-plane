# SPDX-License-Identifier: LGPL-3.0-or-later
"""Offline wire and scope checks. No Odoo registry, HTTP server or database."""
import base64
import hmac
import json
import sys
import unittest
import uuid
from importlib import import_module
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[2]
KEY = b'offline-test-only-operator-key-000000'
HEADER = 'X-Layi-Workspace-Operator-Signature'


def digest(raw):
    return base64.urlsafe_b64encode(hmac.digest(KEY, raw, 'sha256')).rstrip(b'=').decode()


class PilotTest(unittest.TestCase):
    def setUp(self):
        self.db, self.sales, self.marketing, self.legacy = [str(uuid.uuid4()) for _ in range(4)]
        self.config = config = {}
        package = ModuleType('offline_auth')
        package.__path__ = [str(ROOT)]
        models = ModuleType('offline_auth.models')
        models.__path__ = [str(ROOT / 'models')]
        odoo = MagicMock()
        odoo.models.Model = odoo.models.AbstractModel = object
        odoo.api.model = lambda f: f
        self.enterContext(patch.dict(sys.modules, {'offline_auth': package, 'offline_auth.models': models,
            'odoo': odoo, 'odoo.tools': SimpleNamespace(config=config), 'odoo.http': MagicMock(),
            'odoo.exceptions': SimpleNamespace(AccessDenied=PermissionError)}))
        self.relay = import_module('offline_auth.relay')
        self.authority = import_module('offline_auth.authority')
        self.pilot = import_module('offline_auth.models.service_provisioner')
        config.update({'layi_workspace_auth.native_database_ref': self.db,
                       'layi_workspace_auth.sales_service_binding_id': self.sales,
                       'layi_workspace_auth.marketing_service_binding_id': self.marketing,
                       'layi_workspace_auth.service_binding_id': self.legacy,
                       'layi_workspace_auth.provisioning_secret': self.relay.encode_key(KEY),
                       self.relay.SECRET_PATH: self.relay.encode_key(KEY)})

    def test_deployed_handoff_is_opt_in_and_pinned_to_the_control_origin(self):
        settings = import_module('offline_auth.settings').workspace_settings
        self.assertEqual(settings({}), {})
        env = {'LAYI_ODOO_INTERACTIVE_HANDOFF': 'true', 'PAPERCLIP_AUTH_PUBLIC_BASE_URL': 'https://dev.example.test',
               'LAYI_ODOO_PILOT_DATABASE_REF': self.db, 'LAYI_ODOO_SALES_BINDING_ID': self.sales,
               'LAYI_ODOO_MARKETING_BINDING_ID': self.marketing, 'LAYI_ODOO_PILOT_PROVISIONER_USER_ID': 'operator',
               'LAYI_ODOO_ENTRA_ISSUERS': 'https://issuer.example.test', 'LAYI_ODOO_PILOT_SECRET': KEY.decode(),
               'LAYI_ODOO_PILOT_OPERATION_SECRET': 'other-' + KEY.decode()}
        result = settings(env)
        self.assertEqual(result[self.authority.ENDPOINT_PARAMETER], 'https://dev.example.test/api/layi/internal/odoo/workspace/consume')
        self.assertEqual(result[self.authority.CURRENT_CALLBACK_PARAMETER], 'https://dev.example.test/api/layi/internal/odoo/workspace/current-member')
        self.assertEqual(result[self.authority.HOST_PARAMETER], 'dev.example.test')
        self.assertEqual(result[self.relay.SECRET_PATH], self.relay.encode_key(KEY))
        self.assertEqual(result['layi_workspace_auth.sales_service_binding_id'], self.sales)
        self.assertNotIn('layi_workspace_auth.allow_local_human_provisioning', result)
        self.assertNotIn('layi_workspace_auth.provisioning_transport_registered', result)
        for invalid in [{'PAPERCLIP_AUTH_PUBLIC_BASE_URL': 'http://control.example.test'},
                        {'LAYI_ODOO_PILOT_SECRET': ''}, {'LAYI_ODOO_ENTRA_ISSUERS': ''},
                        {'LAYI_ODOO_MARKETING_BINDING_ID': self.sales}]:
            with self.assertRaises(ValueError):
                settings(env | invalid)

    def test_binding_and_legacy(self):
        binding = self.relay.service_binding_id
        self.assertEqual(binding('sales'), self.sales)
        self.assertEqual(binding('marketing'), self.marketing)
        del self.config['layi_workspace_auth.sales_service_binding_id']
        self.assertEqual(binding('sales'), self.legacy)
        for bad in ('invalid', self.marketing):
            self.config['layi_workspace_auth.sales_service_binding_id'] = bad
            with self.assertRaises(PermissionError):
                binding('sales')

    def test_scoped_operations(self):
        body = dict(company_id=str(uuid.uuid4()), application_id=str(uuid.uuid4()),
                    database_ref=self.db, binding_id=self.sales)
        self.assertEqual(self.pilot._scope(body)['service_key'], 'sales')
        self.pilot._scope(dict(body, service_key='sales'))
        for wrong in ({'service_key': 'marketing'}, {'binding_id': self.legacy}):
            with self.assertRaises(PermissionError):
                self.pilot._scope(body | wrong)

    def test_roots(self):
        common = ['crm', 'layi_crm_scope', 'layi_workspace_auth', 'layi_workspace_brand']
        marketing = ['crm', 'mass_mailing', *common[1:], 'layi_marketing_workspace']
        for service, base, extra in [('sales', common, 'layi_agent_interaction'),
                                     ('marketing', marketing, 'layi_marketing_ads')]:
            full = base + ['layi_workbench_context', extra]
            self.assertEqual(self.pilot._reviewed_roots(service, full), full)
            self.assertEqual(self.pilot._reviewed_roots(service, base), base)
            for invalid in (full[::-1], full + ['other'], marketing if service == 'sales' else common):
                with self.assertRaises(PermissionError):
                    self.pilot._reviewed_roots(service, invalid)

    def test_operator_exact_wire_bytes(self):
        raw = b'{"display_name": "Zo\\u00eb A."}'
        signed = raw.decode() + '.' + digest(raw)
        self.assertEqual(self.pilot.verify_operator_command(raw, signed), json.loads(raw))
        with self.assertRaises(PermissionError):
            self.pilot.verify_operator_command(raw.replace(b' ', b''), signed)

    def test_manager_proof_matches_request_and_keeps_question_out_of_headers(self):
        endpoint = 'https://localhost/member'
        self.config.update({self.authority.HOST_PARAMETER: 'localhost', self.authority.CURRENT_CALLBACK_PARAMETER: endpoint})
        selection = dict(companyId=str(uuid.uuid4()), applicationId=str(uuid.uuid4()), bindingId=self.sales,
                         nativeDatabaseRef=self.db, actorUserId='reader', serviceKey='sales')
        command = {'action': 'ask', 'question': 'Explain the campaign'}
        nonce = uuid.uuid4()
        raw = json.dumps(dict(contract='layi.workspace.manager.v1', selection=selection,
                              result={'status': 'todo'}, nonce=str(nonce))).encode()
        with patch.object(self.authority.urllib.request, 'build_opener') as opener, patch.object(
                self.authority.uuid, 'uuid4', return_value=nonce):
            response = opener.return_value.open.return_value.__enter__.return_value
            response.status = 200
            response.geturl.return_value = endpoint
            response.headers.get_content_type.return_value = 'application/json'
            response.read.return_value = raw
            response.headers.get.return_value = digest(raw)
            self.assertEqual(self.authority.workbench_manager(selection, command), {'status': 'todo'})
            sent = opener.return_value.open.call_args.args[0]
            self.assertEqual(sent.get_header(HEADER.capitalize()), digest(sent.data))
            self.assertEqual(json.loads(sent.data)['input'], command)
            with patch.object(self.authority.uuid, 'uuid4', return_value=self.marketing), self.assertRaises(PermissionError):
                self.authority.workbench_manager(selection, command)

    def test_current_member_digest_only(self):
        endpoint = 'https://localhost/member'
        self.config.update({self.authority.HOST_PARAMETER: 'localhost', self.authority.CURRENT_CALLBACK_PARAMETER: endpoint})
        selection = dict(companyId=str(uuid.uuid4()), applicationId=str(uuid.uuid4()), bindingId=self.sales,
                         nativeDatabaseRef=self.db, actorUserId='reader', serviceKey='sales')
        member = dict(accepted=True, roles=['browse'], issuer='local:credential', subject='reader',
                      identityClaimType='configured_local_credential', provisionedByUserId='owner',
                      mappingEvidenceRef=str(uuid.uuid4()))
        raw = json.dumps(dict(contract='layi.workspace.current-member.v1', selection=selection, member=member)).encode()
        with patch.object(self.authority.urllib.request, 'build_opener') as opener:
            response = opener.return_value.open.return_value.__enter__.return_value
            response.status = 200
            response.geturl.return_value = endpoint
            response.headers.get_content_type.return_value = 'application/json'
            response.read.return_value = raw
            response.headers.get.return_value = digest(raw)
            self.assertEqual(self.authority.current_member_http(selection), member)
            response.headers.get.assert_called_with(HEADER, '')
            response.headers.get.return_value = raw.decode() + '.' + digest(raw)
            with self.assertRaises(PermissionError):
                self.authority.current_member_http(selection)


if __name__ == '__main__':
    unittest.main()
