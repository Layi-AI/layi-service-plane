# SPDX-License-Identifier: LGPL-3.0-or-later
"""One direct native company's SMS effect, never voice or generic model access."""
import uuid

from odoo import fields, models
from odoo.addons.phone_validation.tools import phone_validation
from odoo.addons.sms_twilio.tools.sms_api import SmsApiTwilio
from odoo.addons.sms_twilio.tools.sms_twilio import get_twilio_from_number
from odoo.exceptions import AccessDenied, AccessError, UserError


class LayiCommunicationOperationRegistration(models.Model):
    _inherit = 'layi_crm_scope.operation_registration'

    communication_enabled = fields.Boolean(
        required=True, default=False, readonly=True,
        help='Host provisioned enabled a native SMS connection only for this business worker registration.',
    )


class LayiCommunicationBindingRegistry(models.Model):
    _inherit = 'layi.scope.registry'

    service_key = fields.Selection(selection_add=[('communication', 'Business-owned native SMS')])
    operation = fields.Selection(selection_add=[
        ('communication.sms.send', 'Send approved native business SMS'),
        ('communication.sms.readback', 'Read original native business SMS effect'),
    ], ondelete={
        'communication.sms.send': lambda records: records.write({'revoked': True}),
        'communication.sms.readback': lambda records: records.write({'revoked': True}),
    })


class LayiCommunicationOperationReceipt(models.Model):
    _inherit = 'layi.crm.operation.receipt'

    operation = fields.Selection(selection_add=[
        ('communication.sms.send', 'Send approved native business SMS'),
        ('communication.sms.readback', 'Read original native business SMS effect'),
    ], ondelete={
        'communication.sms.send': 'cascade', 'communication.sms.readback': 'cascade',
    })


class LayiCommunicationSmsApproval(models.Model):
    """Host-provisioned obligation only; there is no worker/browser write route."""
    _name = 'layi.communication.sms.effect.approval'
    _description = 'Business owner consented direct-company SMS effect'
    _effect_unique = models.Constraint('UNIQUE(effect_reference)', 'An effect reference is single-use.')

    company_id = fields.Many2one('res.company', required=True, index=True, readonly=True, ondelete='restrict')
    native_company_uuid = fields.Char(required=True, index=True, readonly=True)
    registry_ref = fields.Char(required=True, index=True, readonly=True)
    operation_registration_id = fields.Many2one(
        'layi_crm_scope.operation_registration', required=True, index=True, readonly=True, ondelete='restrict',
    )
    partner_ref = fields.Char(required=True, readonly=True)
    partner_id = fields.Many2one('res.partner', required=True, index=True, readonly=True, ondelete='restrict')
    sender_number_resource = fields.Char(required=True, readonly=True)
    sender_number_id = fields.Many2one('sms.twilio.number', required=True, readonly=True, ondelete='restrict')
    recipient_number = fields.Char(required=True, readonly=True)
    consent_reference = fields.Char(required=True, readonly=True)
    effect_reference = fields.Char(required=True, index=True, readonly=True)
    policy_reference = fields.Char(required=True, readonly=True)
    active = fields.Boolean(required=True, default=True, readonly=True)


class LayiCommunicationSmsIntent(models.Model):
    _name = 'layi.communication.sms.intent'
    _description = 'Durable identity before a stock Twilio provider call'
    _command_unique = models.Constraint('UNIQUE(command_id)', 'A command is one provider attempt.')
    _effect_unique = models.Constraint('UNIQUE(effect_reference)', 'An approved effect has at most one dispatch.')

    company_id = fields.Many2one('res.company', required=True, index=True, readonly=True)
    company_uuid = fields.Char(required=True, index=True, readonly=True)
    registry_ref = fields.Char(required=True, index=True, readonly=True)
    project_uuid = fields.Char(index=True, readonly=True)
    operation_registration_id = fields.Many2one(
        'layi_crm_scope.operation_registration', required=True, index=True, readonly=True,
    )
    actor_id = fields.Char(required=True, index=True, readonly=True)
    command_id = fields.Char(required=True, index=True, readonly=True)
    request_id = fields.Char(required=True, readonly=True)
    command = fields.Json('Signed Command Envelope', required=True, readonly=True)
    approval_id = fields.Many2one(
        'layi.communication.sms.effect.approval', required=True, index=True, readonly=True, ondelete='restrict',
    )
    partner_ref = fields.Char(required=True, readonly=True)
    sender_number_resource = fields.Char(required=True, readonly=True)
    consent_reference = fields.Char(required=True, readonly=True)
    effect_reference = fields.Char(required=True, index=True, readonly=True)
    policy_reference = fields.Char(required=True, readonly=True)
    sms_uuid = fields.Char(required=True, index=True, readonly=True)
    provider_attempt_started = fields.Boolean(required=True, default=False, readonly=True)
    sms_id = fields.Many2one('sms.sms', readonly=True, ondelete='restrict')
    provider_sid = fields.Char(readonly=True)
    native_state = fields.Char(readonly=True)
    outcome = fields.Selection([
        ('pending', 'Pending'), ('succeeded', 'Delivered'), ('failed', 'Failed'), ('unknown', 'Unknown'),
    ], required=True, default='pending', readonly=True)
    failure_reason = fields.Char(readonly=True)


class LayiCommunicationOperations(models.AbstractModel):
    _name = 'layi.communication.operations'
    _description = 'Native finite direct company SMS operations'

    def _current_registration(self, command):
        """Recheck authority and native configuration before any effect/readback."""
        context = self.env.context
        if (self.env.su or context.get('layi_binding_type') != 'direct_company'
                or context.get('layi_customer_project_id') is not None
                or context.get('layi_service_key') != 'communication'
                or context.get('layi_authority_revision') != command['expected_authority_revision']
                or command.get('legacy_v1') or command['actor']['actor_class'] != 'worker'
                or not isinstance(context.get('layi_operation_registration_id'), int)):
            raise AccessDenied('Native SMS requires a direct exact registered ordinary worker')
        registration = self.env['layi_crm_scope.operation_registration'].sudo().browse(context['layi_operation_registration_id']).exists()
        if (len(registration) != 1 or not registration.active
                or registration.native_user_id != self.env.user
                or registration.native_user_id.share
                or registration.native_user_id.id in registration._public_and_superuser_ids()
                or registration.application_binding_id != command['application_binding_id']
                or registration.service_binding_id != command['service_binding_id']
                or registration.company_uuid != command['company_id']
                or registration.project_uuid or not registration.communication_enabled):
            raise AccessDenied('This business/worker has no current enabled native SMS connection')
        company = self.env['res.company'].search([
            ('layi_company_uuid', '=', command['company_id']),
        ], limit=2)
        if len(company) != 1 or company != self.env.company or company != self.env.user.company_id:
            raise AccessDenied('A different native SMS company cannot be selected')
        provider_company = company.sudo()
        try:
            provider_company._assert_twilio_sid()
        except UserError as error:
            raise AccessDenied('Business-owned native Twilio is not available') from error
        if (provider_company.sms_provider != 'twilio' or provider_company._get_sms_api_class() is not SmsApiTwilio
                or not provider_company.sms_twilio_auth_token or len(provider_company.sms_twilio_number_ids) != 1):
            raise AccessDenied('Business-owned native Twilio is not configured for this effect')
        return company, registration

    def _execute_registered(self, command):
        company, registration = self._current_registration(command)
        if command['command'] == 'communication.sms.readback':
            return self._readback(command, company, registration)
        return self._send_once(command, company, registration)

    def _approval(self, command, company, registration):
        """Only finite native code can request privileged approval reads."""
        operation = command['command']
        if operation not in {'communication.sms.send', 'communication.sms.readback'}:
            raise AccessDenied('Native effect verification requires an exact registered worker')
        registration = self.env['layi_crm_scope.operation_registration'].sudo().browse(registration.id)
        if (registration.company_uuid != command['company_id'] or registration.project_uuid
                or not registration.communication_enabled or not registration.active
                or registration.native_user_id != self.env.user):
            raise AccessDenied('Original native worker registration is no longer current')
        body = command['_external_command']['body']
        if operation == 'communication.sms.readback':
            if not isinstance(body, dict) or set(body) != {'effect_reference'} or not _uuid(body.get('effect_reference')):
                raise AccessDenied('Only the exact original effect reference is accepted for readback')
            return self.env['layi.communication.sms.effect.approval'].sudo().search([
                ('effect_reference', '=', body['effect_reference']), ('company_id', '=', company.id),
                ('operation_registration_id', '=', registration.id),
            ], limit=2)
        required = {
            'contract_version', 'partner_ref', 'sender_number_resource', 'text',
            'effect_reference', 'policy_reference', 'consent_reference',
        }
        if (not isinstance(body, dict) or set(body) != required
                or body.get('contract_version') != 'layi.communication.sms.v1'):
            raise AccessDenied('Only the bounded SMS effect version is accepted')
        refs = {key: body[key] for key in required - {'text', 'contract_version'}}
        if any(not _uuid(value) for value in refs.values()):
            raise AccessDenied('Approved business resource references must be UUID4')
        text = body.get('text')
        if (not isinstance(text, str) or not text.strip() or len(text) > 1600
                or any(ord(char) < 32 and char not in '\t\n\r' for char in text)):
            raise AccessDenied('SMS text must be bounded nonempty text')
        approval = registration.env['layi.communication.sms.effect.approval'].sudo().search([
            ('company_id', '=', company.id), ('native_company_uuid', '=', command['company_id']),
            ('registry_ref', '=', self.env.context['layi_registry_ref']),
            ('operation_registration_id', '=', registration.id),
            ('partner_ref', '=', refs['partner_ref']), ('effect_reference', '=', refs['effect_reference']),
            ('policy_reference', '=', refs['policy_reference']), ('consent_reference', '=', refs['consent_reference']),
        ], limit=2)
        if (len(approval) != 1 or not approval.active
                or not approval.partner_id.sudo().active
                or approval.sender_number_resource != refs['sender_number_resource']
                or not _number(approval.sender_number_id.sudo().number)
                or not _number(approval.recipient_number)
                or not _number(approval.partner_id.sudo().phone)
                or approval.recipient_number != _number(approval.partner_id.sudo().phone)
                or approval.partner_id.sudo().company_id not in {company, self.env['res.company']}
                or approval.sender_number_id.sudo().company_id != company):
            raise AccessDenied('Approval, consent, partner, sender or effect policy is not current')
        if any((
            approval.partner_id.sudo().layi_registry_ref != self.env.context['layi_registry_ref'],
            approval.partner_id.sudo().layi_company_uuid != command['company_id'],
            approval.partner_id.sudo().layi_customer_project_id,
            approval.partner_id.sudo().layi_binding_type != 'direct_company',
        )):
            raise AccessDenied('The consenting partner is outside this direct business')
        selected_sender = get_twilio_from_number(company.sudo(), approval.recipient_number)
        if selected_sender != approval.sender_number_id.sudo():
            raise AccessDenied('The approved native sender is not selected by the actual stock provider path')
        return approval

    def _send_once(self, command, company, registration):
        approval = self._approval(command, company, registration)
        existing_by_id = self.env['layi.communication.sms.intent'].search([('command_id', '=', command['id'])])
        if existing_by_id:
            if (existing_by_id.command != command['_external_command']
                    or existing_by_id.operation_registration_id != registration
                    or existing_by_id.approval_id != approval):
                raise AccessError('Native SMS replay is different from its durable intent')
            return self._projection(existing_by_id, from_receipt=True)
        existing = self._find_effect(None, approval, registration=registration)
        if existing:
            if (existing.command.get('body') != command['body']
                    or existing.partner_ref != command['body']['partner_ref']
                    or existing.sender_number_resource != command['body']['sender_number_resource']
                    or existing.consent_reference != command['body']['consent_reference']
                    or existing.policy_reference != command['body']['policy_reference']
                    or existing.approval_id != approval
                    or existing.operation_registration_id != registration):
                raise AccessError('Repeated effect does not match original recipient, content or approved resources')
            return self._projection(existing, from_receipt=True)
        body = dict(command['_external_command']['body'])
        sms_uuid = uuid.uuid4().hex
        # This transaction and the guarded identity/scope are committed before
        # any external provider work. Stock Twilio does not accept this idempotency key.
        scoped_intents = self.env['layi.communication.sms.intent'].sudo().with_context(**dict(self.env.context))
        intent = scoped_intents.create({  # durable == awaiting provider attempt
            'company_id': company.id, 'company_uuid': command['company_id'],
            'registry_ref': self.env.context['layi_registry_ref'], 'project_uuid': False,
            'operation_registration_id': registration.id, 'actor_id': command['actor']['actor_id'],
            'command_id': command['id'], 'request_id': command['request_id'], 'command': command['_external_command'],
            'approval_id': approval.id, 'partner_ref': body['partner_ref'],
            'sender_number_resource': body['sender_number_resource'], 'consent_reference': body['consent_reference'],
            'effect_reference': body['effect_reference'], 'policy_reference': body['policy_reference'],
            'sms_uuid': sms_uuid, 'native_state': 'process', 'outcome': 'pending',
        })
        self.env.flush_all()
        self.env.cr.commit()
        return self._dispatch_once(intent)

    def _dispatch_once(self, intent):
        intent = intent.sudo().with_context(**dict(self.env.context))
        company = intent.company_id
        command = intent.command
        approval = intent.sudo().approval_id.sudo()
        try:
            # System-only stock records and credentials are accessible inside this
            # reviewed method, not as a generic worker ORM or provider privilege.
            intent.write({'provider_attempt_started': True})
            self.env.flush_all()
            self.env.cr.commit()
            sms = self.env['sms.sms'].sudo().with_company(company).create({
                'partner_id': approval.partner_id.id, 'number': approval.recipient_number,
                'body': command['body']['text'], 'uuid': intent.sms_uuid,
                'record_company_id': company.id, 'state': 'process',
                'mail_message_id': False, 'sms_type': 'alert', 'to_delete': False,
            })
            tracker = self.env['sms.tracker'].sudo().create({'sms_uuid': intent.sms_uuid, 'mail_notification_id': False})
            sms.invalidate_recordset(['sms_tracker_id'])
            if (sms._get_sms_company() != company or sms.number != approval.recipient_number
                    or sms.partner_id != approval.partner_id or sms.record_company_id != company or tracker.sms_uuid != intent.sms_uuid):
                raise RuntimeError('Stock SMS resolved a different native company or recipient')
            provider = company.sudo()._get_sms_api_class()(self.sudo().env)
            provider._set_company(company.sudo())
            results = provider._send_sms_batch([{
                'content': command['body']['text'],
                'numbers': [{'number': sms.number, 'uuid': sms.uuid}],
                'sms_type': 'alert',
            }], delivery_reports_url=False)
            matching = [entry for entry in results if entry.get('uuid') == sms.uuid]
            if len(results) != 1 or len(matching) != 1:
                raise ValueError('Stock provider returned no exact SMS correlation')
            result = matching[0]
            if result.get('state') == 'sent' and result.get('sms_twilio_sid'):
                # Twilio 'sent' from POST means provider accepted/pending.
                intent.sms_id = sms.id
                sms.sudo()._handle_call_result_hook([result])
                sms.sms_tracker_id._action_update_from_sms_state('pending', failure_reason=False)
                self.env.cr.commit()
                intent.sudo().sms_id = sms.id
                intent.sudo().provider_sid = result['sms_twilio_sid']
                native_state = 'pending'
                sms.sudo().write({'state': native_state})
            else:
                if result.get('state') == 'server_error' and not result.get('sms_twilio_sid'):
                    intent.outcome = 'unknown'
                    intent.failure_reason = 'provider_outcome_unconfirmed'
                    sms.sudo().write({'state': 'pending'})
                    intent.native_state = sms.state
                    self.env.flush_all()
                    self.env.cr.commit()
                    return self._projection(intent.sudo())
                intent.outcome = 'failed'
                native_state = 'error'
                intent.failure_reason = str(result.get('failure_type') or result.get('state'))[:100]
                sms.sudo().write({'state': native_state})
                if intent.outcome != 'unknown':
                    failure_type = intent.failure_reason or 'twilio_wrong_credentials'
                    sms.sudo().write({'failure_type': failure_type})
            intent.native_state = sms.state
            self.env.flush_all()
            self.env.cr.commit()
        except Exception:
            # Stock's commit-before-call marks the effect attempt outside this
            # transaction. Later receipt creation could therefore also fail;
            # the original UUID is the only safe reconciliation identity.
            self.env.cr.rollback()
            self._mark_uncertain(intent.id, command['id'])
            raise
        return self._projection(intent.sudo())

    def _mark_uncertain(self, intent_id, command_id):
        try:
            intent = self.env['layi.communication.sms.intent'].sudo().browse(intent_id).exists()
            if len(intent) == 1 and intent.provider_attempt_started and intent.command_id == command_id and intent.outcome != 'unknown':
                intent.write({'outcome': 'unknown', 'failure_reason': 'provider_outcome_unconfirmed'})
                self.env.flush_all()
                self.env.cr.commit()
        except Exception:
            self.env.cr.rollback()

    def _readback(self, command, company, registration):
        approval = self._approval(command, company, registration)
        if len(approval) != 1 or not approval.active or not registration.communication_enabled:
            raise AccessDenied('Original native effect approval is unavailable')
        intent = self._find_effect(None, approval, registration=registration)
        if not intent:
            raise UserError('The original native SMS command is not complete enough to read back')
        return self._projection(intent)

    def _find_effect(self, command_id, approval, registration):
        if command_id:
            intent = self.env['layi.communication.sms.intent'].search([('command_id', '=', command_id)])
            if intent and any((
                intent.approval_id != approval, intent.operation_registration_id != registration,
                intent.company_uuid != self.env.context['layi_company_uuid'], intent.project_uuid,
                intent.registry_ref != self.env.context['layi_registry_ref'],
                intent.actor_id != self.env.context['layi_actor_id'],
                intent.command != self.env.context.get('layi_raw_command', intent.command),
            )):
                raise AccessError('Native SMS command identity changed')
            return intent
        return self.env['layi.communication.sms.intent'].search([
            ('effect_reference', '=', approval.effect_reference),
        ], limit=2)

    def _projection(self, intent, from_receipt=False):
        if len(intent) != 1:
            raise AccessDenied('There is no exact original native SMS effect')
        intent = intent.sudo()
        intent.invalidate_model()
        if intent.outcome == 'pending':
            sms = self.env['sms.sms'].sudo().browse(intent.sms_id.id).exists() if intent.sms_id else None
            if not sms and not from_receipt:
                candidate = self.env['sms.sms'].sudo().search([('uuid', '=', intent.sms_uuid)], limit=2)
                if len(candidate) == 1 and candidate._get_sms_company() == intent.company_id:
                    sms = candidate
            if sms:
                if sms.record_company_id != intent.company_id or sms._get_sms_company() != intent.company_id:
                    raise AccessError('Native SMS company changed after the original effect')
                intent.sudo().native_state = sms.state
                if sms.state == 'sent':
                    intent.sudo().outcome = 'succeeded'
        state = intent.native_state
        outcome = 'succeeded' if state == 'sent' and intent.provider_sid else (
            'unknown' if intent.outcome == 'unknown' else 'failed' if intent.outcome == 'failed' else 'pending'
        )
        records = {
            'effect_reference': intent.effect_reference, 'sms_uuid': intent.sms_uuid,
            'native_state': state, 'reconciliation': 'original_sms_uuid_or_provider_sid',
            'original_command_id': intent.command_id,
        }
        if intent.provider_sid:
            records['provider_sid'] = intent.provider_sid
        return {
            'outcome': outcome, 'records': records,
            'error': {'code': 'provider_rejected', 'message': intent.failure_reason or 'Native provider rejected the request'} if outcome == 'failed' else None,
        }


def _uuid(value):
    try:
        parsed = uuid.UUID(value) if isinstance(value, str) else None
        return bool(parsed and parsed.version == 4 and str(parsed) == value.lower())
    except (ValueError, TypeError):
        return False


def _number(value, sender=False):
    if not isinstance(value, str):
        return False
    try:
        returned = phone_validation.phone_format(value, None, None, force_format='E164', raise_exception=False)
    except Exception:
        return False
    return returned if isinstance(returned, str) and returned.startswith('+') else False
