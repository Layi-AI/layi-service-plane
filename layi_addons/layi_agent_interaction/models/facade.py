# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
import uuid

from odoo import _, api, models
from odoo.exceptions import AccessDenied, MissingError, UserError

from .broker import SERVICE_WORKER_BASE, VERSION, config_value
from .conversation import RECORD_MODELS, opaque_id, project_or_none, uuid4


def operation_not_replay(reply):
    return reply['operation'] in {'send', 'cancel'}


class LayiAgentInteraction(models.AbstractModel):
    _name = 'layi.agent.interaction'
    _description = 'Only the named Sales Account Research record intent'

    @api.private
    def _current_intent(self, raw):
        intent, data = self._input(raw)
        if intent == 'catalog':
            self._validate_staff()
            binding = self._binding(data['recording'], purpose='browse')
            return self.env['layi.worker.catalog']._workers(binding)
        if intent == 'current':
            self._validate_staff()
            # A pure current-state read needs no recording. It rechecks the
            # original owner, mapping and scope before dispatching "current".
            conversation = self.env['layi.worker.interaction.conversation'].search([
                ('conversation_id', '=', data['conversation_id']), ('owner_id', '=', self.env.user.id),
                ('agent_uid', '=', data['agent_uid']),
            ], limit=2)
            if len(conversation) != 1:
                raise AccessDenied(_('No single owned current worker interaction.'))
            binding = self._binding({'model': conversation.record_model, 'id': conversation.record_id})
            conversation._check_owner_scope(binding['mapping'], binding['record'])
            return self._invoke('current', binding, conversation, {'since_seq': 0})
        if intent == 'open':
            return self._open(data['recording'], data['agent_uid'])
        binding = self._binding(data['recording'], purpose='browse')
        conversation = self._owned(binding, data['conversation_id'], data['agent_uid'])
        intent_data = {key: value for key, value in data.items() if key == 'prompt'}
        if intent == 'history':
            intent_data['since_seq'] = data['since_seq']
        return self._invoke(intent, binding, conversation, intent_data)

    def _input(self, raw):
        if not isinstance(raw, dict) or raw.get('intent') not in {'open', 'send', 'cancel', 'history', 'current', 'catalog'}:
            raise UserError(_('A named open/send/cancel/history/current/catalog intent is required.'))
        intent = raw['intent']
        recording = None if intent == 'current' else raw.get('recording')
        if (intent == 'current' and set(raw) != {'intent', 'conversation_id', 'agent_uid'}
                or intent == 'catalog' and set(raw) != {'intent', 'recording'}):
            raise AccessDenied(_('Current and catalog requests accept only their documented fields.'))
        if (intent != 'current' and (not isinstance(recording, dict) or set(recording) != {'model', 'id'}
                or recording['model'] not in RECORD_MODELS)):
            raise AccessDenied(_('Only a saved crm.lead or res.partner record is allowed.'))
        if intent != 'current' and (type(recording['id']) is not int or not 1 <= recording['id'] <= 2**31 - 1):
            raise AccessDenied(_('The recording must have one positive numeric ID.'))
        if (intent not in {'catalog', 'current'} and
                (not isinstance(raw.get('prompt', ''), str) or len(raw.get('prompt', '').encode('utf-8')) > 16000)):
            raise UserError(_('Research prompt must be bounded plain text.'))
        prompt = raw.get('prompt', '').strip()
        agent_uid = raw.get('agent_uid')
        if intent == 'catalog' and any(key in raw for key in ('agent_uid', 'agentUid', 'agentID', 'id', 'shortRole')):
            raise AccessDenied(_('Browser catalog is not a worker-directory query filter.'))
        if intent != 'catalog' and not uuid4(agent_uid):
            raise AccessDenied(_('Only the documented lowercase UUIDv4 agent_uid may select an assigned worker.'))
        expected = {
            'open': {'intent', 'recording', 'agent_uid'},
            'catalog': {'intent', 'recording'},
            'current': {'intent', 'conversation_id', 'agent_uid'},
            'send': {'intent', 'recording', 'conversation_id', 'agent_uid', 'prompt'},
            'cancel': {'intent', 'recording', 'conversation_id', 'agent_uid', 'prompt'},
            'history': {'intent', 'recording', 'conversation_id', 'agent_uid', 'prompt', 'since_seq'},
        }[intent]
        if 'prompt' in raw and intent == 'open':
            expected.add('prompt')
        if set(raw) != expected:
            raise AccessDenied(_('Unexpected interaction request field; use only the documented agent_uid input.'))
        if intent == 'send' and not prompt:
            raise UserError(_('Enter a Sales research question before sending.'))
        cid = raw.get('conversation_id')
        if intent not in {'open', 'catalog'} and not opaque_id(cid):
            raise AccessDenied(_('A validated local conversation ID is required.'))
        if intent == 'history':
            since = raw.get('since_seq')
            if type(since) is not int or not 0 <= since <= 2**31 - 1:
                raise UserError(_('History since_seq must be a non-negative bounded integer.'))
        else:
            since = 0
        return intent, {
            'recording': recording, 'prompt': raw.get('prompt', ''), 'conversation_id': cid,
            'since_seq': since, 'agent_uid': agent_uid,
        }

    def _validate_staff(self):
        user = self.env.user
        if (self.env.su or user.id != self.env.uid or not user.active or user.share
                or not user.has_group('base.group_user')
                or user.has_group('base.group_system') or user.has_group('base.group_erp_manager')
                or len(user.company_ids) != 1 or not user.has_group('layi_agent_interaction.group_layi_agent_interaction')):
            raise AccessDenied(_('Only one-company, active, non-sharing, nonadmin staff can research an account.'))
        return user

    def _mapping(self, company, project, application, purpose='browse'):
        user = self._validate_staff()
        if 'layi.workspace.mapping' not in self.env.registry:
            raise AccessDenied(_('Native workspace staff mapping is not installed.'))
        mappings = user.env['layi.workspace.mapping'].with_context(active_test=False).search([
            ('native_user_id', '=', user.id), ('company_id', '=', company.id),
            ('application_id', '=', application), ('customer_project_id', '=', project or False),
            ('service_key', '=', 'sales'), ('active', '=', True),
        ], limit=2)
        if len(mappings) != 1:
            raise AccessDenied(_('No exact current Sales workspace mapping/membership.'))
        mapped_user, mapped_company = mappings.with_user(user).sudo(False)._validate_grants('sales', purpose)
        if mapped_user != user or mapped_company != company:
            raise AccessDenied(_('Native workspace mapping must match current staff and company.'))
        return mappings

    def _target(self):
        company_uuid = config_value(self.env, 'company_uuid')
        application = config_value(self.env, 'application_uuid')
        project = config_value(self.env, 'project_uuid')
        project = project or None
        if not uuid4(company_uuid) or not uuid4(application) or not uuid4(project, nullable=True):
            raise AccessDenied(_('Install-time Sales interaction company/application and nullable direct project are not configured.'))
        companies = self.env['res.company'].with_context(active_test=True).search([
            ('layi_company_uuid', '=', company_uuid),
        ], limit=2)
        if len(companies) != 1 or self.env.company != companies:
            raise AccessDenied(_('Current company does not match the configured known interaction company.'))
        return companies, project, application

    def _binding(self, recording, purpose='browse'):
        company, project, application = self._target()
        mapping = self._mapping(company, project, application, purpose)
        if application != mapping.application_id:
            raise AccessDenied(_('Configured installation does not match the mapped application.'))
        record = self.env[recording['model']].browse(recording['id'])
        record.check_field_access(record._fields['company_id'], 'read')
        record.check_access('read')
        if not record.exists() or record.company_id != company:
            raise MissingError(_('Record is not available in the exact current interaction company.'))
        return {'company': company, 'project': project, 'application': application, 'mapping': mapping, 'record': record}

    def _owned(self, binding, conversation_id, agent_uid=None):
        if not opaque_id(conversation_id):
            raise AccessDenied(_('Local conversation identifier is invalid.'))
        rows = self.env['layi.worker.interaction.conversation'].search([
            ('conversation_id', '=', conversation_id), ('owner_id', '=', self.env.user.id),
            ('record_model', '=', binding['record']._name), ('record_id', '=', binding['record'].id),
        ], limit=2)
        if len(rows) != 1:
            raise AccessDenied(_('Conversation is not owned by this user and recording.'))
        rows._check_owner_scope(binding['mapping'], binding['record'])
        if agent_uid is not None and rows.agent_uid != agent_uid:
            raise AccessDenied(_('Immutable interaction worker cannot be replaced or claimed by another worker.'))
        return rows

    def _envelope(self, operation, binding, conversation_id, values):
        mapping = binding['mapping']
        record = binding['record']
        return {
            'contract': VERSION, 'operation': operation, 'conversation_id': conversation_id,
            'request_id': values.pop('request_id'), 'agent_uid': values.pop('agent_uid'), 'service_worker_path': SERVICE_WORKER_BASE,
            'summary': values.pop('summary', ''),
            'worker': {
                'application_uuid': binding['application'], 'project_uuid': binding['project'],
                'company_uuid': mapping.company_id.layi_company_uuid,
                'actor_user_id': mapping.actor_user_id,
                # The trusted broker must itself validate the existing sender
                # mapping; only top-level agent_uid selects a catalog-approved worker.
                'native_database_uuid': mapping.native_database_ref,
                'sender_mapping_id': mapping.native_user_id.id,
            },
            'recording': {'model': record._name, 'id': record.id},
            **values,
        }

    def _invoke(self, operation, binding, conversation, values, replay=False):
        self.env.cr.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', [conversation.conversation_id])
        self._dispatch_state(conversation, operation)
        return self._read_current(binding, conversation, operation=operation, values=values, replay=replay)

    def _read_current(self, binding, conversation, operation='history', values=None, replay=True):
        values = values or {'since_seq': 0}
        envelope = self._envelope(operation, binding, conversation.conversation_id, {
            **values, 'request_id': conversation.broker_request_id if operation in {'current', 'history', 'cancel'} else str(uuid.uuid4()),
            'agent_uid': conversation.agent_uid,
        })
        replay = replay or operation == 'current'
        self.env.flush_all()
        reply = self.env['layi.interaction.broker']._dispatch(envelope['operation'], envelope)
        self._check_reply(reply, conversation, envelope['request_id'], replay)
        self._apply_reply(conversation, reply, operation)
        return self._state(conversation, reply, **self._reply_projection(reply))

    def _dispatch_state(self, conversation, operation):
        if operation == 'send' and conversation.state not in {'active', 'pending'}:
            raise UserError(_('Only an active or observed pending-input interaction accepts a prompt.'))
        if operation == 'send' and conversation.state == 'pending':
            if (not conversation.waiting_on_input or not conversation.pending_input_id
                    or not conversation.pending_generation or not conversation.parent_task_job_id
                    or conversation.answered_input_id == conversation.pending_input_id):
                raise UserError(_('Only the current observed worker input can be answered.'))
        if operation == 'cancel' and conversation.state not in {'active', 'pending'}:
            raise UserError(_('No active or pending worker interaction can be cancelled.'))
        if operation in {'send', 'cancel'}:
            conversation.check_access('write')


    def _open(self, recording, agent_uid):
        binding = self._binding(recording, purpose='browse')
        return self._open_bound(binding, recording, agent_uid)

    def _open_bound(self, binding, recording, agent_uid, prompt=None):
        self.env.cr.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', [
            f'{self.env.user.id}:{binding["record"]._name}:{binding["record"].id}',
        ])
        existing = self.env['layi.worker.interaction.conversation'].search([
            ('owner_id', '=', self.env.user.id), ('record_model', '=', binding['record']._name),
            ('record_id', '=', binding['record'].id),
        ], limit=2)
        if len(existing) > 1:
            raise AccessDenied(_('Ambiguous local interaction membership.'))
        if existing:
            # One current row per owner+record is intentional. A different
            # selected worker is a conflict, never a silent retarget/new run.
            if prompt is not None:
                raise AccessDenied(_('An interaction already exists. Refresh before replying.'))
            self._owned(binding, existing.conversation_id, agent_uid)
            return self._invoke('current', binding, existing, {'since_seq': 0})
        if config_value(self.env, 'adapter') in (None, '', 'disabled'):
            return self._pending('The private Sales research broker has not been enabled by deployment.', recording)
        conversation_id = str(uuid.uuid4())
        self.env.cr.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', [conversation_id])
        values = {'context': {'kind': 'sales_account_research'}, 'agent_uid': agent_uid, 'request_id': str(uuid.uuid4()),
                  'summary': f'Sales Account Research for authorized {recording["model"]} record.'}
        if prompt is not None:
            values['prompt'] = prompt
        envelope = self._envelope('open', binding, conversation_id, values)
        row = self.env['layi.worker.interaction.conversation'].create({
            'conversation_id': conversation_id, 'owner_id': self.env.user.id,
            'workspace_mapping_record_id': binding['mapping'].id,
            'company_id': binding['company'].id, 'company_uuid': binding['company'].layi_company_uuid,
            'project_uuid': project_or_none(binding['project']), 'application_uuid': binding['application'],
            'record_model': binding['record']._name, 'record_id': binding['record'].id,
            'agent_uid': agent_uid, 'broker_conversation_id': conversation_id,
            'broker_request_id': envelope['request_id'], 'state': 'pending', 'highest_seq': 0,
        })
        self.env.flush_all()
        reply = self.env['layi.interaction.broker']._dispatch('open', envelope)
        self._validate_new_reply(reply, envelope)
        self._apply_reply(row, reply, 'open')
        return self._state(row, reply, **self._reply_projection(reply))

    def _validate_new_reply(self, reply, envelope):
        if (reply['conversation_id'] != envelope['conversation_id'] or reply['request_id'] != envelope['request_id']
                or reply['agent_uid'] != envelope['agent_uid']):
            raise AccessDenied(_('Broker IDs do not match the newly created request.'))
        if reply['state'] not in {'pending', 'active'}:
            raise AccessDenied(_('A new broker conversation must be pending or active.'))
        request_ids = [message['request_id'] for message in reply['messages']]
        if any(request_id != envelope['request_id'] for request_id in request_ids):
            raise AccessDenied(_('Open-event request lineage does not match this request.'))

    def _check_reply(self, reply, conversation, request_id, replay=False):
        if (reply['conversation_id'] != conversation.conversation_id or reply['request_id'] != request_id
                or reply['agent_uid'] != conversation.agent_uid):
            raise AccessDenied(_('Broker returned a different conversation or request.'))
        if reply['next_seq'] < conversation.highest_seq:
            raise AccessDenied(_('Broker event sequence moved backward.'))
        allowed_requests = set(conversation.message_lineage or []) | {request_id}
        if any(message['request_id'] not in allowed_requests for message in reply['messages']):
            raise AccessDenied(_('Broker message lineage is not from this conversation.'))
        if any(message['seq'] <= conversation.highest_seq for message in reply['messages']) and reply['operation'] in {'send', 'cancel'}:
            raise AccessDenied(_('Broker returned an already-consumed event.'))

    def _apply_reply(self, row, reply, operation):
        task = reply['parent_task']
        if task is not None and (task['agent_uid'] != row.agent_uid or task['attempt'] != row.attempt):
            raise AccessDenied(_('Parent task lineage must match this immutable worker interaction.'))
        if row.parent_task_id and not task:
            raise AccessDenied(_('Current state must retain its known parent task lineage.'))
        if task is not None and operation in {'history', 'current', 'send', 'cancel'}:
            if row.parent_task_id and (row.parent_task_run_id != task['run_id']
                                      or row.parent_task_job_id and row.parent_task_job_id != task['job_id']):
                raise AccessDenied(_('Current observations cannot replace existing execution lineage.'))
        if row.parent_task_id and task:
            expected_path = row.parent_task_link
            if (row.parent_task_id != task['id'] or row.parent_task_run_id != task['run_id']
                    or expected_path != task['taskLink']['path']):
                raise AccessDenied(_('Parent task worker/run/path lineage cannot change.'))
            if row.parent_task_job_id not in {False, None, 0} and row.parent_task_job_id != task['job_id']:
                raise AccessDenied(_('Assigned parent job cannot be replaced by another job.'))
        lineage = list(row.message_lineage or [])
        if operation in {'open', 'send'} and reply['request_id'] not in lineage:
            lineage.append(reply['request_id'])
            if len(lineage) > 100:
                raise AccessDenied(_('Interaction request lineage is bounded.'))
        # Current/read observations use the durable conversation request
        # identity; no new run/execution request is minted by a refresh.
        next_request = reply['messages'][-1]['request_id'] if operation == 'send' and reply['messages'] else row.broker_request_id
        pending = reply['pending_input']
        if pending and pending['id'] == row.answered_input_id:
            raise AccessDenied(_('Already answered input cannot be offered again.'))
        if pending and operation not in {'open', 'current', 'history', 'send'}:
            raise AccessDenied(_('Pending input must be obtained from an authorized execution observation.'))
        if row.state == 'pending_close' and next_request != row.broker_request_id:
            raise AccessDenied(_('Existing pending request cannot be substituted in this native projection.'))
        values = {
            'message_lineage': lineage, 'attempt': reply['attempt'], 'execution_state': reply['execution_state'],
            'broker_request_id': next_request, 'state': reply['state'], 'highest_seq': reply['next_seq'],
            'last_status_text': 'Broker interaction state observed.', 'request_id': next_request,
        }
        if pending is not None and operation != 'send' and task is None:
            raise AccessDenied(_('Pending input requires the exact parent task lineage.'))
        if pending is not None and operation != 'send':
            if task is None or task['job_id'] is None:
                raise AccessDenied(_('Worker input requires an assigned task and job, not inferred readiness.'))
            values.update({
                'pending_input_id': pending['id'], 'pending_generation': pending['generation'],
                'waiting_on_input': True,
            })
        elif pending is None and operation != 'send':
            values.update({'pending_input_id': False, 'pending_generation': False, 'waiting_on_input': False})
        elif operation == 'send':
            if (row.state == 'pending' and row.pending_input_id
                    and (not pending or row.pending_input_id != pending['id']
                         or row.pending_generation != pending['generation']
                         or task is None or task['job_id'] is None)):
                raise AccessDenied(_('The observed pending-input request changed before the response was accepted.'))
            values.update({'answered_input_id': row.pending_input_id, 'waiting_on_input': False, 'pending_input_id': False, 'pending_generation': False})
        else:
            values.update({'waiting_on_input': pending is not None, 'pending_input_id': False, 'pending_generation': False})
        if task is not None:
            values.update({
                'parent_task_id': task['id'], 'parent_task_run_id': task['run_id'],
                'parent_task_job_id': task['job_id'], 'parent_task_link': task['taskLink']['path'],
            })
        row.with_context({'layi.agent.interaction.server_transition': True})._transition(values)

    @staticmethod
    def _reply_projection(reply):
        projection = {key: reply[key] for key in ('labels', 'messages', 'agent_uid', 'summary', 'parent_task', 'activities', 'attempt', 'execution_state')}
        projection['pending_input'] = reply['pending_input']
        if reply['operation'] not in {'current', 'history'}:
            projection['pending_input'] = None
            projection['labels'] = {**projection['labels'], 'needsInput': False}
        return projection


    def _state(self, row, reply, **extra):
        extra = self._reply_projection(reply)
        extra['next_seq'] = row.highest_seq
        if reply['operation'] == 'send':
            extra['labels'] = dict(extra['labels'])
            extra['labels']['needsInput'] = False
            extra['pending_input'] = None
        return {
            'contract': VERSION, 'conversation_id': row.conversation_id,
            'recording': {'model': row.record_model, 'id': row.record_id},
            'agent_uid': row.agent_uid, 'summary': '', 'parent_task': None, 'activities': [],
            'pending_input': None, 'attempt': 1, 'execution_state': None,
            'state': reply['state'], 'next_seq': row.highest_seq if row.highest_seq > 0 else reply.get('next_seq'),
            'labels': {'title': 'Sales Account Research', 'memberLabel': 'Authorized native staff', 'worker_id': row.agent_uid, 'worker_name': row.agent_uid, 'worker_user_label': None, 'needsInput': False},
            'messages': [],
            **extra,
        }

    def _pending(self, reason, recording):
        return {
            'contract': VERSION, 'conversation_id': None,
            'recording': {'model': recording['model'], 'id': recording['id']},
            'agent_uid': None, 'summary': '', 'parent_task': None, 'activities': [],
            'pending_input': None, 'attempt': None, 'execution_state': None,
            'state': 'pending_ui_adaptation', 'next_seq': 0,
            'messages': [], 'labels': {'title': 'Sales Account Research', 'memberLabel': None, 'worker_id': '', 'worker_name': '', 'worker_user_label': None, 'needsInput': False},
            'reason': reason,
        }
