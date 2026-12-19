# SPDX-License-Identifier: LGPL-3.0-or-later
from unittest.mock import patch
from uuid import uuid4

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import HttpCase, TransactionCase, tagged

from odoo.tools import config
from odoo.addons.layi_workspace_auth import authority


class TestLayoutStorage(TransactionCase):
    def setUp(self):
        super().setUp()
        self.layouts = self.env['layi.workbench.layout']
        self.scope = dict(company_id=self.env.company.id, company_uuid=str(uuid4()),
                          application_id=str(uuid4()), native_database_ref=str(uuid4()),
                          service_key='sales', binding=str(uuid4()))

    def test_private_storage_and_exact_partition(self):
        with self.assertRaises(AccessError):
            self.layouts.with_user(self.env.ref('base.user_admin')).search([])
        for owner in ('team', 'personal:alice'):
            self.layouts.create(dict(self.scope, owner=owner, revision=1, widgets=['goals']))
        self.assertEqual(self.layouts._state(self.scope, 'alice')['personal']['revision'], 1)
        other = self.layouts._state(self.scope, 'bob')
        self.assertEqual(other['personal']['revision'], 0)
        self.assertEqual(other['team']['widgets'], ['goals'])
        for key in self.scope:
            value = self.env.company.id + 1 if key == 'company_id' else str(uuid4())
            if key == 'service_key':
                value = 'marketing'
            state = self.layouts._state(dict(self.scope, **{key: value}), 'alice')
            self.assertEqual([state[k]['revision'] for k in ('personal', 'team')], [0, 0], key)


@tagged('post_install', '-at_install')
class TestLayoutHttp(HttpCase):
    path = '/layi/workbench/layout'

    def setUp(self):
        super().setUp()
        company = self.env.company
        company.layi_company_uuid = str(uuid4())
        user = self.env['res.users'].create({
            'name': 'Layout member', 'login': 'layout@example.invalid',
            'company_id': company.id, 'company_ids': [Command.set(company.ids)],
            'group_ids': [Command.set([self.env.ref('base.group_user').id,
                                       self.env.ref('layi_workspace_auth.group_sales_overview').id])],
        })
        mapping = self.env['layi.workspace.mapping'].create({
            'native_user_id': user.id, 'actor_user_id': 'layout-member', 'company_id': company.id,
            'application_id': str(uuid4()), 'native_database_ref': str(uuid4()), 'service_key': 'sales',
            'mapped_roles': ['browse'], 'proof_issuer': 'local:credential', 'proof_subject': 'layout-member',
            'proof_claim_type': 'configured_local_credential', 'provisioned_by_user_id': 'layout-admin',
            'registration_evidence': str(uuid4()),
        })
        self.authenticate(user.login, user.login)
        self.assertEqual(self.url_open(self.path).status_code, 403)
        self.binding = str(uuid4())
        self.update_session_context(**{
            'layi_native_mapping_id': mapping.id, 'layi_actor_user_id': mapping.actor_user_id,
            'layi_application_id': mapping.application_id, 'layi_native_database_ref': mapping.native_database_ref,
            'layi_binding_id': self.binding, 'layi_service_key': 'sales', 'allowed_company_ids': company.ids,
            'layi_issuer': mapping.proof_issuer, 'layi_subject': mapping.proof_subject,
        })
        self.enterContext(patch.dict(config.options.maps[0], {
            'layi_workspace_auth.sales_service_binding_id': self.binding,
            'layi_workspace_auth.native_database_ref': mapping.native_database_ref,
            'layi_workspace_auth.human_oidc_issuers': mapping.proof_issuer,
            'layi_workspace_auth.provisioning_actor_user_id': mapping.provisioned_by_user_id,
            'layi_workspace_auth.allow_local_human_provisioning': True,
        }))
        self.member = self.enterContext(patch.object(authority, 'current_member_http', return_value={
            'accepted': True, 'roles': ['browse'], 'issuer': mapping.proof_issuer, 'subject': mapping.proof_subject,
            'identityClaimType': mapping.proof_claim_type, 'provisionedByUserId': mapping.provisioned_by_user_id,
            'mappingEvidenceRef': mapping.registration_evidence,
        }))
        self.context = self.enterContext(patch.object(type(mapping), '_workbench_context', return_value=None))
        self.enterContext(patch.object(type(mapping), '_workbench_widgets',
                                       return_value={'goals': 'Goals', 'pipeline': 'Pipeline'}))
        self.form = dict(csrf_token=self.csrf_token(), binding=self.binding, scope='personal',
                         action='save', revision='0', widgets='["pipeline","goals"]')

    def post(self, status=200, **changes):
        data = {k: v for k, v in (self.form | changes).items() if v is not None}
        response = self.url_open(self.path, data=data)
        self.assertEqual(response.status_code, status, response.text[:300])
        if status == 200:
            self.assertEqual(response.json(), self.url_open(self.path).json())
            return response.json()

    def test_manager_supplies_server_widgets_and_rechecks_current_person(self):
        url = '/layi/workbench/manager'
        payload = {'csrf_token': self.csrf_token(), 'binding': self.binding, 'action': 'ask', 'question': 'Explain',
                   'widget': 'pipeline', 'workerId': str(uuid4()), 'goalId': str(uuid4()), 'requestId': str(uuid4())}
        task = str(uuid4())
        with patch.object(authority, 'workbench_manager', return_value={'taskId': task, 'status': 'todo'}) as send:
            for invalid in [{'widget': 'other'}, {'binding': str(uuid4())}, {'widgets': '["other"]'}, {'question': '  '}]:
                self.assertNotEqual(self.url_open(url, data=payload | invalid).status_code, 200)
            send.assert_not_called()
            response = self.url_open(url, data=payload)
            self.assertEqual(response.status_code, 200, response.text[:250])
            self.assertEqual(response.json()['taskId'], task)
            self.assertEqual(send.call_args.args[0]['actorUserId'], 'layout-member')
            self.assertEqual(send.call_args.args[1]['widgets'], ['goals', 'pipeline'])
            self.assertEqual(send.call_args.args[1]['requestId'], payload['requestId'])
            self.member.return_value = {'accepted': False}
            self.assertNotEqual(self.url_open(url, data=payload).status_code, 200)
            send.assert_called_once()

    def test_save_reset_restore_and_stale_write(self):
        empty = {'revision': 0, 'widgets': None, 'history': []}
        self.assertEqual(self.url_open(self.path).json(), {
            'binding': self.binding, 'service': 'sales', 'personal': empty, 'team': empty, 'canPublish': False,
        })
        saved = self.post()['personal']
        self.assertEqual(saved, {'revision': 1, 'widgets': ['pipeline', 'goals'], 'history': []})
        self.post(409)
        reset = self.post(action='reset', revision='1', widgets=None)['personal']
        self.assertEqual(reset, {'revision': 2, 'widgets': None, 'history': [
            {'revision': 1, 'widgets': saved['widgets']}]})
        restored = self.post(action='restore', revision='2', restore_revision='1', widgets=None)['personal']
        self.assertEqual(restored['widgets'], saved['widgets'])
        self.assertEqual(restored['revision'], 3)
        inherited = self.post(action='restore', revision='3', restore_revision='2', widgets=None)['personal']
        self.assertIsNone(inherited['widgets'])
        for revision in range(4, 12):
            layout = self.post(revision=str(revision))['personal']
        self.assertEqual([h['revision'] for h in layout['history']], list(range(11, 1, -1)))
        self.post(409, action='restore', revision='12', restore_revision='1', widgets=None)

    def test_rechecks_membership_and_session(self):
        self.assertEqual(self.url_open(self.path + '?scope=team').status_code, 400)
        self.member.return_value['accepted'] = False
        self.post(403)
        self.member.return_value['accepted'] = True
        self.update_session_context(layi_application_id=str(uuid4()))
        self.assertEqual(self.url_open(self.path).status_code, 403)
        self.post(403)

    def test_strict_form_and_authority(self):
        self.post(400, csrf_token=None)
        self.post(409, binding=str(uuid4()))
        for changes in ({'actor': 'someone'}, {'scope': 'company'}, {'action': 'other'},
                        {'revision': '-1'}, {'revision': ['0', '1']}, {'restore_revision': '1'},
                        {'action': 'restore', 'widgets': None}):
            self.post(400, **changes)
        for widgets in (None, '[]', 'null', '{}', 'not-json', '[true]', '[[1]]',
                        '["goals","goals"]', '["drafts"]'):
            self.post(400, widgets=widgets)
        for context in (None, {}, {'canPublish': 1}, {'canPublish': False}):
            self.context.return_value = context
            self.post(403, scope='team')
        self.context.return_value = {'canPublish': True}
        state = self.post(scope='team')
        self.assertTrue(state['canPublish'])
        self.assertEqual(state['team']['revision'], 1)
        self.assertEqual(state['personal']['revision'], 0)
        self.context.return_value = None
        self.post(403, scope='team', revision='1', action='reset', widgets=None)
