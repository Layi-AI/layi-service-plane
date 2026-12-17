# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
import hashlib
import json
import uuid
from odoo import _, api, fields, models
from odoo.http import request
from odoo.exceptions import AccessDenied, AccessError, MissingError, UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import email_normalize
from collections.abc import Mapping


class LayiCrmOperationReceipt(models.Model):
    _name = 'layi.crm.operation.receipt'
    _description = 'Persistent operation result in same SQL transaction'
    _layi_command_unique = models.Constraint(
        'UNIQUE(command_id)', 'Command identity must be unique.',
    )
    _layi_operation_unique = models.Constraint(
        'UNIQUE(operation_id)', 'Operation identity must be unique.',
    )

    receipt_id = fields.Char(index=True, readonly=True)
    command_id = fields.Char(required=True, index=True, readonly=True)
    command_fingerprint = fields.Char(required=True, index=True, readonly=True)
    operation_id = fields.Char(string='Operation Correlation ID', required=True, index=True, readonly=True)
    operation = fields.Selection(selection=[
        ('crm.contacts.read', 'Read contacts'),
        ('crm.opportunities.create', 'Create opportunity'),
        ('crm.attachments.read', 'Read exact scoped document attachment'),
        ('crm.results.release', 'Release exact worker artifact revision'),
    ], required=True, readonly=True)
    request_id = fields.Char(required=True, readonly=True)
    registry_ref = fields.Char(required=True, index=True, readonly=True)
    binding_type = fields.Char(required=True, readonly=True)
    company_uuid = fields.Char(required=True, index=True, readonly=True)
    project_uuid = fields.Char(index=True, readonly=True)
    actor_id = fields.Char(required=True, index=True, readonly=True)
    task_id = fields.Char(index=True, readonly=True)
    authority_revision = fields.Integer(required=True, readonly=True)
    result = fields.Json(required=True, readonly=True)
    stored_command = fields.Json()

    def _write_recovery_receipt(self, result, command, context):
        """Only the finite SMS reconciliation path calls this after current scope validation."""
        self = self.sudo()
        if self or command['command'] not in {'communication.sms.send', 'communication.sms.readback'}:
            raise AccessDenied(_('Not a single original SMS receipt recovery'))
        self.create({
            'receipt_id': result['receipt_id'], 'command_id': command['id'],
            'command_fingerprint': digest_scope(command, context['layi_registry_ref']),
            'operation_id': command['operation_id'], 'operation': command['command'],
            'request_id': command['request_id'], 'registry_ref': context['layi_registry_ref'],
            'binding_type': context['layi_binding_type'], 'company_uuid': command['company_id'],
            'project_uuid': context['layi_customer_project_id'], 'actor_id': context['layi_actor_id'],
            'task_id': command['origin']['task_id'] if command['origin'] else None,
            'authority_revision': command['expected_authority_revision'], 'result': result,
            'stored_command': command['_external_command'],
        })

    def _read_receipt(self, command, payload, body_digest, registry_ref=None):
        self.ensure_one()
        scoped, _registry = self.env['layi.scope.registry']._authorize(command, payload, self.operation, body_digest, registry_ref=registry_ref)
        if any((
            not self.receipt_id, not self.registry_ref, self.registry_ref != scoped.env.context['layi_registry_ref'],
            self.command_id != command['id'], self.request_id != command['request_id'],
            self.operation_id != command['operation_id'], self.operation != command['command'],
            self.company_uuid != command['company_id'], (self.project_uuid or None) != command['project_id'],
            self.authority_revision != command['expected_authority_revision'],
            self.stored_command != command['_external_command'],
        )):
            raise AccessError(_('Command receipt scope/identity mismatch.'))
        result = dict(self.result)
        result.update({
            'command_id': command['id'], 'request_id': command['request_id'], 'operation_id': command['operation_id'],
            'receipt_id': self.receipt_id, 'application_binding_id': scoped.env.context['layi_application_binding_id'],
            'service_binding_id': scoped.env.context['layi_service_binding_id'], 'service_key': scoped.env.context['layi_service_key'],
            'database_ref': command['database_ref'], 'command': command['command'],
            'requested_operation': command['requested_operation'], 'actor': scoped.env.context['layi_actor'],
            'origin': scoped.env.context['layi_origin'], 'authority_revision': self.authority_revision,
        })
        return result


class LayiCrmOperations(models.AbstractModel):
    _name = 'layi.crm.operations'
    _description = 'Only named project-confined domain operations'

    def _normalize_envelope(self, raw, operation):
        from .binding import operation_envelope
        return operation_envelope(raw, operation)

    def _canonical_name(self, value, field='name'):
        if not isinstance(value, str) or not value.strip():
            raise UserError(_('%(field)s must be a non-empty string.', field=field))
        normalized = ' '.join(value.split()).strip()
        if len(normalized) > 256 or any(ord(char) < 32 for char in normalized):
            raise UserError(_('%(field)s is too long or invalid.', field=field))
        return normalized

    def _contact_dto(self, partner):
        return {
            'id': partner.id, 'name': partner.name,
            'email': partner.email_normalized or partner.email or None,
        }

    def _read_contacts(self, body):
        if set(body) - {'search', 'limit', 'offset', 'id'}:
            raise UserError(_('Only search, limit, offset and an exact contact id are accepted.'))
        native_id = body.get('id')
        if native_id is not None and (
            type(native_id) is not int or not 1 <= native_id <= 2147483647
            or set(body) - {'id', 'limit', 'offset'}
        ):
            raise UserError(_('Exact contact reads require one positive id and only paging.'))
        search = body.get('search', '')
        if not isinstance(search, str) or len(search) > 256:
            raise UserError(_('Invalid bounded search.'))
        limit, offset = body.get('limit', 25), body.get('offset', 0)
        if not_integer_between(limit, 1, 100) or not_integer_between(offset, 0, 10000):
            raise UserError(_('Limit is 1..100; offset is 0..10000.'))
        search = ' '.join(search.split()).strip()
        domain = Domain([
            ('layi_customer_project_id', '=', self.env.context['layi_customer_project_id']),
            ('layi_registry_ref', '=', self.env.context['layi_registry_ref']),
            ('layi_binding_type', '=', self.env.context['layi_binding_type']),
            ('layi_company_uuid', '=', self.env.context['layi_company_uuid']),
            ('company_id', '=', self.env.context['layi_company_numeric_id']),
            ('active', '=', True),
        ])
        if native_id is not None:
            domain &= Domain([('id', '=', native_id)])
        if search:
            domain &= Domain(['|', ('name', 'ilike', search), ('email_normalized', 'ilike', search)])
        partners = self.env['res.partner'].search(domain, order='id', offset=offset, limit=limit + 1)
        return {
            'items': [self._contact_dto(partner) for partner in partners[:limit]],
            'offset': offset, 'limit': limit, 'has_more': len(partners) > limit,
        }

    def _create_opportunity(self, body):
        allowed = {'name', 'contact_name', 'email', 'expected_revenue', 'qualification'}
        qualification = body.get('qualification')
        if set(body) != allowed - ({'qualification'} if qualification is None else set()) or qualification is not None and (
            not isinstance(qualification, dict) or qualification != {'native_stage': 'qualified'}
        ):
            raise UserError(_('Opportunity accepts name/contact_name/email/expected_revenue and an optional canonical Qualified stage request.'))
        name = self._canonical_name(body['name'], 'opportunity name')
        contact_name = self._canonical_name(body['contact_name'], 'contact name')
        email = email_normalize(body['email'].strip()) if isinstance(body['email'], str) and len(body['email']) < 513 else False
        if not email:
            raise UserError(_('Contact requires one valid normalized email.'))
        revenue = body['expected_revenue']
        if not_integer_between(revenue, 0, 1000000000000) and not (
            isinstance(revenue, float) and 0 <= revenue <= 1000000000000
        ) or isinstance(revenue, float) and (revenue != revenue or revenue == float('inf')):
            raise UserError(_('Expected revenue must be a finite non-negative value.'))
        lead_values = {
            'name': name, 'contact_name': contact_name, 'email_from': email,
            'expected_revenue': revenue, 'type': 'opportunity',
            'user_id': False, 'team_id': False,
        }
        if qualification:
            lead_values['stage_id'] = self.env['crm.stage']._layi_qualified_stage().id
        lead = self.env['crm.lead'].create(lead_values)
        partner = lead._find_matching_partner()
        if not partner:
            partner = self.env['res.partner'].create({
                'name': contact_name, 'email': email, 'type': 'contact',
                'user_id': False, 'parent_id': False,
                'company_id': self.env.context['layi_company_numeric_id'],
            })
        lead.write({
            'partner_id': partner.id, 'partner_name': contact_name,
            'contact_name': contact_name,
        })
        lead._check_partner_scope()
        from .qualified_opportunity import record_uid
        uid = record_uid(self.env.context['layi_registry_ref'], lead.id)
        return {
            'opportunity_id': lead.id, 'partner_id': partner.id,
            'record_uid': uid,
            'contact': self._contact_dto(partner),
            'native_record_ref': uid,
        }

    def _receipt(self, command, records, receipt_id=None):
        return {
            'contract_version': 'layi.odoo.receipt.v1', 'receipt_id': receipt_id or str(uuid.uuid4()),
            'command_id': command['id'],
            **({'id': command['id']} if command['legacy_v1'] else {}),
            'request_id': command['request_id'], 'operation_id': command['operation_id'],
            'application_binding_id': command['application_binding_id'],
            'service_binding_id': command['service_binding_id'], 'service_key': self.env.context.get('layi_service_key', 'sales'),
            'database_ref': command['database_ref'], 'command': command['command'],
            'requested_operation': command['requested_operation'], 'actor': command['actor'],
            'origin': command['origin'], 'authority_revision': command['expected_authority_revision'],
            'status': 'succeeded', 'records': records, 'details': {},
            'source_revision': f'layi-scope-v1:{command["expected_authority_revision"]}',
        }

    def _get_receipt(self, payload):
        command, registry_ref, body_digest = self.env['layi.scope.registry']._decode_receipt_binding(payload)
        receipt = self.env['layi.crm.operation.receipt'].search([('command_id', '=', command['id'])], limit=1)
        if not receipt:
            raise MissingError(_('No operation receipt for this binding.'))
        if command['command'] in {'communication.sms.send', 'communication.sms.readback'}:
            return self.env['layi.crm.operations']._execute(
                command, command['command'], None, body_digest, registry_ref=registry_ref,
            )
        return receipt._read_receipt(command, payload, body_digest, registry_ref=registry_ref)

    def _registry_operation(self, envelope):
        if not isinstance(envelope, Mapping):
            raise ValidationError(_('Invalid command envelope.'))
        command = self._normalize_envelope(envelope, envelope['command'])
        return self._execute(
            command, command['command'], request.httprequest.headers.get('X-Layi-Trust-Binding'),
            hashlib.sha256(json.dumps(envelope, separators=(',', ':')).encode()).hexdigest(),
        )

    def _execute(self, raw, operation, payload, body_digest, registry_ref=None):
        if self.env.context.get('layi_authority_read_active'):
            raise AccessError(_('Cannot recursively enter a trusted scope.'))
        command = self._normalize_envelope(raw, operation)
        scoped, _registry = self.env['layi.scope.registry']._authorize(
            command,
            payload, operation, body_digest, registry_ref=registry_ref,
        )
        registry_ref = scoped.env.context['layi_registry_ref']
        digest = digest_scope(command, registry_ref)
        self.env.cr.execute('SELECT pg_advisory_xact_lock(%s)' if operation not in {'communication.sms.send'} else 'SELECT pg_advisory_lock(%s)', [advisory_key(command['database_ref'], command['id'])])
        receipt = scoped.env['layi.crm.operation.receipt'].search([('command_id', '=', command['id'])], limit=1)
        if operation in {'communication.sms.send', 'communication.sms.readback'} and not receipt:
            try:
                return self._receipt_for_projection(scoped, command, payload, body_digest, registry_ref=registry_ref)
            except (ValidationError, ValueError, RuntimeError):
                # Stock Twilio committed before its provider attempt. A later
                # receipt failure must be durably unknown, not a reason to resend.
                self.env.cr.rollback()
                return self._recover_uncertain_projection(scoped, command)
        elif receipt:
            if (receipt.command_fingerprint not in {digest, receipt.receipt_id}
                    or receipt.operation != operation):
                raise AccessError(_('Replay changes its original identity, scope or authority.'))
            if command['legacy_v1']:
                return self._legacy_receipt(receipt.result)
            return receipt._read_receipt(command, payload, body_digest, registry_ref=registry_ref)
        if operation in {'crm.attachments.read', 'crm.results.release'}:
            handler = '_read_attachment' if operation == 'crm.attachments.read' else '_release_result'
            attachment_model = scoped.env['ir.attachment'].with_context(
                layi_raw_command=command['_external_command'],
                layi_operation_name=operation,
            )
            records = getattr(attachment_model, handler)(command['body'])
        else:
            records = getattr(scoped.env['layi.crm.operations'], self._operation_name(operation))(command['body'])
        result = scoped.env['layi.crm.operations']._receipt(command, records, receipt_id=self._receipt_id(command, registry_ref))
        if operation == 'crm.opportunities.create':
            from .qualified_opportunity import qualify_result
            result = qualify_result(scoped, command, result)
        scoped.env['layi.crm.operation.receipt'].create({
            'receipt_id': result['receipt_id'],
            'command_id': command['id'],
            'command_fingerprint': digest,
            'operation_id': command['operation_id'],
            'operation': operation, 'request_id': command['request_id'], 'registry_ref': registry_ref,
            'binding_type': scoped.env.context['layi_binding_type'],
            'company_uuid': command['company_id'], 'project_uuid': scoped.env.context['layi_customer_project_id'],
            'actor_id': scoped.env.context['layi_actor_id'], 'task_id': command.get('task_id', command['origin']['task_id'] if command['origin'] else None),
            'authority_revision': command['expected_authority_revision'], 'result': result,
            'stored_command': command['_external_command'],
        })
        if command['legacy_v1']:
            return self._legacy_receipt(result)
        return result

    def _receipt_for_projection(self, scoped, command, payload, body_digest, registry_ref):
        from odoo.addons.layi_service_operation_registry.registry import execute
        operation = command['command']
        projection = execute(scoped.with_context(layi_raw_command=command['_external_command']), command)
        result = scoped.env['layi.crm.operations']._receipt(
            command, projection['records'], receipt_id=self._receipt_id(command, scoped.env.context['layi_registry_ref']),
        )
        result.update(
            status=projection['outcome'],
            details={'reconciliation_required': projection['outcome'] == 'unknown'},
        )
        if projection['error']:
            result['error'] = projection['error']
        receipt = scoped.env['layi.crm.operation.receipt'].search([('command_id', '=', command['id'])], limit=1)
        scoped.env['layi.crm.operation.receipt'].create({
            'receipt_id': result['receipt_id'], 'command_id': command['id'],
            'command_fingerprint': digest_scope(command, scoped.env.context['layi_registry_ref']),
            'operation_id': command['operation_id'], 'operation': operation,
            'request_id': command['request_id'], 'registry_ref': scoped.env.context['layi_registry_ref'],
            'binding_type': scoped.env.context['layi_binding_type'], 'company_uuid': command['company_id'],
            'project_uuid': scoped.env.context['layi_customer_project_id'],
            'actor_id': scoped.env.context['layi_actor_id'],
            'task_id': command['origin']['task_id'] if command['origin'] else None,
            'authority_revision': command['expected_authority_revision'], 'result': result,
            'stored_command': command['_external_command'],
        })
        scoped.env.flush_all()
        return result

    def _recover_uncertain_projection(self, scoped, command):
        scoped = scoped.with_context(layi_raw_command=command['_external_command'])
        company, registration = scoped.env['layi.communication.operations']._current_registration(command)
        approval = scoped.env['layi.communication.operations']._approval(
            command, company, registration,
        )
        _effect_id = command['id'] if command['command'] == 'communication.sms.send' else None
        intents = scoped.env['layi.communication.operations']._find_effect(
            _effect_id, approval, registration,
        )
        if len(intents) != 1 or not intents.provider_attempt_started:
            raise AccessDenied('A receipt can recover only an already-started native effect')
        projection = scoped.env['layi.communication.operations']._projection(intents, from_receipt=True)
        if command['command'] == 'communication.sms.send':
            projection['outcome'] = 'unknown'
        if command['command'] == 'communication.sms.send' and intents.sudo().outcome != 'unknown':
            intents.sudo().write({'outcome': 'unknown', 'failure_reason': 'provider_outcome_unconfirmed'})
        intents.sudo().invalidate_recordset()
        projection = scoped.env['layi.communication.operations']._projection(intents, from_receipt=True)
        if command['command'] == 'communication.sms.send':
            projection['outcome'] = 'unknown'
        result = scoped.env['layi.crm.operations']._receipt(
            command, projection['records'], receipt_id=self._receipt_id(command, scoped.env.context['layi_registry_ref']),
        )
        result.update(status=projection['outcome'], details={'reconciliation_required': True, 'receipt_write_unconfirmed': True})
        scoped.env['layi.crm.operation.receipt']._write_recovery_receipt(result, command, scoped.env.context)
        scoped.env.flush_all()
        return result

    def _receipt_id(self, command, registry_ref):
        return str(uuid.uuid5(uuid.UUID(command['id']), registry_ref))

    def _legacy_receipt(self, receipt):
        return {key: receipt[key] for key in (
            'contract_version', 'id', 'request_id', 'operation_id', 'status', 'records', 'source_revision',
        )}

    @api.model
    def _operation_name(self, operation):
        descriptors = {
            'crm.contacts.read': '_read_contacts',
            'crm.opportunities.create': '_create_opportunity',
            # The document slice deliberately dispatches only in _execute. Keeping these
            # names out of the contact/opportunity CRM facade is intentional.
        }
        if operation not in descriptors and operation not in {'crm.attachments.read', 'crm.results.release'}:
            raise AccessError(_('Named operation is not registered.'))
        return descriptors.get(operation, '_native_attachment_dispatch')


def not_integer_between(value, start, end):
    return isinstance(value, bool) or not isinstance(value, int) or not (start <= value <= end)


def digest_scope(command, registry_ref):
    return hashlib.sha256(json.dumps([command, registry_ref], sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def advisory_key(database_ref, command_id):
    return int.from_bytes(bytes.fromhex((database_ref + command_id).replace('-', ''))[:8], signed=True)
