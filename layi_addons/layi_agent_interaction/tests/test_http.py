# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
import json

from odoo.exceptions import AccessDenied
from odoo.tests import HttpCase, tagged

from .common import AGENT, InteractionFixture
from .test_interaction import config_options


@tagged('post_install', '-at_install')
class TestInteractionHttp(InteractionFixture, HttpCase):
    def call_current(self, *, token=None, use_session=True):
        recording = {'model': 'res.partner', 'id': self.partner.id}
        payload = {'intent': 'open', 'recording': recording, 'prompt': '', 'agent_uid': AGENT}
        headers = {'Content-Type': 'application/json', 'X-Odoo-Database': self.registry.db_name}
        def request():
            return self.url_open(
                '/layi/agent-interaction/current',
                data=json.dumps({'jsonrpc': '2.0', 'params': {'payload': payload, 'csrf_token': token}, 'id': 1}),
                headers=headers,
            ) if use_session else self.opener.post(
                self.base_url() + '/layi/agent-interaction/current',
                data=json.dumps({'jsonrpc': '2.0', 'params': {'payload': payload, 'csrf_token': token}, 'id': 1}),
                headers=headers,
            )
        return request()

    def test_jsonrpc_auth_csrf_and_disabled_pending(self):
        self.create_mapping('http-pending-owner')
        response = self.call_current(use_session=False)
        self.assertEqual(response.json().get('error', {}).get('code'), 100, response.text)
        self.assertNotIn('result', response.json())
        from unittest.mock import patch
        with patch('odoo.addons.base.models.res_users.ResUsersPatchedInTest._check_credentials',
                   lambda user, credential, env: {'uid': user.id, 'auth_method': 'password', 'mfa': 'default'}):
            self.authenticate(self.user.login, self.user.login)
        token = self.csrf_token()
        panel = f'/layi/sales/{self.lead.id}/worker'
        self.assertEqual(self.url_open(panel, data={'intent': 'catalog'}).status_code, 400)
        # An ordinary Odoo login, even with the interaction group, is not a mapped browser session.
        denied = self.url_open(panel, data={'intent': 'catalog', 'csrf_token': token})
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(denied.json(), {'error': 'worker_unavailable'})
        response = self.call_current(token=token)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['result']['state'], 'pending_ui_adaptation')
        missing = self.call_current()
        self.assertIn('error', missing.json())
        invalid = self.call_current(token='not-the-session-csrf')
        self.assertIn('error', invalid.json())
        with self.assertRaises(AccessDenied):
            self.env['layi.agent.interaction'].with_user(self.env.ref('base.user_admin'))._current_intent(self.open_intent())

    def create_mapping(self, actor, user=None):
        values = {
            'native_user_id': (user or self.user).id, 'actor_user_id': actor,
            'native_database_ref': 'e828cf6f-ea00-4da4-915d-e0510509c726',
            'company_id': self.company.id, 'application_id': 'afbe3ba4-4161-4a4e-821b-4bfbf52a92a1',
            'service_key': 'sales', 'customer_project_id': '8274c9a9-81c4-48ba-9264-3f09ad1526eb',
            'mapped_roles': ['browse', 'operate'],
        }
        return self.env['layi.workspace.mapping'].create(values)
