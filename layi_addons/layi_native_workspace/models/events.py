# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
"""Immutable native source facts, SHA-256 digests and explicit version URIs."""
import base64
import hashlib
import hmac
import logging
import uuid
from datetime import timedelta
from contextlib import closing

from odoo import _, api, fields, models
from odoo.exceptions import AccessDenied
from odoo.tools import config

from .contracts import CONTRACT_VERSION, DIGEST_NAMESPACE, SOURCE_CONTRACT, canonical, digest

RECORD_EVENT_TYPE = 'record.changed'
# ADR-026 §5: organic human change origin. A delivery-caused change is 'delivery'.
DEFAULT_RECORD_ORIGIN = 'human'

_logger = logging.getLogger(__name__)


class LayiNativeEvent(models.Model):
    _name = 'layi.native.event'
    _description = 'Immutable native source event; observation is not worker/business outcome'
    _event_unique = models.Constraint('UNIQUE(source_event_id)', 'Native event identity must be unique.')
    _revision_check = models.Constraint('CHECK(native_revision > 0)', 'Every native change has a positive revision.')
    _lease_unique = models.UniqueIndex('(delivery_lease_id) WHERE delivery_lease_id <> \'\' AND source_delivery_id IS NULL')

    binding_id = fields.Many2one('layi.native.binding', required=True, readonly=True, ondelete='restrict')
    source_event_id = fields.Char(required=True, readonly=True, index=True)
    native_message_id = fields.Integer(readonly=True, index=True)
    event_type = fields.Char(required=True, readonly=True)
    native_revision = fields.Integer(required=True, readonly=True)
    origin = fields.Selection([('human', 'Human'), ('delivery', 'Adapter'), ('external', 'Other native actor')], required=True, readonly=True)
    actor_user_id = fields.Integer(readonly=True)
    external_actor_key = fields.Char(readonly=True)
    payload = fields.Json(required=True, readonly=True)
    payload_digest = fields.Char(required=True, readonly=True)
    event_signature = fields.Char(required=True, readonly=True)
    software_hash = fields.Char(required=True, readonly=True)
    observed_at = fields.Datetime(required=True, default=fields.Datetime.now, readonly=True)
    delivery_lease_id = fields.Char(readonly=True, index=True)
    delivery_attempts = fields.Integer(required=True, default=0, readonly=True)
    delivery_lease_expires_at = fields.Datetime(readonly=True)
    delivery_id = fields.Char(readonly=True)
    source_delivery_id = fields.Char(readonly=True)
    acknowledgement_id = fields.Char(readonly=True)
    acknowledged_at = fields.Datetime(readonly=True)
    last_error = fields.Char(readonly=True)

    def write(self, values):
        if values.keys() - {'delivery_lease_id', 'delivery_attempts', 'delivery_id', 'acknowledged_at', 'acknowledgement_id', 'last_error', 'source_delivery_id', 'delivery_lease_expires_at'}:
            raise AccessDenied(_('Native event identity/content/revisions/signatures are immutable.'))
        return super().write(values)

    def unlink(self):
        raise AccessDenied(_('Native committed source facts cannot be deleted by this facade.'))


class LayiNativeEvents(models.AbstractModel):
    _name = 'layi.native.events'
    _description = 'Persist native changes and publish only after their real DB commit'

    def key(self, required=False):
        try:
            result = base64.b64decode(config.get('layi_native_workspace.event_signing_key', ''), validate=True)
        except (ValueError, TypeError):
            result = b''
        if required and len(result) < 32:
            raise AccessDenied(_('A configured native event signing key is required.'))
        return result if len(result) >= 32 else None

    def has_signing_key(self):
        return self.key(required=False) is not None

    def register(self, binding, event_type, *, message=None, payload=None, record=None, record_manifest=None):
        if not binding or not binding.exists():
            return self.env['layi.native.event']
        if event_type == RECORD_EVENT_TYPE:
            return self.register_record(
                binding, record=record, record_manifest=record_manifest, payload=payload)
        if record is not None or record_manifest is not None:
            raise AccessDenied(_('A record payload is only valid for the record.changed event type.'))
        previous = self.search_last(binding, message.id if message else None)
        key = self.key(required=False)
        fixed_message_id = message.id if message and message.exists() else False
        delivery_key = self.env.context.get('layi_native_external_actor_key')
        source_delivery_id = self.env.context.get('layi_native_delivery_row_id')
        if message and message.exists():
            previous_delivery = self.env['layi.native.delivery'].search([
                ('binding_id', '=', binding.id), ('native_message_id', '=', message.id),
            ], limit=1)
            if not source_delivery_id and previous_delivery:
                source_delivery_id = previous_delivery.delivery_id
        if source_delivery_id:
            delivery = self.env['layi.native.delivery'].search([('delivery_id', '=', source_delivery_id)], limit=1)
            if (len(delivery) != 1 or delivery.binding_id != binding or delivery.as_native_user_id != self.env.uid
                    or delivery.external_id != delivery_key or delivery.state not in {'pending', 'delivered'}
                    or (message and delivery.native_message_id not in {0, message.id})
                    or (not message and delivery.native_message_id <= 0)):
                raise AccessDenied(_('A native delivery source must match its persisted command, worker, thread and message.'))
        payload = payload or self.message_payload(message)
        body = {
            'contract': SOURCE_CONTRACT, 'eventId': str(uuid.uuid4()), 'eventType': event_type,
            'provider': 'odoo-community', 'nativeRevision': (previous.native_revision + 1) if previous else 1,
            'databaseRef': self.env['layi.native.contract'].current().database_uuid,
            'threadRef': self.env['layi.native.thread'].native_ref(binding),
            'threadId': binding.thread_id, 'payload': payload,
            'actor': {'nativeUserId': self.env.uid, 'deliveryKey': delivery_key or None},
            'origin': 'delivery' if source_delivery_id else 'human',
            'deliveryId': source_delivery_id or None,
            'digest': digest(payload), 'observedAt': fields.Datetime.to_string(fields.Datetime.now()),
        }
        body['envelopeDigest'] = digest(body)
        row = self.env['layi.native.event'].create({
            'binding_id': binding.id, 'source_event_id': body['eventId'], 'event_type': event_type,
            'native_message_id': fixed_message_id, 'native_revision': body['nativeRevision'],
            'origin': body['origin'], 'source_delivery_id': body['deliveryId'],
            'actor_user_id': self.env.uid,
            'external_actor_key': delivery_key or False, 'payload': body,
            'payload_digest': body['digest'], 'software_hash': digest(CONTRACT_VERSION),
            'event_signature': hmac.new(key, canonical(body).encode(), hashlib.sha256).hexdigest() if key else digest(f'disabled:{body["eventId"]}'),
            # No lease until after commit. A fresh attempt ID is acquired by
            # postcommit publishing or by the bounded integration replay seam.
        })
        @self.env.cr.postcommit.add
        def publish_committed():
            self.publish_committed(row.id)
        return row

    # ------------------------------------------------------------------
    # ADR-026 D1/D3/D5 — record.changed producer (Task 48 S1)
    # ------------------------------------------------------------------
    def resolve_record_subscription(self, binding, *, trigger=None, fields_changed=None, transition=None):
        """S0 registry resolution seam (ADR-026 D2, Task 48 S0).

        Emission of ``record.changed`` is gated by the S0 registry: a matching
        ``layi.native.record.subscription`` row is the *only* authority. No row
        ⇒ no event. The producer never invents a subscription; the server-owned
        registry row is the single writer of this mapping.
        """
        model_name = binding.record_model if binding else None
        return self.env['layi.native.record.subscription'].resolve(
            model_name, trigger or 'on_create_or_write',
            fields_changed=fields_changed, transition=transition)

    def record_payload(self, binding, record, manifest, *, fields_changed=None,
                       change_scope=None, revision=None, write_date=None,
                       transition=None, causation_id=None, previous_event_id=None,
                       conversation_id=None, session_id=None):
        """ADR-026 §4 record payload, grounded in the persisted binding + registry row.

        ``record`` is the live native record that changed; ``manifest`` is the
        resolved S0 subscription mapping ``(binding, worker, project?, authority)``.
        A record payload is never a message payload (R8): it carries
        ``recordRef``/``fieldsChanged``/``revisionDigest``, never ``content``.
        """
        record = record.exists()
        if len(record) != 1:
            raise AccessDenied(_('A persisted native record is required for record.changed.'))
        if record._name != manifest['sourceModel']:
            raise AccessDenied(_('record.changed sourceModel must match the changed native record.'))
        ref = f'odoo://{record._name}/{record.id}'
        fields = list(fields_changed or [])
        if any(not isinstance(name, str) or not name for name in fields):
            raise AccessDenied(_('fieldsChanged is a list of bounded native field names.'))
        fields = sorted(set(fields))
        scoped = self._record_scope(change_scope if change_scope is not None else manifest.get('changeScope'))
        write_value = write_date or (record.write_date.isoformat() if record.write_date else 'unversioned')
        revision_value = revision if revision is not None else record.write_date
        revision_digest = digest([ref, fields, write_value, str(revision_value or '')])
        company_id = manifest.get('companyId') or self.env.company.layi_company_uuid
        causation = causation_id
        if causation is None:
            # An agent delivery's own write (origin='delivery') carries the
            # delivery's outbound_key/deliveryId so the consumer can suppress
            # the echo; an organic/human change carries no causation.
            causation = (self.env.context.get('layi_native_delivery_row_id')
                         or self.env.context.get('layi_native_external_actor_key'))
        origin = 'delivery' if causation else DEFAULT_RECORD_ORIGIN
        previous = previous_event_id
        if previous is None:
            previous = self._matter_previous_event(binding, ref)
        idempotency_key = uuid.uuid5(DIGEST_NAMESPACE, canonical(
            [company_id, manifest['sourceModel'], ref, revision_digest, scoped])).hex
        return {
            'contractVersion': CONTRACT_VERSION,
            'recordRef': ref,
            'sourceApp': manifest['sourceApp'],
            'sourceModel': manifest['sourceModel'],
            'changeScope': scoped,
            'changeScopeDigest': manifest.get('changeScopeDigest') or digest(scoped),
            'trigger': manifest.get('trigger'),
            'fieldsChanged': fields,
            'revisionDigest': revision_digest,
            'revision': write_value,
            'companyId': company_id,
            'projectId': manifest.get('projectRef') or None,
            'targetWorkerRef': manifest['targetWorkerRef'],
            'authorityRef': manifest['authorityRef'],
            'causationId': causation or None,
            'origin': origin,
            'previousEventId': previous or None,
            'idempotencyKey': idempotency_key,
            'registryRevision': manifest.get('registryRevision'),
            'subscriptionId': manifest.get('subscriptionId'),
            'conversationId': conversation_id or None,
            'sessionId': session_id or None,
            'transition': transition or None,
        }

    def _record_scope(self, scope):
        validated = self.env['layi.native.record.subscription']._validated_scope(
            scope or {'kind': 'any'})
        return validated

    def _matter_previous_event(self, binding, record_ref):
        """``previousEventId`` chains the stages of one matter (ADR-026 §5.4)."""
        prior = self.env['layi.native.event'].search([
            ('binding_id', '=', binding.id), ('event_type', '=', RECORD_EVENT_TYPE),
        ], order='id desc')
        for event in prior:
            if (event.payload or {}).get('payload', {}).get('recordRef') == record_ref:
                return event.source_event_id
        return None

    def register_record(self, binding, *, record=None, record_manifest=None, payload=None,
                        fields_changed=None, change_scope=None, transition=None,
                        previous_event_id=None, conversation_id=None, session_id=None):
        """Emit one ``record.changed`` through the shared envelope + outbox.

        Gated by the S0 registry and fenced by ``enforce_company`` (B3 — no dead
        fence). Reuses the same envelope, ``nativeRevision``, HMAC signature and
        ``publish_committed`` outbox as the message path — no new transport.
        """
        if not binding or not binding.exists():
            return self.env['layi.native.event']
        # The record event rides the same fence as every thread read/write path.
        self.env['layi.native.thread'].enforce_company(binding)
        record = record if record is not None else self.env[binding.record_model].browse(binding.record_id)
        record = record.exists()
        if len(record) != 1:
            raise AccessDenied(_('A persisted native record is required for record.changed.'))
        manifest = record_manifest or self.resolve_record_subscription(
            binding, trigger=self.env.context.get('layi_native_record_trigger'),
            fields_changed=fields_changed, transition=transition)
        if int(manifest.get('bindingId') or manifest.get('binding_id') or 0) != binding.id:
            raise AccessDenied(_('The authorizing subscription binding must be the emitted record binding.'))
        # A record payload is never a message payload (R8); the builder is the
        # only place the schema is constructed.
        body_payload = payload or self.record_payload(
            binding, record, manifest, fields_changed=fields_changed,
            change_scope=change_scope, transition=transition,
            previous_event_id=previous_event_id,
            conversation_id=conversation_id, session_id=session_id)
        key = self.key(required=False)
        previous = self.search_last(binding, None)
        delivery_key = self.env.context.get('layi_native_external_actor_key')
        body = {
            'contract': SOURCE_CONTRACT, 'eventId': str(uuid.uuid4()), 'eventType': RECORD_EVENT_TYPE,
            'provider': 'odoo-community', 'nativeRevision': (previous.native_revision + 1) if previous else 1,
            'databaseRef': self.env['layi.native.contract'].current().database_uuid,
            'threadRef': self.env['layi.native.thread'].native_ref(binding),
            'threadId': binding.thread_id, 'payload': body_payload,
            'actor': {'nativeUserId': self.env.uid, 'deliveryKey': delivery_key or None},
            'origin': body_payload.get('origin') or ('delivery' if body_payload.get('causationId') else DEFAULT_RECORD_ORIGIN),
            'deliveryId': body_payload['causationId'] or None,
            'digest': digest(body_payload), 'observedAt': fields.Datetime.to_string(fields.Datetime.now()),
        }
        body['envelopeDigest'] = digest(body)
        row = self.env['layi.native.event'].create({
            'binding_id': binding.id, 'source_event_id': body['eventId'], 'event_type': RECORD_EVENT_TYPE,
            'native_message_id': 0, 'native_revision': body['nativeRevision'],
            'origin': body['origin'], 'source_delivery_id': body['deliveryId'],
            'actor_user_id': self.env.uid,
            'external_actor_key': delivery_key or False, 'payload': body,
            'payload_digest': body['digest'], 'software_hash': digest(CONTRACT_VERSION),
            'event_signature': hmac.new(key, canonical(body).encode(), hashlib.sha256).hexdigest() if key else digest(f'disabled:{body["eventId"]}'),
        })
        @self.env.cr.postcommit.add
        def publish_committed():
            self.publish_committed(row.id)
        return row

    def search_last(self, binding, message_id=None):
        domain = [('binding_id', '=', binding.id)]
        if message_id is not None:
            domain.append(('native_message_id', '=', message_id))
        return self.env['layi.native.event'].search(domain, order='id desc', limit=1)

    def register_file_change(self, message, before, after):
        binding = self.env['layi.native.binding'].for_message(message)
        event_type = 'attachment.removed' if {entry['digest'] for entry in before} - {entry['digest'] for entry in after} else 'attachment.added'
        return self.register(binding, event_type, message=message, payload={
            'threadId': binding.thread_id, 'nativeMessageId': message.id,
            'before': before, 'after': after, 'threadRevision': binding.descriptor_version,
        })

    def message_payload(self, message):
        if len(message) != 1 or not message.exists() or message.message_type not in {'comment', 'email'}:
            raise AccessDenied(_('A persisted native comment/message is required.'))
        binding = self.env['layi.native.binding'].for_message(message)
        from odoo.tools.mail import html_sanitize
        rendered = {'format': 'html', 'text': html_sanitize(str(message.body or ''), sanitize_attributes=True, sanitize_style=True),
                    'html': html_sanitize(str(message.body or ''), sanitize_attributes=True, sanitize_style=True)}
        revisions = self.env['layi.native.event'].search([
            ('binding_id', '=', binding.id), ('native_message_id', '=', message.id),
        ], order='id')
        previous_delivery = self.env['layi.native.delivery'].search([
            ('binding_id', '=', binding.id), ('native_message_id', '=', message.id),
        ], limit=1)
        return {
            'contractVersion': CONTRACT_VERSION, 'nativeMessageId': message.id,
            'threadId': binding.thread_id, 'nativeRef': self.env['layi.native.thread'].native_ref(binding),
            'providerMessageRef': f'odoo://mail.message/{message.id}/v{max(revisions.mapped("native_revision"), default=1)}',
            'authorUserId': message.author_id.user_ids.ids[0] if message.author_id.user_ids else None,
            'deliveryId': previous_delivery.delivery_id or None,
            'replyToNativeMessageId': message.parent_id.id or None,
            'content': rendered, 'attachmentIds': message.attachment_ids.ids,
            'attachments': [self.attachment_manifest(a, binding=binding) for a in message.attachment_ids],
            'parentNativeMessageId': message.parent_id.id or None,
        }

    def attachment_manifest(self, attachment, *, binding=None):
        attachment = attachment.exists()
        if len(attachment) != 1:
            raise AccessDenied(_('The native attachment does not exist.'))
        messages = self.env['mail.message'].search([('attachment_ids', '=', attachment.id)], limit=2)
        if len(messages) != 1:
            raise AccessDenied(_('The attachment has no unique native message context.'))
        binding = binding or self.env['layi.native.binding'].for_message(messages)
        self.env['layi.native.thread'].access(binding)
        attachment.check_access('read')
        content = bytes(attachment.raw)
        parent_version = attachment.write_date.isoformat() if attachment.write_date else 'initial'
        return {
            'contractVersion': CONTRACT_VERSION, 'attachmentId': attachment.id,
            'threadId': binding.thread_id, 'nativeMessageId': messages.id,
            'name': attachment.name, 'mimetype': attachment.mimetype or 'application/octet-stream',
            'size': len(content), 'sha256': hashlib.sha256(content).hexdigest(),
            'nativeChecksum': {'algorithm': 'sha1', 'value': attachment.checksum},
            'revision': f'odoo://ir.attachment/{attachment.id}/{parent_version}/{attachment.checksum}',
            'revisionDigest': digest([attachment.id, attachment.checksum, parent_version]),
            'ownerUserId': attachment.create_uid.id,
            'messageAuthorUserId': messages.author_id.user_ids.ids[0] if messages.author_id.user_ids else None,
            'observedUserId': self.env.uid,
            'actorUserIds': binding.members() if binding.is_channel else [],
            'projectConfinement': 'not-established',
            'readPolicy': {'maxFiles': 8, 'maxBytesPerFile': 2097152, 'maxTotalBytes': 4194304,
                           'maxReadsPerCommand': 8, 'remoteFetch': False},
        }

    def envelope(self, event, attempt_id=None):
        event.ensure_one()
        return {
            'contract': SOURCE_CONTRACT, 'eventId': event.source_event_id,
            'native': event.payload, 'digest': event.payload_digest, 'eventDigest': event.payload.get('envelopeDigest', digest(event.payload)),
            'signature': {
                'algorithm': 'HS256' if self.has_signing_key() else 'unsigned-proof',
                'value': event.event_signature, 'softwareHash': event.software_hash,
            },
            'encryption': {'enabled': False, 'atRest': 'not-established'},
            'attemptId': attempt_id or str(uuid.uuid4()),
            'installRef': self.env['layi.native.contract'].current().installation_id,
        }

    def transport_envelope(self, event):
        return self.envelope(event)

    def publish_committed(self, event_id):
        """Publish one durable event using a fresh lease and independent readback."""
        callback = config.get('layi_native_workspace.event_callback')
        registered = config.get('layi_native_workspace.transport_registered', False)
        registered_transport = config.get('layi_native_workspace.transport_registration')
        if (not callable(callback) or registered is not True
                or not isinstance(registered_transport, dict)
                or registered_transport.get('contractVersion') != 'ODOO-WS-001.native-v1'
                or not self.key(required=True) or not self.env.context.get('layi_native_real_commit')):
            return None
        if self.env.uid == 1 or self.env.su:
            raise AccessDenied(_('Transport must retain an exact ordinary native actor context.'))
        self.env['layi.native.person'].current()
        receipt_id = str(uuid.uuid4())
        with closing(self.pool.cursor()) as cr:
            env = api.Environment(cr, self.env.uid, self.env.context)
            row = env['layi.native.event'].browse(event_id).exists()
            # A new cursor sees committed DB state, never another request's
            # cached or uncommitted local event. Rollback-discarded postcommit
            # callbacks therefore cannot imply an outbox success.
            if not row or row.acknowledged_at or row.delivery_id:
                return None
            row.lock_for_update()
            if row.acknowledged_at or row.delivery_id:
                return None
            now = fields.Datetime.now()
            if row.delivery_lease_id and row.delivery_lease_expires_at and row.delivery_lease_expires_at > now:
                return None
            if type(row.delivery_attempts) is not int or row.delivery_attempts >= 5:
                row.write({'last_error': 'attempt-budget-exhausted'})
                cr.commit()
                return None
            row.write({
                'delivery_lease_id': receipt_id,
                'delivery_attempts': row.delivery_attempts + 1,
                'delivery_lease_expires_at': now + timedelta(seconds=30),
                'delivery_id': False,
                'last_error': False,
            })
            packet = env['layi.native.events'].envelope(row, attempt_id=receipt_id)
            cr.commit()
        try:
            receipt = callback(packet)
        except Exception:
            _logger.warning('Native source event transport pending for committed event %s', event_id, exc_info=True)
            receipt = None
        with closing(self.pool.cursor()) as final_cr:
            env = api.Environment(final_cr, self.env.uid, self.env.context)
            row = env['layi.native.event'].browse(event_id).exists()
            if not row:
                raise RuntimeError('A durable native event cannot be removed during replay')
            row.lock_for_update()
            if row.delivery_lease_id != receipt_id:
                return None
            if digest(row.payload['payload']) != row.payload_digest or digest(row.payload) != digest(packet['native']):
                raise AccessDenied(_('Native source event content must preserve the original immutable digest.'))
            valid = (isinstance(receipt, dict) and receipt.get('accepted') is True
                     and receipt.get('deliveryId') == receipt_id)
            row.write({
                'delivery_lease_id': False,
                'delivery_lease_expires_at': False,
                'delivery_id': receipt_id if valid else False,
                'acknowledged_at': fields.Datetime.now() if valid else False,
                'last_error': False if valid else 'transport-pending',
                'acknowledgement_id': str(uuid.uuid4()) if valid else False,
            })
            final_cr.commit()
        return receipt if valid else None

    def republish_pending(self, thread_id):
        self.env['layi.native.thread'].binding_by_id(thread_id)
        ids = self.env['layi.native.event'].search([
            ('binding_id.thread_id', '=', thread_id), ('acknowledged_at', '=', False),
            ('delivery_id', '=', False),
        ], order='id', limit=50).ids
        results = [self.publish_committed(event_id) for event_id in ids]
        return {'attempted': len([result for result in results if result is not None]), 'maxEvents': 50}
