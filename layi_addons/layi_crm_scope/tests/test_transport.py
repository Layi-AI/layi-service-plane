# SPDX-License-Identifier: LGPL-3.0-or-later
import datetime
import json

from odoo.tests import HttpCase

from .common import PROJECT_A, ScopedCrmCommon


class TestCrmServiceTransport(ScopedCrmCommon, HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        expiration = datetime.datetime.now() + datetime.timedelta(hours=1)
        cls.api_key = cls.env['res.users.apikeys'].with_user(cls.user)._generate(
            'layi_crm_scope', 'Fixture confined service', expiration,
        )
        cls.other_key = cls.env['res.users.apikeys'].with_user(cls.user)._generate(
            'other', 'Wrong scope', expiration,
        )
        cls.raw_key = cls.env['res.users.apikeys'].with_user(cls.env.user)._generate(
            'layi_crm_scope', 'No operation role', expiration,
        )
        cls.binding_registry.search([]).write({'application_id': False, 'service_id': False, 'raw_command': None})

    def headers(self, key=None):
        return {
            'Content-Type': 'application/json', 'Authorization': f'Bearer {key or self.api_key}',
            'X-Odoo-Database': self.registry.db_name,
        }


    def test_auth_required_and_browser_not_upgraded(self):
        command = self.command('crm.contacts.read', project=PROJECT_A)
        url = '/layi/v1/crm/contacts/read'
        self.assertEqual(self.url_open(url, data=json.dumps(command), headers={'Content-Type': 'application/json'}).status_code, 401)
        self.assertEqual(self.url_open(url, data=json.dumps(command), headers=self.headers(self.other_key)).status_code, 401)
        response = self.url_open(url, data=json.dumps(command), headers=self.headers(self.other_key))
        self.authenticate('admin', 'admin')
        self.assertEqual(self.url_open(url, data=json.dumps(command), headers={'Content-Type': 'application/json'}).status_code, 401)

    def test_native_service_identity_write_read_and_replay(self):
        create_command = self.command(body={
            'name': 'Native service opportunity', 'contact_name': 'Native Fixture Contact',
            'email': 'native-fixture@example.test', 'expected_revenue': 125.0,
        })
        body = json.dumps(create_command, separators=(',', ':'))
        response = self.url_open(
            '/layi/v1/crm/opportunities/create', data=body,
            headers=self.headers() | {'X-Layi-Trust-Binding': self.token(create_command)},
        )
        self.assertEqual(response.status_code, 200, response.text)
        created = response.json()
        lead = self.env['crm.lead'].browse(created['records']['opportunity_id'])
        partner = self.env['res.partner'].browse(created['records']['partner_id'])
        self.assertEqual([partner.layi_registry_ref, partner.layi_customer_project_id], [self.read_registry.registry_ref, PROJECT_A])
        self.assertEqual(lead.create_uid, self.user)
        self.assertFalse(lead.user_id or lead.team_id)
        self.assertEqual(lead.layi_customer_project_id, PROJECT_A)
        replay = self.url_open(
            '/layi/v1/crm/opportunities/create', data=body,
            headers=self.headers() | {'X-Layi-Trust-Binding': self.token(create_command)},
        )
        self.assertEqual(replay.json(), created)

        read_command = self.command('crm.contacts.read', body={'search': 'Native Fixture Contact'})
        read = self.url_open(
            '/layi/v1/crm/contacts/read', data=json.dumps(read_command, separators=(',', ':')),
            headers=self.headers() | {'X-Layi-Trust-Binding': self.token(read_command, self.read_registry.registry_ref)},
        )
        self.assertEqual(read.status_code, 200, read.text)
        self.assertEqual(read.json()['records']['items'], [created['records']['contact']])

    def test_versioned_only_route_and_binding_denial(self):
        read_command = self.command('crm.contacts.read', project=PROJECT_A)
        read_command['body'] = {'limit': 1}
        token = self.token(read_command, self.read_registry.registry_ref)
        result = self.url_open('/layi/v1/crm/contacts/read', headers=self.headers() | {'X-Layi-Trust-Binding': token}, data=json.dumps(read_command, separators=(',', ':')))
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()['contract_version'], 'layi.odoo.receipt.v1')
        self.assertEqual(result.headers.get('Cache-Control'), 'no-store')
        bad = self.url_open('/layi/v1/crm/contacts/read', headers=self.headers(), data=json.dumps(read_command))
        self.assertEqual(bad.status_code, 403)
        self.assertNotIn(b'items', bad.content)
        self.assertTrue(self.url_open('/layi/v1/crm/contacts/create', data=b'{}', headers=self.headers()).status_code in (404, 405))
        self.assertEqual(self.url_open('/layi/v1/crm/contacts/read', data=json.dumps(read_command), headers=self.headers(self.raw_key)).status_code, 401)
        malformed = self.command('crm.contacts.read', body=None)
        self.assertEqual(self.url_open('/layi/v1/crm/contacts/read', data=json.dumps(malformed), headers=self.headers() | {'X-Layi-Trust-Binding': self.token(malformed, self.read_registry.registry_ref)}).status_code, 422)
