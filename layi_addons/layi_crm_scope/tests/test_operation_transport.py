# SPDX-License-Identifier: LGPL-3.0-or-later
import datetime
import json
import uuid

from .common import AGENT_ID, COMPANY_ID, PROJECT_A, PROJECT_B, REGISTRY_ID_B, ScopedCrmState
from .test_operation_bridge import OperationBridgeAssertions
from odoo.tests import HttpCase


class TestOperationTransport(OperationBridgeAssertions, ScopedCrmState, HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.api_key = cls.env['res.users.apikeys'].with_user(cls.user)._generate(
            'layi_crm_scope', 'Fixture operation bridge',
            datetime.datetime.now() + datetime.timedelta(hours=1),
        )

    def post(self, command, token=None, prepare_registry=True):
        if prepare_registry:
            self.prepare_http_registry(command)
        return self.url_open('/layi/v1/registry/operations', data=json.dumps(command, separators=(',', ':')), headers={
            'X-Odoo-Database': self.cr.name,
            'Content-Type': 'application/json', 'Authorization': f'Bearer {self.api_key}',
            'X-Layi-Trust-Binding': token or self.token(command),
        })

    def get(self, command, registry=None, token=None):
        return self.url_open(f'/layi/v1/registry/operations/{command["id"]}', headers={
            'X-Odoo-Database': self.cr.name,
            'Accept': 'application/json', 'Authorization': f'Bearer {self.api_key}',
            'X-Layi-Trust-Binding': token or self.receipt_token(command, registry),
        })

    def test_http_create_get_replay_and_revocation(self):
        command = self.extended_command(body={
            'name': 'HTTP operation', 'contact_name': 'HTTP contact',
            'email': 'http-operation@example.test', 'expected_revenue': 25,
        })
        created = self.post(command)
        self.assertEqual(created.status_code, 200, created.text)
        self._assert_operation_receipt(created.json(), command)
        lead = self.env['crm.lead'].browse(created.json()['records']['opportunity_id'])
        self.assertEqual(lead.create_uid, self.user)
        self.assertEqual(lead.layi_customer_project_id, PROJECT_A)
        self.assertEqual(self.get(command).json(), created.json())
        replay = self.post(command)
        self.assertEqual(replay.json(), created.json())
        self.assertEqual(self.env['crm.lead'].search_count([('email_normalized', '=', 'http-operation@example.test')]), 1)
        self.assertEqual(created.headers.get('Cache-Control'), 'no-store')
        self.binding_registry.search([
            ('registry_ref', '=', self.read_registry.registry_ref), ('operation', '=', command['command']),
        ]).write({'revoked': True})
        self.assertEqual(self.get(command).status_code, 403)
        self.assertEqual(self.post(command).status_code, 403)
        self.assertEqual(self.env['crm.lead'].search_count([('email_normalized', '=', 'http-operation@example.test')]), 1)

    def test_http_foreign_binding_does_not_leak(self):
        command = self.extended_command(
            command='crm.contacts.read', body={'search': 'private@example.test'},
            requested_operation={'name': 'crm.contacts.read', 'operator_company_id': COMPANY_ID, 'project_id': PROJECT_A},
        )
        response = self.post(command)
        self.assertEqual(response.status_code, 200, response.text)
        foreign = self.extended_command(
            id=str(uuid.uuid4()), operation_id=str(uuid.uuid4()), project_id=PROJECT_B,
            requested_operation={'name': 'crm.contacts.read', 'operator_company_id': COMPANY_ID, 'project_id': PROJECT_B},
        )
        denied = self.get(foreign, REGISTRY_ID_B)
        denied = self.get(foreign, REGISTRY_ID_B)
        self.assertNotIn('private@example.test', denied.text)
        self.assertNotIn('records', denied.text)
        changed_actor = self.extended_command(actor=dict(command['actor'], agent_id=str(uuid.uuid4())))
        altered = self.post(changed_actor, self.token(command), prepare_registry=False)
        self.assertEqual(altered.status_code, 403)
        self.assertEqual(self.post(command, 'invalid').status_code, 403)

    def test_http_missing_receipt_and_bounded_body(self):
        command = self.extended_command(body={'limit': 1})
        self.assertEqual(self.get(command).status_code, 404)
        bad = self.url_open('/layi/v1/registry/operations', data=json.dumps(command), headers={
            'Content-Type': 'text/plain', 'Authorization': f'Bearer {self.api_key}',
            'X-Layi-Trust-Binding': self.token(command),
        })
        self.assertEqual(bad.status_code, 400)
        invalid = self.extended_command(command='res.partner.execute_kw', requested_operation={
            'name': 'res.partner.execute_kw', 'operator_company_id': COMPANY_ID, 'project_id': PROJECT_A,
        })
        self.assertEqual(self.post(invalid).status_code, 422)
        self.assertEqual(self.url_open(f'/layi/v1/registry/operations/{command["id"]}', headers={
            'Authorization': f'Bearer {self.api_key}', 'X-Layi-Trust-Binding': self.receipt_token(command),
        }, method='GET', data='{}').status_code, 400)
