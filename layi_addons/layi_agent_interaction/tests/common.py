# SPDX-License-Identifier: LGPL-3.0-or-later
from contextlib import contextmanager

from odoo import Command
from odoo.tests import TransactionCase


COMPANY = '41b4e461-32d9-4385-89c3-95524ae5cd31'
PROJECT = '8274c9a9-81c4-48ba-9264-3f09ad1526eb'
APPLICATION = 'afbe3ba4-4161-4a4e-821b-4bfbf52a92a1'
AGENT = 'a926fe5e-df09-4659-9612-13fbea068b32'
OTHER_AGENT = '57a10bb8-a9e7-45de-bf7b-8eb0092ccf74'
TASK = '1e025c97-f28b-4098-b831-08b371b379d9'
RUN = 'a8476aaa-f131-40c1-996a-c6a6d8a3340d'


class FixtureBroker:
    calls = []
    mode = 'open'
    last_pending = None
    pending_id = '7ba22e5e-7e4a-4f71-85ef-771bbad91b03'
    task_context = None
    send_sequence = 1

    def reset(self):
        type(self).calls = []
        type(self).mode = 'open'
        type(self).last_pending = None
        type(self).pending_id = '7ba22e5e-7e4a-4f71-85ef-771bbad91b03'
        type(self).send_sequence = 0
        type(self).task_context = None

    def invoke(self, operation, envelope):
        """Direct function callback, enabled by fixture CLI config only."""
        self.calls.append((operation, envelope.copy()))
        assert 'agentUid' not in envelope
        if operation == 'catalog':
            assert 'agent_uid' not in envelope
        else:
            assert envelope['agent_uid'] in {AGENT, OTHER_AGENT}
        assert not any(key in envelope for key in ('runId', 'databaseRef', 'projectId'))
        assert not any('token' in key.lower() or 'cookie' in key.lower() for key in envelope)
        assert envelope.get('service_worker_path', '/layi/internal/odoo/sales-account-research/worker-service') == '/layi/internal/odoo/sales-account-research/worker-service'
        assert envelope['recording']['model'] in ('crm.lead', 'res.partner')
        if operation == 'catalog':
            return {
                'contract': envelope['contract'], 'operation': 'catalog',
                'workers': [
                    {'workerId': AGENT, 'displayName': 'Fixture Research Specialist', 'shortRole': 'Current Sales staff',
                     'conversationStateCount': 1 if self.mode == 'history' else None, 'needsInput': None},
                    {'workerId': OTHER_AGENT, 'displayName': 'Another assigned worker', 'needsInput': None},
                ],
            }
        if self.mode == 'wrong_agent':
            agent_uid = OTHER_AGENT if envelope['agent_uid'] == AGENT else AGENT
        else:
            agent_uid = envelope['agent_uid']
        if self.mode == 'wrong_id':
            conversation_id = 'wrong_conversation_abcdefghijkl'
        else:
            conversation_id = envelope['conversation_id']
        request_id = envelope['request_id']
        if self.mode == 'wrong_request':
            request_id = '4f2b6c53-911a-4f0f-b7f9-319956ac270c'
        assert all('password' not in key and 'secret' not in key for key in envelope)
        seq = self.send_sequence
        messages = []
        if operation in {'history', 'current', 'cancel'}:
            seq = max(self.send_sequence, 2)
        elif operation == 'open':
            seq = 0
            messages = []
        elif operation == 'send':
            # Each accepted fixture operation creates a real distinct event.
            self.send_sequence += 2
            messages = [
                {'seq': self.send_sequence, 'role': 'assistant', 'content': '<strong>Fixture raw assistant content</strong> plain text', 'request_id': request_id},
            ]
            seq = self.send_sequence
        state = {'open': 'active', 'send': 'pending', 'cancel': 'cancelled', 'history': 'pending', 'current': 'pending'}[operation]
        activities = [{'seq': 2, 'label': 'Requested information', 'summary': 'Fixture needs input'}] if operation in {'history', 'current'} else []
        has_task = bool(self.task_context)
        if self.mode == 'open' and operation == 'open':
            parent_task = {'id': TASK, 'run_id': RUN, 'job_id': 1000, 'taskLink': {'path': '/FIX/issues/FIX-1'}}
            self.task_context = parent_task
        elif has_task:
            parent_task = self.task_context
        elif operation in {'open', 'send'}:
            parent_task = {'id': TASK, 'run_id': RUN, 'job_id': 1000, 'taskLink': {'path': '/FIX/issues/FIX-1'}}
            self.task_context = parent_task
        else:
            parent_task = None
        pending = {'id': self.pending_id, 'generation': 1} if operation == 'current' and self.pending_id else None
        answered_input = self.last_pending
        if operation == 'send':
            pending = answered_input
            activities = [{'seq': seq, 'label': 'Current answer', 'summary': 'No pending input is currently identified'}]
        if operation == 'send' and answered_input:
            self.last_pending = None
            self.pending_id = None
        if operation == 'current':
            self.last_pending = pending
        if self.mode == 'pending':
            state = 'pending'
        return {
            'contract': envelope['contract'], 'operation': operation,
            'conversation_id': conversation_id, 'request_id': request_id, 'state': state,
            'next_seq': seq, 'messages': messages, 'agent_uid': agent_uid, 'attempt': 1, 'pending_input': pending,
            'execution_state': 'waiting_on_user' if pending else 'running' if state in {'active', 'pending', 'pending_close'} else 'stopped',
            'summary': 'Fixture summary', 'activities': activities, 'parent_task': parent_task,
            'labels': {'title': 'Synthetic broker test', 'memberLabel': 'Fixture mapping accepted',
                       'worker_id': agent_uid, 'worker_name': 'Fixture Research Specialist',
                       'worker_user_label': 'Current Sales staff', 'needsInput': pending is not None},
        }


broker = FixtureBroker()


def fixture_broker(operation, envelope):
    return broker.invoke(operation, envelope)


class InteractionFixture(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from .test_interaction import config_options

        cls.config = config_options({
            'layi.agent.interaction.company_uuid': COMPANY,
            'layi.agent.interaction.application_uuid': APPLICATION,
            'layi.agent.interaction.project_uuid': PROJECT,
            'layi.agent.interaction.adapter': 'disabled',
            'layi.agent.interaction.fixture_broker': False,
        })
        cls.config.__enter__()
        cls.company = cls.env.ref('base.main_company')
        if 'layi_company_uuid' in cls.company._fields:
            cls.company.layi_company_uuid = COMPANY
        groups = [cls.env.ref('base.group_user').id]
        groups += [
            cls.env.ref('layi_workspace_auth.group_layi_workspace_browse').id,
            cls.env.ref('layi_workspace_auth.group_layi_workspace_operate').id,
            cls.env.ref('layi_agent_interaction.group_layi_agent_interaction').id,
            cls.env.ref('sales_team.group_sale_salesman').id,
        ]
        cls.user = cls.env['res.users'].create({
            'name': 'Bounded staff fixture', 'login': 'bounded-staff-only@layi.test',
            'company_id': cls.company.id,
            'company_ids': [Command.link(cls.company.id)],
            'group_ids': [Command.set(groups)],
        })
        if 'layi_registry_ref' in cls.env['res.partner']._fields:
            scope = {
                'layi_registry_ref': '2b40f727-f1f3-4006-b8d0-278950e06581',
                'layi_customer_project_id': PROJECT, 'layi_company_uuid': COMPANY,
                'layi_binding_type': 'reseller_project',
            }
        else:
            scope = {}
        cls.partner = cls.env['res.partner'].create({**scope, 'name': 'A bounded account', 'company_id': cls.company.id, 'user_id': cls.user.id, 'parent_id': False})
        cls.second_partner = cls.env['res.partner'].create({
            **scope, 'name': 'Second independently bound account',
            'company_id': cls.company.id, 'user_id': cls.user.id, 'parent_id': False,
        })
        cls.lead = cls.env['crm.lead'].create({
            **scope, 'name': 'Bounded opportunity', 'type': 'opportunity',
            'company_id': cls.company.id, 'partner_id': cls.partner.id,
            'user_id': cls.user.id,
        })
        cls.partner.user_id = cls.user
        other_owner = cls.env['res.partner'].with_context(lang='en_US').create({
            **({**scope, 'layi_company_uuid': '82998fde-d55f-4b7f-9f77-706ea1c765ad'} if scope else {}),
            'name': 'Other company account', 'company_id': False, 'lang': 'en_US',
        })
        cls.other_company = cls.env['res.company'].with_context(lang='en_US').create({
            'name': 'Other company only', 'partner_id': other_owner.id,
            **({'layi_company_uuid': '82998fde-d55f-4b7f-9f77-706ea1c765ad'} if 'layi_company_uuid' in cls.company._fields else {}),
        })
        cls.other_partner = cls.env['res.partner'].create({
            **({**scope, 'layi_company_uuid': '82998fde-d55f-4b7f-9f77-706ea1c765ad'} if scope else {}),
            'name': 'Other company account', 'company_id': cls.other_company.id,
        })
        cls.facade = cls.env['layi.agent.interaction'].with_user(cls.user)
        broker.calls.clear()
        broker.mode = 'open'

    def setUp(self):
        super().setUp()
        broker.reset()

    def enable_conversation(self, actor='fixture-sales-human', project=PROJECT):
        return self.env['layi.workspace.mapping'].create({
            'native_user_id': self.user.id, 'actor_user_id': actor,
            'native_database_ref': 'e828cf6f-ea00-4da4-915d-e0510509c726',
            'company_id': self.company.id, 'application_id': APPLICATION,
            'service_key': 'sales', 'customer_project_id': project,
            'mapped_roles': ['browse', 'operate'],
        })

    def open_intent(self, recording=None):
        recording = recording or self.partner
        return {'intent': 'open', 'recording': {'model': recording._name, 'id': recording.id}, 'agent_uid': AGENT}
