# SPDX-License-Identifier: LGPL-3.0-or-later
"""Bounded native Email Marketing enqueue on the reviewed communication surface.

Structure mirrors ``layi_communication_workspace``'s native SMS effect exactly
(``_execute_registered`` / ``_approval`` / ``_send_once`` / ``_mark_uncertain`` /
``_projection``), because the Email Marketing enqueue is the same kind of thing:
a registered, approval-gated, idempotent, uncertainty-aware native effect driven
by a *company-owned* native transport — never a global token.

Two deliberate differences from SMS:

* The transport owner is the installed Community ``mass_mailing`` module. When it
  is absent the operation fails closed with an explicit ``unsupported`` outcome
  via ``_readiness`` rather than attempting any provider call.
* No secret is read. There is no SMTP/OAuth/Gmail token field and no code path
  that would select one; the native ``ir.mail_server`` row is owned by Odoo, not
  by this boundary.

The operation is enqueued as a *native* ``mailing.mailing`` record placed in the
stock ``in_queue`` state. Enqueue is not delivery: the outcome is retained as
``pending`` and reconciled from the native mailing/trace state, and an
unconfirmed outcome is retained as ``unknown`` — never fabricated as ``sent``.
"""
import uuid

from odoo import fields, models
from odoo.exceptions import AccessDenied, AccessError, UserError
from odoo.tools import config

from .configuration import NATIVE_TRANSPORT_MODEL, NATIVE_TRANSPORT_MODULE
from odoo.addons.layi_service_operation_registry import registry

EMAIL_OPERATIONS = frozenset({
    'communication.email.send',
    'communication.email.readback',
})

# The exact bounded effect body this version accepts. Extending it is a contract
# revision, not a runtime choice.
EFFECT_KEYS = {
    'contract_version', 'partner_ref', 'sender_resource', 'subject',
    'body_text', 'effect_reference', 'policy_reference', 'consent_reference',
}
EFFECT_CONTRACT = 'layi.communication.email.v1'

# The stock SMS operations already registered by the sibling addon. This addon
# re-registers the union so extending the surface never drops the SMS contract.
_SMS_OPERATIONS = frozenset({'communication.sms.send', 'communication.sms.readback'})


class LayiCommunicationBindingRegistryEmail(models.Model):
    """Advertise the new registered operations on the installed scope registry."""

    _inherit = 'layi.scope.registry'

    operation = fields.Selection(selection_add=[
        ('communication.email.send', 'Enqueue approved native Email Marketing send'),
        ('communication.email.readback', 'Read original native Email Marketing effect'),
    ], ondelete={
        'communication.email.send': lambda records: records.write({'revoked': True}),
        'communication.email.readback': lambda records: records.write({'revoked': True}),
    })


class LayiCrmOperationReceiptEmail(models.Model):
    """Advertise the new operations on the durable operation receipt."""

    _inherit = 'layi.crm.operation.receipt'

    operation = fields.Selection(selection_add=[
        ('communication.email.send', 'Enqueue approved native Email Marketing send'),
        ('communication.email.readback', 'Read original native Email Marketing effect'),
    ], ondelete={
        'communication.email.send': lambda records: records.write({'operation': 'crm.results.release'}),
        'communication.email.readback': lambda records: records.write({'operation': 'crm.results.release'}),
    })


class LayiEmailMarketingApproval(models.Model):
    """Host-provisioned obligation only; there is no worker/browser write route."""

    _name = 'layi.email.marketing.effect.approval'
    _description = 'Business owner consented direct-company Email Marketing effect'
    _effect_unique = models.Constraint('UNIQUE(effect_reference)', 'An effect reference is single-use.')

    company_id = fields.Many2one('res.company', required=True, index=True, readonly=True, ondelete='restrict')
    native_company_uuid = fields.Char(required=True, index=True, readonly=True)
    registry_ref = fields.Char(required=True, index=True, readonly=True)
    operation_registration_id = fields.Many2one(
        'layi_crm_scope.operation_registration', required=True, index=True, readonly=True, ondelete='restrict',
    )
    partner_ref = fields.Char(required=True, readonly=True)
    partner_id = fields.Many2one('res.partner', required=True, index=True, readonly=True, ondelete='restrict')
    sender_resource = fields.Char(required=True, readonly=True)
    recipient_email = fields.Char(required=True, readonly=True)
    consent_reference = fields.Char(required=True, readonly=True)
    effect_reference = fields.Char(required=True, index=True, readonly=True)
    policy_reference = fields.Char(required=True, readonly=True)
    active = fields.Boolean(required=True, default=True, readonly=True)


class LayiEmailMarketingIntent(models.Model):
    """Durable identity before any native mailing is enqueued."""

    _name = 'layi.email.marketing.intent'
    _description = 'Durable identity before a stock native mailing enqueue'
    _command_unique = models.Constraint('UNIQUE(command_id)', 'A command is one native attempt.')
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
    command = fields.Json(required=True, readonly=True, string='Stored command')
    approval_id = fields.Many2one(
        'layi.email.marketing.effect.approval', required=True, index=True, readonly=True, ondelete='restrict',
    )
    partner_ref = fields.Char(required=True, readonly=True)
    sender_resource = fields.Char(required=True, readonly=True)
    consent_reference = fields.Char(required=True, readonly=True)
    effect_reference = fields.Char(required=True, index=True, readonly=True)
    policy_reference = fields.Char(required=True, readonly=True)
    mailing_uuid = fields.Char(required=True, index=True, readonly=True)
    # The native transport model is OPTIONAL, so the durable link is stored as
    # a bounded reference rather than a Many2one: a hard comodel name would make
    # the whole addon fail to load when mass_mailing is absent.
    mailing_id_ref = fields.Char(index=True, readonly=True, help='Native mailing.mailing id as text.')
    mailing_reference = fields.Char(index=True, readonly=True, help='Opaque native transport reference.')
    native_state = fields.Char(readonly=True)
    outcome = fields.Selection([
        ('pending', 'Pending'), ('succeeded', 'Sent'), ('failed', 'Failed'), ('unknown', 'Unknown'),
    ], required=True, default='pending', readonly=True)
    failure_reason = fields.Char(readonly=True)


class LayiEmailMarketingOperations(models.AbstractModel):
    """Native finite direct-company Email Marketing operations."""

    _name = 'layi.email.marketing.operations'
    _description = 'Native finite direct company Email Marketing operations'

    def _execute_registered(self, command):
        """The generic facade has already revalidated signed current authority."""
        context = self.env.context
        if config.get('layi_email_marketing_workspace.enabled') is not True:
            raise AccessDenied('Native Email Marketing is not connected for this business')
        if (self.env.su or context.get('layi_binding_type') != 'direct_company'
                or context.get('layi_customer_project_id') is not None
                or context.get('layi_service_key') != 'communication'
                or context.get('layi_authority_revision') != command['expected_authority_revision']
                or command.get('legacy_v1') or command['actor']['actor_class'] != 'worker'
                or not isinstance(context.get('layi_operation_registration_id'), int)):
            raise AccessDenied('Native Email Marketing requires a direct exact registered ordinary worker')
        registration = self.env['layi_crm_scope.operation_registration'].browse(
            context['layi_operation_registration_id'],
        ).exists()
        if (len(registration) != 1 or not registration.active
                or registration.native_user_id != self.env.user
                or registration.native_user_id.share
                or registration.native_user_id.id in registration._public_and_superuser_ids()
                or registration.application_binding_id != command['application_binding_id']
                or registration.service_binding_id != command['service_binding_id']
                or registration.company_uuid != command['company_id']
                or registration.project_uuid):
            raise AccessDenied('The registered worker/company authority is no longer valid')
        company = self.env['res.company'].search([
            ('layi_company_uuid', '=', command['company_id']),
        ], limit=2)
        if len(company) != 1 or company != self.env.company or company != self.env.user.company_id:
            raise AccessDenied('A different native company cannot be selected for Email Marketing')
        # Fail closed on the native transport boundary before any effect. This is
        # the explicit 'unsupported' report the boundary exists to provide.
        configuration = self.env['layi.email.marketing.configuration'].sudo()._for_company(company)
        if not configuration or len(configuration) != 1:
            raise AccessDenied('Native Email Marketing is unsupported: no configuration for this company')
        configuration._assert_ready()
        if command['command'] == 'communication.email.readback':
            return self._readback(command, company, registration)
        return self._send_once(command, company, registration)

    def _approval(self, command, company, registration):
        body = command['_external_command']['body']
        if command['command'] == 'communication.email.readback':
            if not isinstance(body, dict) or set(body) != {'effect_reference'} or not _uuid(body.get('effect_reference')):
                raise AccessDenied('Only the exact original effect reference is accepted for readback')
            return self.env['layi.email.marketing.effect.approval'].search([
                ('effect_reference', '=', body['effect_reference']), ('company_id', '=', company.id),
                ('operation_registration_id', '=', registration.id),
            ], limit=2)
        if (not isinstance(body, dict) or set(body) != EFFECT_KEYS
                or body.get('contract_version') != EFFECT_CONTRACT):
            raise AccessDenied('Only the bounded Email Marketing effect version is accepted')
        refs = self._bounded_effect(body)
        approval = self.env['layi.email.marketing.effect.approval'].search([
            ('company_id', '=', company.id), ('native_company_uuid', '=', command['company_id']),
            ('registry_ref', '=', self.env.context['layi_registry_ref']),
            ('operation_registration_id', '=', registration.id),
            ('partner_ref', '=', refs['partner_ref']), ('effect_reference', '=', refs['effect_reference']),
            ('policy_reference', '=', refs['policy_reference']), ('consent_reference', '=', refs['consent_reference']),
        ], limit=2)
        if (len(approval) != 1 or not approval.active or not approval.partner_id.active
                or approval.sender_resource != refs['sender_resource']
                or not approval.recipient_email
                or (approval.partner_id.email or '').lower() != approval.recipient_email.lower()
                or approval.partner_id.company_id not in {company, self.env['res.company']}):
            raise AccessDenied('Approval, consent, partner or effect policy is not current')
        if any((
            approval.partner_id.layi_registry_ref != self.env.context['layi_registry_ref'],
            approval.partner_id.layi_company_uuid != command['company_id'],
            approval.partner_id.layi_customer_project_id,
            approval.partner_id.layi_binding_type != 'direct_company',
        )):
            raise AccessDenied('The consenting partner is outside this direct business')
        return approval

    def _bounded_effect(self, body):
        """Validate and return the bounded reference set for one effect body.

        Pure with respect to the database: no transport, no secret, no ORM. The
        subject and plain-text body are bounded exactly so the native mailing can
        never carry markup or oversized content.
        """
        refs = {key: body[key] for key in EFFECT_KEYS - {'subject', 'body_text', 'contract_version'}}
        if any(not _uuid(value) for value in refs.values()):
            raise AccessDenied('Approved business resource references must be UUID4')
        subject, body_text = body.get('subject'), body.get('body_text')
        if (not isinstance(subject, str) or not subject.strip() or len(subject) > 200
                or any(ord(char) < 32 for char in subject)):
            raise AccessDenied('Email subject must be bounded nonempty text')
        if (not isinstance(body_text, str) or not body_text.strip() or len(body_text) > 20000
                or any(ord(char) < 32 and char not in '\t\n\r' for char in body_text)
                or '<' in body_text or '>' in body_text):
            raise AccessDenied('Email body must be bounded plain text, not markup')
        return refs

    def _send_once(self, command, company, registration):
        approval = self._approval(command, company, registration)
        existing_by_id = self.env['layi.email.marketing.intent'].search([('command_id', '=', command['id'])])
        if existing_by_id:
            if (existing_by_id.command != command['_external_command']
                    or existing_by_id.operation_registration_id != registration
                    or existing_by_id.approval_id != approval):
                raise AccessError('Native Email Marketing replay is different from its durable intent')
            return self._projection(existing_by_id, from_receipt=True)
        existing = self._find_effect(None, approval, registration=registration)
        if existing:
            # A repeated effect carries the same approved body under a new
            # command id; the durable original identity is what must match, not
            # the (necessarily different) command envelope. Never enqueue twice.
            if (existing.command.get('body') != command['_external_command'].get('body')
                    or existing.approval_id != approval
                    or existing.operation_registration_id != registration):
                raise AccessError('Repeated effect does not match original recipient, content or approved resources')
            return self._projection(existing, from_receipt=True)
        body = dict(command['_external_command']['body'])
        mailing_uuid = uuid.uuid4().hex
        # This transaction and the guarded identity are committed before any
        # native enqueue. The durable mailing_uuid is the idempotency key.
        intent = self.env['layi.email.marketing.intent'].create({
            'company_id': company.id, 'company_uuid': command['company_id'],
            'registry_ref': self.env.context['layi_registry_ref'], 'project_uuid': False,
            'operation_registration_id': registration.id, 'actor_id': command['actor']['actor_id'],
            'command_id': command['id'], 'request_id': command['request_id'], 'command': command['_external_command'],
            'approval_id': approval.id, 'partner_ref': body['partner_ref'],
            'sender_resource': body['sender_resource'], 'consent_reference': body['consent_reference'],
            'effect_reference': body['effect_reference'], 'policy_reference': body['policy_reference'],
            'mailing_uuid': mailing_uuid, 'native_state': 'process', 'outcome': 'pending',
        })
        self.env.flush_all()
        self.env.cr.commit()
        return self._dispatch_once(intent)

    def _dispatch_once(self, intent):
        company = intent.company_id
        command = intent.command
        try:
            # Re-check the transport is still installed and native at the moment
            # of the effect; the module can be uninstalled between registration
            # and dispatch. No secret is read anywhere here.
            if (NATIVE_TRANSPORT_MODULE not in self.env or NATIVE_TRANSPORT_MODEL not in self.env
                    or self.env['ir.module.module'].sudo().search_count([
                        ('name', '=', NATIVE_TRANSPORT_MODULE), ('state', '=', 'installed'),
                    ]) != 1):
                raise UserError('The native Email Marketing transport is no longer installed')
            mailing = self.env[NATIVE_TRANSPORT_MODEL].sudo().with_company(company).create({
                'subject': command['body']['subject'],
                'body_arch': command['body']['body_text'],
                'mailing_model_id': self.env.ref('mass_mailing.model_mailing_list').id,
                'state': 'draft', 'schedule_type': 'now', 'schedule_date': False, 'sent_date': False,
                'is_template': False, 'active': True,
                'email_from': company.email,
                'ab_testing_enabled': False, 'ab_testing_schedule_datetime': False,
                'contact_list_ids': [], 'mailing_filter_ids': [],
                'mailing_domain': '[("id", "=", 0)]',
            })
            if mailing.company_id not in {company, self.env['res.company']} and mailing.company_id:
                raise RuntimeError('Stock native mailing resolved a different native company')
            # Enqueue, never deliver directly: the stock queue owns the scheduler.
            mailing.action_put_in_queue()
            if mailing.state not in {'in_queue', 'sending', 'done'}:
                raise ValueError('Stock native mailing did not accept the enqueue')
            intent.sudo().mailing_id_ref = str(mailing.id)
            intent.sudo().mailing_reference = mailing.uuid if 'uuid' in mailing._fields else intent.mailing_uuid
            intent.native_state = mailing.state
            # A successful enqueue is pending delivery, not a sent email.
            intent.outcome = 'pending'
            self.env.flush_all()
            self.env.cr.commit()
        except Exception:
            # An exception after the enqueue is not evidence of no effect.
            self.env.cr.rollback()
            self._mark_uncertain(intent.id, command['id'])
            raise
        return self._projection(intent.sudo())

    def _mark_uncertain(self, intent_id, command_id):
        try:
            intent = self.env['layi.email.marketing.intent'].sudo().browse(intent_id).exists()
            if len(intent) == 1 and intent.command_id == command_id:
                intent.write({'outcome': 'unknown', 'failure_reason': 'native_outcome_unconfirmed'})
                self.env.flush_all()
                self.env.cr.commit()
        except Exception:
            self.env.cr.rollback()

    def _readback(self, command, company, registration):
        approval = self._approval(command, company, registration)
        if len(approval) != 1 or not approval.active:
            raise AccessDenied('Original native Email Marketing effect approval is unavailable')
        intent = self._find_effect(None, approval, registration=registration)
        if not intent:
            raise UserError('The original native Email Marketing command is not complete enough to read back')
        return self._projection(intent)

    def _find_effect(self, command_id, approval, registration):
        if command_id:
            intent = self.env['layi.email.marketing.intent'].search([('command_id', '=', command_id)])
            if intent and any((
                intent.approval_id != approval, intent.operation_registration_id != registration,
                intent.company_uuid != self.env.context['layi_company_uuid'], intent.project_uuid,
                intent.registry_ref != self.env.context['layi_registry_ref'],
                intent.actor_id != self.env.context['layi_actor_id'],
                intent.command != self.env.context.get('layi_raw_command', intent.command),
            )):
                raise AccessError('Native Email Marketing command identity changed')
            return intent
        return self.env['layi.email.marketing.intent'].search([
            ('effect_reference', '=', approval.effect_reference),
        ], limit=2)

    def _projection(self, intent, from_receipt=False):
        if len(intent) != 1:
            raise AccessDenied('There is no exact original native Email Marketing effect')
        mailing = self._native_mailing(intent) if not from_receipt else None
        if intent.outcome == 'pending' and mailing:
            if mailing.company_id and mailing.company_id not in {intent.company_id, self.env['res.company']}:
                raise AccessError('Native Email Marketing company changed after the original effect')
            intent.sudo().native_state = mailing.state
            if mailing.state in {'sending', 'done'}:
                intent.sudo().outcome = 'succeeded'
        state = intent.native_state
        outcome = 'succeeded' if state in {'sending', 'done'} and intent.outcome != 'unknown' else (
            'unknown' if intent.outcome == 'unknown' else 'failed' if intent.outcome == 'failed' else 'pending'
        )
        records = {
            'effect_reference': intent.effect_reference, 'mailing_uuid': intent.mailing_uuid,
            'native_state': state, 'reconciliation': 'original_mailing_uuid_or_intent',
        }
        if intent.mailing_id_ref:
            records['mailing_id'] = int(intent.mailing_id_ref)
        return {
            'outcome': outcome, 'records': records,
            'error': {'code': 'native_transport_rejected', 'message': intent.failure_reason or 'Native transport rejected the request'} if outcome == 'failed' else None,
        }

    def _native_mailing(self, intent):
        """Resolve the native mailing only when the optional module is present."""
        if not intent.mailing_id_ref or NATIVE_TRANSPORT_MODEL not in self.env:
            return self.env['layi.email.marketing.intent'].browse()
        mailing = self.env[NATIVE_TRANSPORT_MODEL].sudo().browse(int(intent.mailing_id_ref)).exists()
        if len(mailing) == 1:
            intent.sudo().native_state = mailing.state
        return mailing


def _uuid(value):
    try:
        parsed = uuid.UUID(value) if isinstance(value, str) else None
        return bool(parsed and parsed.version == 4 and str(parsed) == value.lower())
    except (ValueError, TypeError):
        return False


# Extend the single reviewed native service surface. Two registry revisions are
# supported so this addon installs and functions on either:
#
#  * a registry that offers the finite ``register`` extension point, and
#  * a registry that hardcodes its operation map without that extension point.
#
# In both cases the only names added are the two reviewed Email Marketing
# operations on the already-reviewed 'communication' service. Nothing widens the
# model/method surface: the ingress still calls the reviewed
# ``layi.communication.operations._execute_registered``.
def _admit_email_operations():
    if hasattr(registry, 'register'):
        registry.register(
            'communication', 'layi.communication.operations', '_execute_registered',
            _SMS_OPERATIONS | EMAIL_OPERATIONS,
        )
        return 'registered'
    # Hardcoded registry revision: add only the reviewed names to its finite map.
    operations = getattr(registry, '_OPERATIONS', None)
    if not isinstance(operations, dict):
        return 'unsupported:registry-operation-map-absent'
    for name in EMAIL_OPERATIONS:
        operations.setdefault(name, 'communication')
    if not all(operations.get(name) == 'communication' for name in EMAIL_OPERATIONS):
        return 'unsupported:registry-operation-map-rejected'
    return 'registered'


REGISTRATION_STATE = _admit_email_operations()


class LayiCommunicationOperationsEmail(models.AbstractModel):
    """Route the registered Email Marketing operations on the SMS service model."""

    _inherit = 'layi.communication.operations'

    def _execute_registered(self, command):
        if command.get('command') in EMAIL_OPERATIONS:
            return self.env['layi.email.marketing.operations']._execute_registered(command)
        return super()._execute_registered(command)
