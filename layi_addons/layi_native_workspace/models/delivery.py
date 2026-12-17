# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
"""Native Delivery.Intent reconciler; receipt is no business or worker outcome."""
import base64
import hashlib
import hmac
import json
import uuid
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessDenied
from odoo.tools import config

from .contracts import DELIVERY_CONTRACT, digest, uuid4, validate_reference


class LayiNativeDelivery(models.Model):
    _name = 'layi.native.delivery'
    _description = 'Exact native Delivery.Intent, never a worker/business completion verdict'
    _delivery_unique = models.Constraint('UNIQUE(delivery_id)', 'One immutable Delivery.Intent identity.')
    _command_unique = models.Constraint('UNIQUE(idempotency_key)', 'An accepted command cannot be silently reinterpreted.')
    _message_unique = models.UniqueIndex('(native_message_id) WHERE native_message_id > 0')
    _lease_unique = models.UniqueIndex('(lease_id) WHERE lease_id <> \'\' AND native_message_id = 0')
    binding_id = fields.Many2one('layi.native.binding', required=True, readonly=True, ondelete='restrict')
    delivery_id = fields.Char(required=True, readonly=True, index=True)
    idempotency_key = fields.Char(required=True, readonly=True, index=True)
    external_id = fields.Char(required=True, readonly=True)
    as_native_user_id = fields.Integer(required=True, readonly=True)
    native_message_id = fields.Integer(required=True, default=0, readonly=True, index=True)
    command_digest = fields.Char(required=True, readonly=True)
    payload = fields.Json(required=True, readonly=True)
    result_readback = fields.Json(readonly=True)
    state = fields.Selection([('pending', 'Pending'), ('unknown', 'Unknown'), ('delivered', 'Delivered'), ('rejected', 'Rejected')], required=True, default='pending', readonly=True)
    accepted_at = fields.Datetime(readonly=True)
    attempt_count = fields.Integer(default=0, readonly=True)
    lease_id = fields.Char(readonly=True)
    lease_expires_at = fields.Datetime(readonly=True)
    external_context = fields.Json(readonly=True)
    receipt_id = fields.Char(readonly=True)
    failure_reason = fields.Char(readonly=True)
    first_observed_at = fields.Datetime(default=fields.Datetime.now, required=True, readonly=True)
    altered_message_signature = fields.Char(readonly=True)

    def write(self, values):
        if values.keys() & {'binding_id', 'delivery_id', 'idempotency_key', 'external_id', 'command_digest', 'payload', 'as_native_user_id'}:
            raise AccessDenied(_('An accepted native delivery command cannot be rebound or changed.'))
        if 'native_message_id' in values and (type(values['native_message_id']) is not int or values['native_message_id'] < 0):
            raise AccessDenied(_('A native message identity must be a nonnegative actual mail.message ID.'))
        return super().write(values)

    def _signing_key(self):
        try:
            value = base64.b64decode(config.get('layi_native_workspace.delivery_signing_key', ''), validate=True)
        except (ValueError, TypeError):
            value = b''
        if len(value) < 32:
            raise AccessDenied(_('A distinct delivery signing key is required by the integration admission.'))
        return value

    def signature(self, payload):
        return hmac.new(self._signing_key(), canonical(payload).encode(), hashlib.sha256).hexdigest()

    def deliver(self, raw):
        for field in ('deliveryId', 'idempotencyKey', 'externalId'):
            uuid4(raw[field], field)
        if len({raw['deliveryId'], raw['idempotencyKey'], raw['externalId']}) != 3:
            raise AccessDenied(_('Adapter identity, command key and source message identity remain distinct.'))
        binding = self.env['layi.native.thread'].binding_by_id(raw['threadId'], 'write')
        person = self.env['layi.native.person'].search([('native_user_id', '=', raw['asUserId']), ('active', '=', True)], limit=1)
        if raw['asUserId'] != self.env.user.id or raw['asUserId'] != config.get('layi_native_workspace.delivery_author_uid'):
            raise AccessDenied(_('Delivery must use the configured ordinary native delivery author, not an arbitrary user.'))
        if not person:
            raise AccessDenied(_('Delivery requires an exact registered native author, not display/email authority.'))
        if person.native_user_id != self.env.user:
            raise AccessDenied(_('Only the configured native author context can create its delivery intent.'))
        context = raw['context']
        if (type(context) is not dict or set(context) != {'projectConfinement', 'workerReference', 'workspaceReference'}
                or context['projectConfinement'] != 'not-established'
                or not isinstance(context.get('workerReference'), str)
                or not context['workerReference']):
            # Task46 authenticates the caller and validates Task44's reference
            # graph at the service boundary; this addon is not that authority.
            raise AccessDenied(_('An admission-bound external worker/run reference is required; no unbound global bot.'))
        reference = validate_reference(context['workspaceReference'], binding)
        if reference['referenceKey'] != context['workerReference']:
            raise AccessDenied(_('Worker reference must be the Task44 referenceKey, not an undeclared worker name.'))
        payload = {
            'deliveryId': raw['deliveryId'], 'idempotencyKey': raw['idempotencyKey'], 'externalId': raw['externalId'],
            'threadId': binding.thread_id, 'nativeRef': self.env['layi.native.thread'].native_ref(binding),
            'authorUserId': person.native_user_id.id, 'body': raw['body'], 'files': raw['files'],
            'context': raw['context'], 'replyTo': raw.get('replyTo'),
        }
        if (self.env.context.get('layi_native_delivery_signature') != self.signature(payload)
                or self.env.context.get('layi_native_delivery_admitted') is not True):
            raise AccessDenied(_('Invalid Task46 delivery signature/admission for this exact native command.'))
        previous = self.search([('idempotency_key', '=', raw['idempotencyKey'])], limit=1)
        if previous:
            if previous.command_digest != digest(payload):
                raise AccessDenied(_('Command replay differs from the admitted native delivery intent.'))
            if previous.state == 'delivered' and self.env['mail.message'].browse(previous.native_message_id).exists():
                return previous
            return self.env['layi.native.delivery'].reconcile(
                previous, lease_id=str(uuid.uuid4()),
            )
        as_user = person.native_user_id
        native = binding.native_thread().with_user(as_user)
        if not native.has_access('read'):
            raise AccessDenied(_('Exact delivery author cannot access this native discussion.'))
        if binding.is_channel and as_user.partner_id not in native.channel_member_ids.partner_id:
            raise AccessDenied(_('Registered native author is not a current participant.'))
        self.env['layi.native.commands'].render_content(raw['body'])
        self.env['layi.native.commands']._files(raw)
        row = self.create({
            'binding_id': binding.id, 'delivery_id': raw['deliveryId'], 'idempotency_key': raw['idempotencyKey'],
            'external_id': raw['externalId'], 'as_native_user_id': as_user.id, 'payload': payload,
            'command_digest': digest(payload), 'external_context': raw['context'],
            'lease_id': str(uuid.uuid4()), 'lease_expires_at': fields.Datetime.now() + timedelta(minutes=5),
            'attempt_count': 1,
        })
        row.lock_for_update()
        # Native communication and source event are co-located in this normal
        # Odoo transaction. Tests interrupt this boundary from the commit-side
        # receiver to produce an unknown outcome, not a fictional email reply.
        # Odoo transaction. Never report an effect before this transaction commits.
        body = self.env['layi.native.commands'].with_user(as_user).with_context(
            layi_native_external_actor_key=raw['externalId'], layi_native_delivery_row_id=row.delivery_id,
            layi_native_from_delivery=True, layi_native_expected_message_id=None,
            layi_native_bound_ref=(binding.record_model, binding.record_id),
        )._post_to(binding.with_user(as_user).with_context(
            layi_native_delivery_row_id=row.delivery_id,
            layi_native_external_actor_key=raw['externalId'],
            layi_native_delivery_payload=self.env.context.get('layi_native_delivery_payload'),
        ), raw)
        if body.model != binding.record_model or body.res_id != binding.record_id:
            raise AccessDenied(_('Native delivery cannot change the exact native thread target.'))
        if not body.exists():
            raise AccessDenied(_('Delivery must produce an actual persisted native mail.message.'))
        row = self.env['layi.native.delivery'].browse(row.id).exists()
        if len(row) != 1:
            raise AccessDenied(_('Delivery ledger must be readable before native completion proof.'))
        row = row.with_user(as_user)
        self.validate_native_message(row, body)
        if not self.env['mail.message'].with_user(as_user).browse(body.id).exists():
            raise AccessDenied(_('Native mail.message readback is unavailable.'))
        row.write({
            'native_message_id': body.id, 'state': 'delivered', 'accepted_at': fields.Datetime.now(),
            'receipt_id': str(uuid.uuid4()), 'lease_id': False, 'lease_expires_at': False,
            'result_readback': self._message_readback(body),
        })
        return row

    @staticmethod
    def _message_readback(message):
        return {'nativeMessageId': message.id, 'model': message.model, 'resId': message.res_id,
                'fullDigest': hashlib.sha256(str(message.body or '').encode()).hexdigest(),
                'messageChecksum': hashlib.sha256(str(message.body or '').encode()).hexdigest(),
                'attachmentIds': message.attachment_ids.ids,
                'fileDigests': [{'attachmentId': row.id, 'sha256': hashlib.sha256(bytes(row.raw)).hexdigest(),
                                 'nativeChecksum': {'algorithm': 'sha1', 'value': row.checksum}} for row in message.attachment_ids]}

    def validate_native_message(self, row, message):
        binding = self.env['layi.native.thread'].binding_by_id(row.binding_id.thread_id)
        if message.model != binding.record_model or message.res_id != binding.record_id or message.message_type != 'comment':
            raise AccessDenied(_('Native delivery target and actual mail.message refs must match exactly.'))
        if message.author_id != self.env['res.users'].browse(row.as_native_user_id).partner_id:
            raise AccessDenied(_('Native message author differs from the exact approved delivery author.'))

    def has_signing_key(self):
        try:
            self._signing_key()
            return True
        except AccessDenied:
            return False

    def by_delivery_id(self, value):
        uuid4(value, 'Delivery ID')
        row = self.search([('delivery_id', '=', value)], limit=1)
        if len(row) != 1:
            raise AccessDenied(_('Unknown native delivery command identity.'))
        return row

    def readback(self, row):
        native = self.env['mail.message'].browse(row.native_message_id).exists() if row.native_message_id else self.env['mail.message']
        if native:
            native.check_access('read')
        return row, native

    def receipt(self, row):
        row, message = self.readback(row)
        status = 'unknown' if row.state == 'delivered' and not message else row.state
        full = self._message_readback(message) if message else {}
        return {
            'contract': DELIVERY_CONTRACT, 'deliveryId': row.delivery_id, 'idempotencyKey': row.idempotency_key,
            'externalId': row.external_id, 'nativeMessageId': row.native_message_id if message else None, 'state': status,
            'nativeDelivery': status == 'delivered', 'workerCompleted': False, 'businessAccepted': False,
            'nativeRevision': row.attempt_count, 'receiptId': row.receipt_id,
            'threadId': row.binding_id.thread_id, 'nativeRef': self.env['layi.native.thread'].native_ref(row.binding_id),
            'messageChecksum': full.get('messageChecksum'), 'fullDigest': full.get('fullDigest'),
            'attachmentIds': full.get('attachmentIds', []),
            'reconciliation': {'attempts': row.attempt_count, 'maxAttempts': 5, 'reason': row.failure_reason},
        }

    def reconcile(self, row, lease_id):
        uuid4(lease_id, 'delivery attempt lease')
        row.ensure_one()
        if row.as_native_user_id != self.env.user.id:
            raise AccessDenied(_('Only the exact native delivery author may reconcile this intent.'))
        if row.command_digest != digest(row.payload):
            raise AccessDenied(_('The immutable delivery command digest no longer matches its stored intent.'))
        validate_reference(row.external_context.get('workspaceReference'), row.binding_id)
        if row.state == 'delivered' and self.env['mail.message'].browse(row.native_message_id).exists():
            return self.receipt(row)
        if row.delivery_id not in self.env.context.get('layi_native_transport_delivery_ids', set()):
            raise AccessDenied(_('Reconciliation is only for the exact registered delivery command.'))
        if row.lease_id and row.lease_expires_at and row.lease_expires_at > fields.Datetime.now():
            if lease_id != row.lease_id:
                raise AccessDenied(_('Another active integration lease holds this delivery.'))
            if row.state in {'pending', 'unknown'} and row.attempt_count > 1:
                return self.receipt(row)
        row.lock_for_update()
        if row.attempt_count >= 5:
            raise AccessDenied(_('Native delivery attempt budget exhausted; operator reconciliation is required.'))
        if row.state == 'delivered':
            return self.receipt(row)
        row.write({'lease_id': lease_id, 'lease_expires_at': fields.Datetime.now() + timedelta(seconds=30),
                   'attempt_count': row.attempt_count + 1})
        event = self.env['layi.native.event'].search([
            ('binding_id', '=', row.binding_id.id), ('source_delivery_id', '=', row.delivery_id),
            ('event_type', '=', 'message.created'),
        ], order='id', limit=1)
        message = self.env['mail.message'].browse(event.native_message_id).exists() if event else self.env['mail.message']
        if message:
            self._validate_existing_native(row, message)
            row.write({'state': 'delivered', 'accepted_at': fields.Datetime.now(),
                       'receipt_id': row.receipt_id or str(uuid.uuid4()),
                       'result_readback': self._message_readback(message)})
        row.write({'state': 'delivered' if message else 'unknown',
                   'failure_reason': False if message else 'no-durable-native-message; new worker intent required',
                   'lease_id': False, 'lease_expires_at': False})
        return self.receipt(row)


    def _validate_existing_native(self, row, message):
        self.validate_native_message(row, message)
        message.check_access('read')
        # Current message content may be edited independently. Reconciliation
        # returns its actual current native digest and edit provenance, not the
        # original command digest masquerading as the current message checksum.
        if not message.body:
            raise AccessDenied(_('Native delivered message has no actual native body.'))


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


