# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
import base64
from contextlib import contextmanager

from odoo import Command
from odoo.exceptions import AccessDenied, AccessError, MissingError, UserError
from odoo.tests import tagged
from odoo.tools import config as odoo_config

from odoo.addons.layi_agent_interaction.models import broker as transport

from .common import AGENT, APPLICATION, COMPANY, OTHER_AGENT, PROJECT, RUN, TASK, InteractionFixture, broker


@tagged('post_install', '-at_install')
class TestInteractionAuthorization(InteractionFixture):
    def test_direct_sales_panel_requires_scoped_record_and_interaction_group(self):
        reader = self.env['res.users'].create({
            'name': 'Panel reader', 'login': 'panel-reader@example.invalid',
            'company_id': self.company.id, 'company_ids': [Command.set(self.company.ids)],
            'group_ids': [Command.set([self.env.ref('base.group_user').id,
                                       self.env.ref('layi_workspace_auth.group_sales_overview').id])],
        })
        mapping = self.env['layi.workspace.mapping'].create({
            'native_user_id': reader.id, 'actor_user_id': 'fixture-panel',
            'native_database_ref': 'e828cf6f-ea00-4da4-915d-e0510509c726',
            'company_id': self.company.id, 'application_id': APPLICATION,
            'service_key': 'sales', 'mapped_roles': ['browse'],
        }).with_user(reader).with_context(allowed_company_ids=self.company.ids)
        registry = self.env['layi.scope.registry'].create({
            'registry_ref': RUN, 'operation': 'crm.contacts.read', 'db_uuid': mapping.native_database_ref,
            'application_id': APPLICATION, 'service_id': TASK, 'service_key': 'sales',
            'company_uuid': COMPANY, 'binding_type': 'direct_company', 'actor_id': 'fixture-panel',
        })
        lead = self.env['crm.lead'].create({
            'name': 'Scoped opportunity', 'type': 'opportunity', 'company_id': self.company.id,
            'layi_registry_ref': RUN, 'layi_company_uuid': COMPANY, 'layi_binding_type': 'direct_company',
        })
        panel = mapping.env['layi.agent.interaction']._sales_panel
        with self.fixture_context(), config_options({
            'layi.agent.interaction.project_uuid': None,
            'layi_workspace_auth.native_database_ref': mapping.native_database_ref,
            'layi_workspace_auth.scope_registry_ref': RUN, 'layi_workspace_auth.service_binding_id': TASK,
        }):
            with self.assertRaises(AccessDenied):
                panel(mapping, lead.id, {'intent': 'catalog'})
            reader.group_ids = [Command.link(self.env.ref('layi_agent_interaction.group_layi_agent_interaction').id)]
            with self.assertRaises(AccessError):
                lead.with_user(reader).check_access('read')
            with self.assertRaises(AccessDenied):
                panel(mapping, self.lead.id, {'intent': 'catalog'})
            with self.assertRaises(AccessDenied):
                panel(mapping, lead.id, {'intent': 'catalog', 'model': 'res.partner'})
            self.assertFalse(broker.calls)
            catalog = panel(mapping, lead.id, {'intent': 'catalog'})
            self.assertEqual(catalog['workers'][0]['agent_uid'], AGENT)
            sender = broker.calls[-1][1]['worker']
            self.assertEqual(sender['sender_mapping_id'], reader.id)
            self.assertEqual(sender['native_database_uuid'], mapping.native_database_ref)
            self.assertIsNone(sender['project_uuid'])
            ask = {'intent': 'open', 'agent_uid': AGENT, 'prompt': 'Research this opportunity'}
            with self.assertRaises(AccessDenied):
                panel(mapping, lead.id, dict(ask, agent_uid=TASK))
            opened = panel(mapping, lead.id, ask)
            self.assertEqual(broker.calls[-1][1]['prompt'], ask['prompt'])
            self.assertEqual(opened['recording'], {'model': 'crm.lead', 'id': lead.id})
            ref = {'conversation_id': opened['conversation_id'], 'agent_uid': AGENT}
            self.assertEqual(panel(mapping, lead.id, {'intent': 'catalog'})['existing'], ref)
            with self.assertRaises(AccessDenied):
                panel(mapping, lead.id, dict(ref, intent='history', agent_uid=OTHER_AGENT))
            panel(mapping, lead.id, dict(ref, intent='history'))
            current = panel(mapping, lead.id, dict(ref, intent='current'))
            self.assertTrue(current['pending_input'])
            answer = dict(ref, intent='send', prompt='This quarter', input_id=broker.pending_id, generation='1')
            with self.assertRaises(AccessDenied):
                panel(mapping, lead.id, dict(answer, generation='2'))
            broker.send_sequence = current['next_seq']
            sent = panel(mapping, lead.id, answer)
            self.assertFalse(sent['pending_input'])
            self.assertEqual(broker.calls[-1][0], 'send')
            registry.revoked = True
            count = len(broker.calls)
            with self.assertRaises(AccessDenied):
                panel(mapping, lead.id, dict(ref, intent='current'))
            self.assertEqual(len(broker.calls), count)

    def test_default_disabled_is_honest_and_not_a_conversation(self):
        if 'layi.workspace.mapping' not in self.env.registry:
            self.skipTest('Optional workspace mapping is absent on the isolated standalone suite.')
        self.create_mapping('fixture-disabled-owner')
        state = self.facade._current_intent(self.open_intent())
        self.assertEqual(state['state'], 'pending_ui_adaptation')
        self.assertIsNone(state['conversation_id'])
        self.assertEqual(state['messages'], [])
        self.assertEqual(self.env['layi.worker.interaction.conversation'].search_count([]), 0)

    def test_unsupported_model_id_substitution_and_unknown_fields_denied(self):
        for recording in (
            {'model': 'res.users', 'id': self.user.id},
            {'model': 'ir.actions.server', 'id': 1},
            {'model': 'crm.lead', 'id': '1'},
        ):
            with self.assertRaises(AccessDenied):
                self.facade._current_intent({'intent': 'open', 'recording': recording})
        for field in ('agentUid', 'agentID', 'agent_id', 'runId', 'databaseRef', 'projectId', 'context'):
            with self.assertRaises(AccessDenied):
                self.facade._current_intent({**self.open_intent(), field: 'untrusted-selector'})
        with self.assertRaises(UserError):
            self.facade._current_intent({**self.open_intent(), 'prompt': None})

    def test_company_record_and_conversation_record_cannot_be_substituted(self):
        self.create_mapping('wrong-company-owner')
        with config_options({'layi.agent.interaction.company_uuid': COMPANY, 'layi.agent.interaction.application_uuid': APPLICATION, 'layi.agent.interaction.project_uuid': PROJECT}):
            with self.assertRaises((MissingError, AccessError, AccessDenied)):
                self.facade._current_intent(self.open_intent(self.other_partner))
            with self.assertRaises((AccessError, AccessDenied)):
                self.facade.with_context(allowed_company_ids=[self.other_company.id])._current_intent(self.open_intent())

    def create_mapping(self, actor, user=None):
        values = {
            'native_user_id': (user or self.user).id, 'actor_user_id': actor,
            'native_database_ref': 'e828cf6f-ea00-4da4-915d-e0510509c726',
            'company_id': self.company.id, 'application_id': APPLICATION,
            'service_key': 'sales', 'customer_project_id': PROJECT,
            'mapped_roles': ['browse', 'operate'],
        }
        return self.env['layi.workspace.mapping'].create(values)

    def fixture_context(self):
        return config_options({
            'layi.agent.interaction.adapter': 'fixture',
            'layi.agent.interaction.fixture_broker': True,
            'layi.agent.interaction.company_uuid': COMPANY,
            'layi.agent.interaction.project_uuid': PROJECT,
            'layi.agent.interaction.application_uuid': APPLICATION,
            'layi.agent.interaction.service_worker_path': '/layi/internal/odoo/sales-account-research/worker',
        })

    def enable_conversation(self):
        if 'layi.workspace.mapping' not in self.env.registry:
            self.skipTest('Optional workspace mapping is absent on isolated standalone suite.')
        mapping = self.env['layi.workspace.mapping'].create({
            'native_user_id': self.user.id, 'actor_user_id': 'fixture-sales-human',
            'native_database_ref': 'e828cf6f-ea00-4da4-915d-e0510509c726',
            'company_id': self.company.id, 'application_id': APPLICATION,
            'service_key': 'sales', 'customer_project_id': PROJECT,
            'mapped_roles': ['browse', 'operate'],
        })
        return mapping

    def test_other_user_cannot_access_owner_conversation(self):
        self._fixture_cm = self.fixture_context()
        self._fixture_cm.__enter__()
        self.addCleanup(self._fixture_cm.__exit__, None, None, None)
        self.enable_conversation()
        state = self.facade._current_intent(self.open_intent())
        self.assertEqual(state['agent_uid'], AGENT)
        other = self.env['res.users'].create({
            'name': 'Second bounded employee', 'login': 'second-bounded@layi.test',
            'company_id': self.company.id, 'company_ids': [Command.link(self.company.id)],
            'group_ids': [Command.set([
                self.env.ref('base.group_user').id,
                self.env.ref('layi_workspace_auth.group_layi_workspace_browse').id,
                self.env.ref('layi_workspace_auth.group_layi_workspace_operate').id,
                self.env.ref('sales_team.group_sale_salesman').id,
                self.env.ref('layi_agent_interaction.group_layi_agent_interaction').id,
            ])],
        })
        self.env['layi.workspace.mapping'].create({
            'native_user_id': other.id, 'actor_user_id': 'fixture-sales-other-human',
            'native_database_ref': 'e828cf6f-ea00-4da4-915d-e0510509c726',
            'company_id': self.company.id, 'application_id': APPLICATION,
            'service_key': 'sales', 'customer_project_id': PROJECT,
            'mapped_roles': ['browse', 'operate'],
        })
        with self.assertRaises(AccessDenied):
            self.facade.with_user(other)._current_intent({
                'intent': 'history', 'conversation_id': state['conversation_id'],
                'recording': {'model': 'res.partner', 'id': self.partner.id}, 'agent_uid': AGENT, 'since_seq': 0, 'prompt': '',
            })

    def test_owner_conservative_record_and_transport_validation(self):
        self._fixture_cm = self.fixture_context()
        self._fixture_cm.__enter__()
        self.addCleanup(self._fixture_cm.__exit__, None, None, None)
        self.create_mapping('fixture-owner-unique')
        state = self.facade._current_intent(self.open_intent())
        original = dict(broker.calls[0][1]) if broker.calls else {}
        for denied in ('agentUid', 'agentID', 'agent_id', 'runId', 'databaseRef', 'projectId', 'password', 'secret', 'cookie'):
            self.assertNotIn(denied, original)
        self.assertEqual(original['agent_uid'], AGENT)
        self.assertEqual(broker.calls[0][1]['agent_uid'], AGENT)
        self.assertEqual(state['agent_uid'], AGENT)
        self.assertEqual(original['worker']['application_uuid'], APPLICATION)
        self.assertEqual(original['worker']['project_uuid'], PROJECT)
        self.assertEqual(original['worker']['company_uuid'], COMPANY)
        self.assertNotIn('layi_workspace_auth.relay_secret', original)
        self.assertNotIn('mapped_roles', original['worker'])
        row = self.env['layi.worker.interaction.conversation'].with_user(self.user).search([
            ('conversation_id', '=', state['conversation_id']),
        ])
        with self.assertRaises(AccessDenied):
            row.write({'record_id': self.lead.id})
        with self.assertRaises(AccessDenied):
            row.write({'project_uuid': '82998fde-d55f-4b7f-9f77-706ea1c765ad'})
        with self.assertRaises(AccessDenied):
            row.write({'agent_uid': OTHER_AGENT})
        with self.assertRaises(AccessDenied):
            self.facade._current_intent(self.open_intent() | {'agent_uid': OTHER_AGENT})
        broker.mode = 'wrong_agent'
        with self.assertRaises(AccessDenied):
            self.facade._current_intent({'intent': 'history', 'recording': self.open_intent()['recording'], 'conversation_id': row.conversation_id, 'agent_uid': AGENT, 'since_seq': 0, 'prompt': ''})
        broker.mode = 'open'
        row.invalidate_recordset(['record_id'])
        with self.assertRaises((AccessError, AccessDenied)):
            self.facade._current_intent({
                'intent': 'send', 'recording': self.open_intent(self.second_partner)['recording'],
                'conversation_id': row.conversation_id, 'agent_uid': AGENT, 'prompt': 'Change the subject',
            })
        broker.mode = 'wrong_id'
        with self.assertRaises(AccessDenied):
            self.facade._current_intent({
                'intent': 'history', 'recording': {'model': 'res.partner', 'id': self.partner.id},
                'conversation_id': row.conversation_id, 'since_seq': 0, 'prompt': '', 'agent_uid': AGENT,
            })

    def test_missing_mapping_and_disabled_backend_sent_and_composer(self):
        with config_options({
            'layi.agent.interaction.adapter': 'fixture', 'layi.agent.interaction.fixture_broker': True,
            'layi.agent.interaction.company_uuid': COMPANY,
            'layi.agent.interaction.project_uuid': PROJECT,
            'layi.agent.interaction.application_uuid': APPLICATION,
        }):
            with self.assertRaises(AccessDenied):
                self.facade._current_intent(self.open_intent())
        if 'layi.workspace.mapping' in self.env.registry:
            self.env['layi.workspace.mapping'].create({
                'native_user_id': self.user.id, 'actor_user_id': 'fixture-staff-only',
                'native_database_ref': 'e828cf6f-ea00-4da4-915d-e0510509c726',
                'company_id': self.company.id, 'application_id': APPLICATION,
                'service_key': 'sales', 'customer_project_id': PROJECT, 'mapped_roles': ['browse', 'operate'],
            })
        before = len(broker.calls)
        with self.assertRaises(AccessDenied):
            self.env['layi.interaction.broker']._dispatch('open', {})
        self.assertEqual(before, len(broker.calls))
        bad_schemas = [
            {'contract': 'layi.agent.interaction.v1', 'operation': 'open', 'conversation_id': 'x' * 16,
             'request_id': '4f2b6c53-911a-4f0f-b7f9-319956ac270c', 'state': 'active', 'next_seq': 0,
             'messages': [], 'labels': {}, 'authorization': 'Bearer cookie'},
            {'contract': 'layi.agent.interaction.v1', 'operation': 'open', 'conversation_id': 'x' * 16,
             'request_id': 'bad', 'state': 'active', 'next_seq': 0, 'messages': [], 'labels': {}},
        ]
        for bad_schema in bad_schemas:
            with self.assertRaises(AccessDenied):
                transport.decode_reply(transport._encode(bad_schema), 'open'.__len__() * 16384)


@tagged('post_install', '-at_install')
class TestInteractionTransport(InteractionFixture):
    def test_generic_facade_and_broker_methods_are_server_internal(self):
        for model_name, method_name in (
            ('layi.agent.interaction', '_current_intent'),
            ('layi.interaction.broker', '_dispatch'),
        ):
            self.assertTrue(getattr(type(self.env[model_name]), method_name)._api_private)

    def test_legitimate_action_and_open_send_cancel_since_seq(self):
        if 'layi.workspace.mapping' not in self.env.registry:
            self.skipTest('Optional workspace mapping is absent on isolated suite.')
        self.env['layi.workspace.mapping'].create({
            'native_user_id': self.user.id, 'actor_user_id': 'fixture-sales-worker-owner',
            'native_database_ref': 'e828cf6f-ea00-4da4-915d-e0510509c726',
            'company_id': self.company.id, 'application_id': APPLICATION,
            'service_key': 'sales', 'customer_project_id': PROJECT,
            'mapped_roles': ['browse', 'operate'],
        })
        with config_options({
            'layi.agent.interaction.adapter': 'fixture', 'layi.agent.interaction.fixture_broker': True,
            'layi.agent.interaction.company_uuid': COMPANY,
            'layi.agent.interaction.project_uuid': PROJECT,
            'layi.agent.interaction.application_uuid': APPLICATION,
            'layi.agent.interaction.service_worker_path': '/layi/internal/odoo/sales-account-research/worker',
        }):
            opened = self.facade._current_intent(self.open_intent())
            self.assertEqual(opened['state'], 'active')
            self.assertEqual(opened['conversation_id'], broker.calls[-1][1]['conversation_id'])
            sent = self.facade._current_intent({
                'intent': 'send', 'conversation_id': opened['conversation_id'],
                'recording': {'model': 'res.partner', 'id': self.partner.id},
                'prompt': 'Summarize this account.', 'agent_uid': AGENT,
            })
            self.assertEqual(sent['messages'][0]['content'], '<strong>Fixture raw assistant content</strong> plain text')
            self.assertEqual(sent['messages'][0]['role'], 'assistant')
            self.assertEqual(sent['parent_task']['taskLink']['path'], '/FIX/issues/FIX-1')
            self.assertTrue(sent['parent_task']['taskLink']['path'].startswith('/'))
            self.assertIn('taskLink', sent['parent_task'])
            broker.mode = 'open'
            waiting = self.facade._current_intent({'intent': 'current', 'conversation_id': opened['conversation_id'], 'agent_uid': AGENT})
            self.assertTrue(waiting['labels']['needsInput'])
            answered = self.facade._current_intent({'intent': 'send', 'recording': opened['recording'], 'conversation_id': opened['conversation_id'], 'agent_uid': AGENT, 'prompt': 'Current answer'})
            self.assertEqual(answered['state'], 'pending')
            self.assertFalse(answered['labels']['needsInput'])
            self.assertEqual(sent['next_seq'], 2)
            broker.mode = 'history'
            history = self.facade._current_intent({'intent': 'history', 'since_seq': sent['next_seq'],
                'conversation_id': opened['conversation_id'], 'recording': {'model': 'res.partner', 'id': self.partner.id}, 'prompt': '', 'agent_uid': AGENT})
            self.assertEqual(history['messages'], [])
            self.assertEqual(broker.calls[-1][1]['since_seq'], 2)
            closed = self.facade._current_intent({
                'intent': 'cancel', 'conversation_id': opened['conversation_id'],
                'recording': {'model': 'res.partner', 'id': self.partner.id}, 'prompt': '', 'agent_uid': AGENT,
            })
            self.assertEqual(closed['state'], 'cancelled')
            self.assertNotIn('prompt', broker.calls[0][1])
        action = self.env.ref('layi_agent_interaction.action_layi_sales_account_research')
        self.assertEqual(action.target, 'new')
        self.assertEqual(action.tag, 'layi_agent_interaction.account_research')
        self.assertIn('active_model', self.env['ir.ui.view'].browse(self.env.ref('layi_agent_interaction.crm_lead_form_layi_agent_interaction').id).arch)

    def test_catalog_current_normalized_fields_and_direct_target(self):
        self.enable_conversation()
        with config_options({'layi.agent.interaction.project_uuid': None}):
            self.assertIsNone(self.facade._target()[1])
        with config_options({'layi.agent.interaction.adapter': 'fixture', 'layi.agent.interaction.fixture_broker': True, 'layi.agent.interaction.company_uuid': COMPANY, 'layi.agent.interaction.application_uuid': APPLICATION, 'layi.agent.interaction.project_uuid': PROJECT}):
            catalog = self.facade._current_intent({'intent': 'catalog', 'recording': self.open_intent()['recording']})
            self.assertEqual(next(worker for worker in catalog['workers'] if worker['agent_uid'] == AGENT)['worker_user_label'], 'Current Sales staff')
            self.assertNotIn('password', catalog['workers'][0])
            opened = self.facade._current_intent(self.open_intent())
            self.assertEqual(broker.calls[-1][1]['worker']['project_uuid'], PROJECT)
            self.assertIsNone(transport.LayiInteractionBroker.project_or_none(False))
            self.assertIsNone(transport.LayiInteractionBroker.project_or_none(''))
            self.assertEqual(transport.LayiInteractionBroker.project_or_none(PROJECT), PROJECT)
            with self.assertRaises(AccessDenied):
                self.facade._current_intent(self.open_intent() | {'agent_uid': OTHER_AGENT})
            broker.mode = 'history'
            current = self.facade._current_intent({'intent': 'current', 'conversation_id': opened['conversation_id'], 'agent_uid': AGENT})
            self.assertEqual(current['agent_uid'], AGENT)
            self.assertEqual(current['recording'], self.open_intent()['recording'])
            self.assertIn('needsInput', current['labels'])
            self.assertEqual(current['parent_task']['id'], TASK)
            self.assertEqual(current['parent_task']['taskLink']['path'], '/FIX/issues/FIX-1')
            self.assertEqual(current['state'], 'pending')

    def test_transport_requires_signatures_fixed_https_and_no_cookie(self):
        key = base64.b64encode(b'fixture-key-not-live-32-bytes-long000').decode()
        with config_options({
            'layi.agent.interaction.http_signature_key': key,
            'layi.agent.interaction.http_allowed_host': 'broker.invalid',
            'layi.agent.interaction.http_endpoint': 'https://broker.invalid',
            'layi.agent.interaction.service_worker_path': '/layi/internal/odoo/sales-account-research/worker',
        }):
            self.assertEqual(self.env['layi.interaction.broker']._target()[0], 'https://broker.invalid')
            self.assertEqual(transport.operation_url(self.env['layi.interaction.broker']._target(), 'catalog')[0], 'https://broker.invalid' + transport.SERVICE_WORKER_BASE + '/catalog')
        with config_options({'layi.agent.interaction.http_endpoint': 'http://broker.invalid'}):
            with self.assertRaises(AccessDenied):
                self.env['layi.interaction.broker']._target()


@contextmanager
def config_options(values):
    previous = {key: odoo_config.get(key) for key in values}
    try:
        for key, value in values.items():
            odoo_config[key] = value
        yield
    finally:
        for key, value in previous.items():
            odoo_config[key] = value
