# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
import re
import uuid

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessDenied, ValidationError


RECORD_MODELS = ('crm.lead', 'res.partner')
IMMUTABLE_BINDINGS = (
    'conversation_id', 'owner_id', 'workspace_mapping_record_id', 'company_id',
    'company_uuid', 'project_uuid', 'application_uuid', 'record_model', 'record_id', 'agent_uid',
)


def opaque_id(value):
    return isinstance(value, str) and re.fullmatch('[A-Za-z0-9][A-Za-z0-9._-]{15,127}', value) is not None




def project_or_none(value):
    return value if isinstance(value, str) and value else None


def uuid4(value, nullable=False):
    if nullable and value is None:
        return True
    if not isinstance(value, str):
        return False
    try:
        parsed = uuid.UUID(value)
    except (ValueError, AttributeError):
        return False
    return parsed.version == 4 and str(parsed) == value.lower()


class LayiWorkerInteractionConversation(models.Model):

    _name = 'layi.worker.interaction.conversation'
    _description = 'Owner-bound Sales interaction metadata, never transcript authority'
    _conversation_unique = models.Constraint('UNIQUE(conversation_id)', 'Conversation identifier must be unique.')
    _record_unique = models.Constraint(
        'UNIQUE(owner_id, record_model, record_id)', 'One current interaction per record owner.',
    )
    _broker_unique = models.Constraint(
        'UNIQUE(company_id, broker_conversation_id)', 'Opaque broker conversation cannot be shared.',
    )
    _broker_request_unique = models.Constraint(
        'UNIQUE(company_id, broker_request_id)', 'Opaque broker request cannot be shared.',
    )

    conversation_id = fields.Char(required=True, readonly=True, index=True)
    owner_id = fields.Many2one('res.users', required=True, readonly=True, index=True, ondelete='restrict')
    workspace_mapping_record_id = fields.Integer(required=True, readonly=True)
    company_id = fields.Many2one('res.company', required=True, readonly=True, index=True, ondelete='restrict')
    company_uuid = fields.Char(required=True, readonly=True, index=True)
    project_uuid = fields.Char(readonly=True, index=True)
    application_uuid = fields.Char(required=True, readonly=True, index=True)
    record_model = fields.Selection([(name, name) for name in RECORD_MODELS], required=True, readonly=True, index=True)
    record_id = fields.Integer(required=True, readonly=True)
    agent_uid = fields.Char(required=True, readonly=True, index=True)
    broker_conversation_id = fields.Char(readonly=True, index=True, copy=False)
    broker_request_id = fields.Char(readonly=True, copy=False)
    waiting_on_input = fields.Boolean(default=False, readonly=True, copy=False)
    pending_input_id = fields.Char(readonly=True, copy=False)
    pending_generation = fields.Integer(readonly=True, copy=False)
    answered_input_id = fields.Char(readonly=True, copy=False)
    attempt = fields.Integer(default=1, readonly=True, copy=False)
    execution_state = fields.Char(readonly=True, copy=False)
    parent_task_id = fields.Char(readonly=True, copy=False)
    parent_task_run_id = fields.Char(readonly=True, copy=False)
    parent_task_job_id = fields.Integer(readonly=True, copy=False)
    parent_task_link = fields.Char(readonly=True, copy=False)
    message_lineage = fields.Json(default=list, readonly=True)
    state = fields.Selection([
        ('pending', 'Pending'), ('active', 'Active'), ('pending_close', 'Cancelling'),
        ('cancelled', 'Cancelled'), ('error', 'Transport error'),
    ], required=True, default='pending', readonly=True)
    highest_seq = fields.Integer(required=True, default=0, readonly=True)
    last_status_text = fields.Char(readonly=True)

    @api.constrains('conversation_id', 'record_id', 'record_model', 'company_uuid', 'project_uuid', 'application_uuid', 'agent_uid')
    def _check_bound_record(self):
        for row in self:
            if (not opaque_id(row.conversation_id)
                    or row.record_id < 1 or row.record_model not in RECORD_MODELS
                    or not uuid4(row.company_uuid)
                    or not uuid4(project_or_none(row.project_uuid), nullable=True)
                    or not uuid4(row.application_uuid) or not uuid4(row.agent_uid)
                    or not row.workspace_mapping_record_id):
                raise ValidationError(_('Interaction must have an exact server-resolved company project recording.'))
            if row.owner_id.id in {SUPERUSER_ID, self.env.ref('base.public_user').id} or not row.company_id:
                raise AccessDenied(_('Interaction owner must be a normal employee.'))

    @api.model_create_multi
    def create(self, vals_list):
        self.env['layi.agent.interaction']._validate_staff()
        if 'agent_uid' not in self._fields:
            raise ValidationError(_('Upgrade this addon before creating worker-bound metadata.'))
        # Fail explicitly if a registry was loaded before the required schema
        # column was initialized. Never leave a partially bound local row.
        self.env.cr.execute(
            "SELECT 1 FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = %s AND column_name = 'agent_uid'",
            [self._table],
        )
        if self.env.cr.fetchone() is None:
            raise ValidationError(_('Upgrade this addon to initialize the immutable worker binding column.'))
        mappings = self.env['layi.workspace.mapping'] if 'layi.workspace.mapping' in self.env.registry else None
        for vals in vals_list:
            # Validate JSON null before converting it to the ORM's empty Char.
            project = vals.get('project_uuid')
            if project is None:
                vals['project_uuid'] = False
            if (not uuid4(vals.get('agent_uid'))
                    or not uuid4(project, nullable=True)
                    or not uuid4(vals.get('application_uuid'))
                    or vals.get('owner_id') != self.env.user.id
                    or vals.get('company_id') != self.env.company.id
                    or mappings is None):
                raise AccessDenied(_('Only the current mapped staff owner may create fully bound metadata.'))
            mapping = mappings.browse(vals.get('workspace_mapping_record_id', 0))
            if (not mapping.exists() or len(mapping) != 1
                    or mapping.native_user_id != self.env.user
                    or mapping.company_id != self.env.company
                    or mapping.application_id != vals.get('application_uuid')
                    or mapping.customer_project_id != (vals.get('project_uuid') or False)):
                raise AccessDenied(_('Conversation metadata must match current staff application membership and project.'))
        return super().create(vals_list)

    def write(self, vals):
        for row in self:
            if any(key in vals and row[key].id != vals[key] for key in (
                    'owner_id', 'company_id',
            )):
                raise AccessDenied(_('Interaction company or owner cannot change.'))
            if any(key in vals and row[key] != vals[key] for key in (
                    'conversation_id', 'workspace_mapping_record_id', 'company_uuid',
                    'project_uuid', 'application_uuid', 'record_model', 'record_id', 'agent_uid',
            )):
                raise AccessDenied(_('Owner, native membership, company/project and recording are immutable.'))
            if row.owner_id != self.env.user or row.company_id != self.env.company or self.env.su:
                raise AccessDenied(_('Only the owner in the bound company may update metadata.'))
            self.env['layi.agent.interaction']._validate_staff()
            if vals.keys() - {'state', 'broker_conversation_id', 'broker_request_id', 'highest_seq', 'last_status_text', 'execution_state', 'message_lineage', 'waiting_on_input', 'pending_input_id', 'pending_generation', 'answered_input_id', 'attempt', 'parent_task_id', 'parent_task_run_id', 'parent_task_job_id', 'parent_task_link'}:
                raise AccessDenied(_('Only bounded local metadata can be updated.'))
            if not self.env.context.get('layi.agent.interaction.server_transition') and vals.keys() & {
                'state', 'broker_conversation_id', 'broker_request_id', 'highest_seq',
            }:
                raise AccessDenied(_('Broker lineage and state are written only by the facade.'))
            if 'broker_conversation_id' in vals and (row.broker_conversation_id or not opaque_id(vals['broker_conversation_id'])):
                raise AccessDenied(_('Opaque broker conversation ID is set once.'))
            if supplied_request := vals.get('broker_request_id'):
                if not uuid4(supplied_request):
                    raise AccessDenied(_('Server request identity is malformed.'))
                if row.broker_request_id and supplied_request != row.broker_request_id and row.state in {'cancelled', 'error'}:
                    raise AccessDenied(_('Terminal interaction request identity cannot change.'))
            if 'attempt' in vals and not self.env.context.get('layi.agent.interaction.server_transition'):
                raise AccessDenied(_('Interaction execution lineage is server-bound.'))
            if vals.get('attempt', row.attempt) != row.attempt and not self.env.context.get('layi.agent.interaction.server_transition'):
                raise AccessDenied(_('Event sequence cannot move backwards.'))
        return super().write(vals)

    @api.private
    def _transition(self, values):
        self.ensure_one()
        request_id = values.pop('request_id')
        # Read operations use only operation correlation with supplied values;
        # a newly observed request ID is also valid on open/send/current.
        if not uuid4(request_id):
            raise AccessDenied(_('Invalid bounded request identity.'))
        if not self.env.context.get('layi.agent.interaction.server_transition'):
            raise AccessDenied(_('Only the fixed private facade may apply worker observations.'))
        if 'broker_request_id' in values and request_id != values['broker_request_id']:
            raise AccessDenied(_('Response identity differs from worker lineage correlation.'))
        # The private facade has already checked this user's mapping and record.
        return super().write(values)

    @api.private
    def _advance_cursor(self, next_seq):
        self.ensure_one()
        if type(next_seq) is not int or next_seq != self.highest_seq:
            raise AccessDenied(_('Only a current broker cursor accepted during bounded pilot history syncs.'))
        return super().write({'highest_seq': next_seq})

    def unlink(self):
        raise AccessDenied(_('Local interaction metadata cannot be deleted through this pilot.'))

    def _check_owner_scope(self, mapping, record):
        self.ensure_one()
        if (self.owner_id != self.env.user or self.env.company != self.company_id
                or self.env.su or self.workspace_mapping_record_id != mapping.id
                or not uuid4(self.agent_uid)
                or project_or_none(self.project_uuid) != project_or_none(mapping.customer_project_id)
                or self.application_uuid != mapping.application_id
                or self.company_uuid != mapping.company_id.layi_company_uuid
                or self.record_model != record._name or self.record_id != record.id):
            raise AccessDenied(_('Interaction is not owned by this user, mapping, company project and recording.'))
