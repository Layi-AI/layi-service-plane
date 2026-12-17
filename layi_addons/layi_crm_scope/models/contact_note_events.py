# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
"""Durable, scoped native contact-note transport; no generic operation facade."""
import hashlib
import hmac
import json
import logging
import re
import time
import urllib.parse
import urllib.request
import uuid

logger = logging.getLogger(__name__)
from contextlib import closing, nullcontext

from odoo import _, api, fields, models
from odoo.exceptions import AccessDenied, AccessError, ValidationError
from odoo.tools import config
from odoo.tools.mail import html2plaintext

EVENT_CONTRACT = 'layi.odoo.contact-note-transport.v1'
EVENT_PATH = '/layi/v1/events/crm.contact_note'
UPSERT, DELETE = 'crm.contact_note.upsert', 'crm.contact_note.delete'
NOTE_LIMIT = 16_384
EVENT_NAMESPACE = uuid.UUID('c9c79493-4fab-42fc-abbd-3435140e1336')
UUID = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}')


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'))


class LayiContactNoteSnapshot(models.Model):
    _name = 'layi.crm.note.snapshot'
    _description = 'Exact native source point for one contact note kind'
    _layi_snapshot_unique = models.Constraint('UNIQUE(partner_id, note_kind)', 'One exact note snapshot.')
    partner_id = fields.Many2one('res.partner', required=True, readonly=True, index=True, ondelete='cascade')
    registry_ref = fields.Char(required=True, readonly=True, index=True)
    company_uuid = fields.Char(required=True, readonly=True, index=True)
    project_uuid = fields.Char(readonly=True, index=True)
    binding_type = fields.Char(required=True, readonly=True)
    note_kind = fields.Selection((('comment', 'Contact internal note'), ('message', 'Contact log note')), required=True, readonly=True)
    note_text = fields.Text(readonly=True)
    note_digest = fields.Char(required=True, readonly=True)
    native_revision = fields.Integer(required=True, readonly=True)
    source_message_id = fields.Many2one('mail.message', readonly=True, ondelete='set null')


class LayiContactNoteOutbox(models.Model):
    _name = 'layi.crm.note.outbox'
    _description = 'Immutable note event admitted only after real Paperclip acknowledgement'
    _layi_event_unique = models.Constraint('UNIQUE(event_id)', 'Immutable native event.')
    _layi_revision_unique = models.Constraint('UNIQUE(partner_id, note_kind, native_revision)', 'One event for snapshot.')
    _layi_delivery_unique = models.Constraint('UNIQUE(delivery_attempt_id)', 'One unique delivery lease.')
    event_id = fields.Char(required=True, readonly=True, index=True)
    partner_id = fields.Many2one('res.partner', required=True, readonly=True, index=True, ondelete='restrict')
    source_message_id = fields.Many2one('mail.message', readonly=True, ondelete='restrict')
    note_kind = fields.Selection((('comment', 'Contact internal note'), ('message', 'Contact log note')), required=True, readonly=True)
    native_revision = fields.Integer(required=True, readonly=True)
    event_type = fields.Selection(((UPSERT, 'Upsert'), (DELETE, 'Delete')), required=True, readonly=True)
    registry_ref = fields.Char(required=True, readonly=True, index=True)
    service_binding_id = fields.Char(required=True, readonly=True, index=True)
    database_ref = fields.Char(required=True, readonly=True, index=True)
    native_actor_id = fields.Many2one('res.users', required=True, readonly=True, ondelete='restrict')
    native_actor_name = fields.Char(required=True, readonly=True)
    envelope = fields.Json(required=True, readonly=True)
    payload_digest = fields.Char(required=True, readonly=True)
    delivery_state = fields.Selection((
        ('pending', 'Pending admission'), ('accepted', 'Admitted'), ('superseded', 'Superseded'),
    ), default='pending', required=True, readonly=True, index=True)
    delivery_attempts = fields.Integer(default=0, readonly=True)
    delivery_snapshot = fields.Json(
        readonly=True, copy=False,
        help='Exact persisted snapshot used to validate the current delivery lease.',
    )
    delivery_attempt_id = fields.Char(readonly=True)
    last_error = fields.Char(readonly=True)
    accepted_at = fields.Datetime(readonly=True)
    publish_after_commit = fields.Boolean(default=True, readonly=True)

    def _set_pending(self, code):
        self.env.cr.execute('UPDATE layi_crm_note_outbox SET delivery_attempt_id=NULL,last_error=%s WHERE id=%s AND delivery_state=%s', (code, self.id, 'pending'))
        self.invalidate_recordset(['last_error', 'delivery_attempt_id'])


class LayiResPartnerContactNoteEvents(models.Model):
    _inherit = 'res.partner'

    def _layi_note_text(self, value, sanitize=False):
        text = str(value or '')
        text = html2plaintext(text, include_references=False).strip()
        if len(text.encode('utf-8')) > NOTE_LIMIT or '\x00' in text:
            raise ValidationError(_('Contact note must be bounded UTF-8 text.'))
        return text

    def write(self, values):
        before = {p.id: p._layi_note_text(p.comment) for p in self if p.layi_registry_ref} if 'comment' in values else {}
        result = super().write(values)
        if 'comment' in values:
            for partner in self:
                text = partner._layi_note_text(partner.comment)
                if partner.id in before and before[partner.id] != text and partner.layi_binding_type == 'reseller_project':
                    self.env['layi.crm.note.recorder']._record(partner, 'comment', UPSERT if text else DELETE, text)
        return result

    def message_post(self, *, body='', **kwargs):
        messages = super().message_post(body=body, **kwargs)
        if kwargs.get('message_type') == 'comment' and kwargs.get('subtype_xmlid', 'mail.mt_note') == 'mail.mt_note':
            text = self._layi_note_text(body, sanitize=True)
            if text:
                for partner in self:
                    if partner.layi_registry_ref and partner.layi_binding_type == 'reseller_project':
                        self.env['layi.crm.note.recorder']._record(partner, 'message', UPSERT, text, messages)
        return messages

    def unlink(self):
        targets = [(p, p._layi_note_text(p.comment)) for p in self if p.layi_registry_ref and p.layi_binding_type == 'reseller_project']
        result = super().unlink()
        for partner, text in targets:
            if text:
                self.env['layi.crm.note.recorder']._record(partner, 'comment', DELETE, '')
        return result


class LayiContactNoteRecorder(models.AbstractModel):
    _name = 'layi.crm.note.recorder'
    _description = 'Resolve active native service actor and immutable scope'

    def _record(self, partner, kind, operation, text, message=None):
        uid, actor = self.env.uid, self.env.user
        registration = self.env['layi_crm_scope.operation_registration'].sudo().search([
            ('registry_ref', '=', partner.layi_registry_ref),
            ('company_uuid', '=', partner.layi_company_uuid or partner.company_id.layi_company_uuid),
            ('project_uuid', '=', partner.layi_customer_project_id), ('active', '=', True),
            ('native_user_id', '=', uid), ('native_user_id.active', '=', True), ('native_user_id.share', '=', False),
            ('native_user_id.company_id.layi_company_uuid', '=', partner.layi_company_uuid or partner.company_id.layi_company_uuid),
        ], limit=2)
        if len(registration) != 1 or uid in self.env['layi_crm_scope.operation_registration']._public_and_superuser_ids() or not actor.has_group('layi_crm_scope.group_layi_crm_service'):
            return False
        binding = self.env['layi.scope.registry'].sudo().search([
            ('registry_ref', '=', partner.layi_registry_ref), ('db_uuid', '=', registration.database_ref),
            ('application_id', '=', registration.application_binding_id), ('service_id', '=', registration.service_binding_id),
            ('company_uuid', '=', registration.company_uuid), ('project_uuid', '=', registration.project_uuid),
            ('binding_type', '=', 'reseller_project'), ('revoked', '=', False),
        ], limit=1)
        if not binding or binding.authority_revision < 1:
            return False
        snapshots = self.env['layi.crm.note.snapshot'].sudo().search([
            ('partner_id', '=', partner.id), ('note_kind', '=', kind),
        ], order='id', limit=1)
        if snapshots:
            self.env.cr.execute('SELECT id FROM layi_crm_note_snapshot WHERE id=%s FOR UPDATE', (snapshots.id,))
        digest = hashlib.sha256(text.encode()).hexdigest()
        if snapshots:
            if snapshots.registry_ref != partner.layi_registry_ref or snapshots.company_uuid != registration.company_uuid or snapshots.project_uuid != registration.project_uuid or snapshots.binding_type != partner.layi_binding_type:
                logger.warning('Contact-note ownership changed; exact snapshot rebuild is required')
                raise ValidationError(_('Contact-note snapshot ownership changed; exact snapshot rebuild is required'))
            revision = snapshots.native_revision + 1
            if operation == UPSERT and canonical(snapshots.note_text) == canonical(text) and snapshots.note_digest == digest:
                return False
        elif operation == DELETE:
            return False
        else:
            revision = 1
        if message and (message.model != 'res.partner' or message.res_id != partner.id):
            raise ValidationError(_('Native log note is not bound to this contact.'))
        values = {
            'partner_id': partner.id, 'registry_ref': registration.registry_ref,
            'company_uuid': registration.company_uuid, 'project_uuid': registration.project_uuid,
            'binding_type': partner.layi_binding_type, 'note_kind': kind, 'note_text': text,
            'note_digest': digest if operation == UPSERT else '', 'native_revision': revision,
            'source_message_id': message.id if message else False,
        }
        if snapshots:
            snapshots.write({k: v for k, v in values.items() if k not in ('partner_id', 'note_kind')})
        else:
            snapshots = self.env['layi.crm.note.snapshot'].sudo().create(values)
        event_id = str(uuid.uuid5(EVENT_NAMESPACE, canonical({
            'version': 1, 'registry': registration.registry_ref, 'db': registration.database_ref,
            'application': registration.application_binding_id, 'service': registration.service_binding_id,
            'company': registration.company_uuid, 'project': registration.project_uuid,
            'model': 'res.partner', 'record': partner.id, 'note_kind': kind, 'operation': operation,
            'revision': revision, 'actor': uid, 'digest': digest,
        })))
        envelope = {
            'contract_version': EVENT_CONTRACT, 'transport_event_id': event_id,
            'registry_ref': registration.registry_ref, 'authority_revision': binding.authority_revision,
            'native_actor_proof': {
                'binding': 'layi_crm_scope.operation_registration', 'registration_ref': registration.id,
                'native_actor_id': uid, 'record_ref': f'res.partner,{partner.id}',
            },
            'note_kind': kind,
            'source_revision': f'layi-scope-v1:{binding.authority_revision}',
            'event': {
                'version': 1, 'kind': operation, 'company_id': registration.company_uuid,
                'project_id': registration.project_uuid, 'service_binding_id': registration.service_binding_id,
                'native_database_ref': registration.database_ref, 'source_record': {'model': 'res.partner', 'id': partner.id},
                'native_revision': str(revision), 'payload': {'crm_note': text} if operation == UPSERT else {},
            },
        }
        raw = canonical(envelope).encode()
        row = self.env['layi.crm.note.outbox'].sudo().create({
            'event_id': event_id, 'partner_id': partner.id, 'source_message_id': message.id if message else False,
            'note_kind': kind, 'native_revision': revision, 'event_type': operation,
            'registry_ref': registration.registry_ref, 'service_binding_id': registration.service_binding_id,
            'database_ref': registration.database_ref, 'native_actor_id': uid, 'native_actor_name': actor.name or 'registered-native',
            'envelope': envelope, 'payload_digest': hashlib.sha256(raw).hexdigest(),
        })
        event_row_id = row.id
        context = self.env.context.copy()

        @self.env.cr.postcommit.add
        def after_commit():
            with closing(self.pool.cursor()) as cr:
                env = api.Environment(cr, uid, context)
                env['layi.crm.note.publisher'].deliver_pending()
        return row


class LayiContactNotePublisher(models.AbstractModel):
    _name = 'layi.crm.note.publisher'
    _description = 'Oldest-first persisted contact-note admission delivery'

    def pending_envelopes(self, event_ids=None):
        return [r.envelope for r in self.env['layi.crm.note.outbox'].search([
            ('delivery_state', '=', 'pending'), *( [('id', 'in', event_ids)] if event_ids else []),
        ], order='id')]

    def transport_request(self, row, issued=None, delivery_id=None):
        raw = canonical(row.envelope).encode()
        if hashlib.sha256(raw).hexdigest() != row.payload_digest:
            raise ValidationError('Frozen native event was modified')
        key = config.get('layi_crm_scope.event_publisher.key', '')
        if not isinstance(key, str) or len(key.encode()) < 32:
            raise AccessDenied('Native publisher secret is missing')
        if config.get('layi_crm_scope.event_publisher.native_database_ref') != row.database_ref:
            raise AccessDenied('Native publisher fixed database registration mismatch')
        origin = _target_origin()
        if not origin and not (config.get('layi_crm_scope.allow_local_guarded_transport') and self.env.context.get('transport')):
            raise AccessDenied('Native publisher registered target is missing')
        issued = int(time.time()) if issued is None else int(issued)
        delivery_id = delivery_id or str(uuid.uuid4())
        signature = hmac.new(key.encode(), f'{EVENT_CONTRACT}.{issued}.'.encode() + raw, hashlib.sha256).hexdigest()
        return {
            'method': 'POST', 'url': (origin or '') + EVENT_PATH, 'path': EVENT_PATH,
            'body': raw, 'issued_at': issued, 'delivery_id': delivery_id,
            'headers': {'Content-Type': 'application/json', 'X-Layi-Event-Contract': EVENT_CONTRACT,
                'X-Layi-Event-Id': row.event_id, 'X-Layi-Signature': f't={issued},v1={signature}',
                'X-Layi-Delivery-Id': delivery_id},
        }

    def _send(self, request):
        with urllib.request.urlopen(urllib.request.Request(request['url'], data=request['body'], method='POST', headers=request['headers']), timeout=5) as response:
            if response.status != 200:
                raise ValueError('Admission transport rejected native event')
            return json.loads(response.read(65536).decode())

    def deliver_pending(self, transport=None, event_ids=None, now=None):
        model = self.env['layi.crm.note.outbox']
        count = lambda: model.search_count([('delivery_state', '=', 'pending')])
        if config.get('layi_crm_scope.event_publisher.enabled') is not True:
            return {'accepted': 0, 'pending': count()}
        local = config.get('layi_crm_scope.allow_local_guarded_transport') is True and transport is not None
        if not _target_origin() and not local:
            return {'accepted': 0, 'pending': count()}
        if not config.get('layi_crm_scope.event_publisher.native_database_ref'):
            return {'accepted': 0, 'pending': count()}
        accepted = 0
        details = {}
        # Each claim gets its own persisted lease before any network I/O. No
        # loop is allowed to starve a newer event after a transport failure.
        candidates = list(model.search([('delivery_state', '=', 'pending'), ('delivery_attempt_id', '=', False), *( [('id', 'in', event_ids)] if event_ids else [])], order='id'))
        for item in candidates:
            item = model.browse(item.id)
            item.invalidate_recordset()
            # The publisher reads its own durable lease transaction with SQL,
            # not a scoped request cursor or an ORM cache inherited from setup.
            self.env.cr.execute('''
                SELECT s.registry_ref, s.company_uuid, s.project_uuid,
                       s.binding_type, s.note_kind, s.note_text, s.note_digest,
                       s.native_revision
                FROM layi_crm_note_snapshot AS s
                WHERE s.partner_id = %s AND s.note_kind = %s
            ''', (item.partner_id.id, item.note_kind))
            snapshot = self.env.cr.dictfetchone()
            event_payload = item.envelope['event'].get('payload', {})
            text_matches = (
                    (item.event_type == UPSERT and snapshot and snapshot['note_text'] == event_payload.get('crm_note')
                        and snapshot['note_digest'] == hashlib.sha256(event_payload['crm_note'].encode()).hexdigest())
                    or (item.event_type == DELETE and snapshot and not snapshot['note_digest'])
            )
            if not snapshot or snapshot['registry_ref'] != item.registry_ref or snapshot['company_uuid'] != item.envelope['event']['company_id'] or snapshot['project_uuid'] != item.envelope['event'].get('project_id') or snapshot['binding_type'] != 'reseller_project' or not text_matches:
                item._set_pending('stale_or_unmatched_snapshot')
                flush_commit(self.env.cr, local)
                if not local:
                    break
                continue
            if snapshot['native_revision'] > item.native_revision:
                # Stale snapshots cannot be multicast as a next revision.
                self.env.cr.execute('UPDATE layi_crm_note_outbox SET delivery_state=%s,last_error=NULL WHERE id=%s AND delivery_state=%s', ('superseded', item.id, 'pending'))
                flush_commit(self.env.cr, local)
                if not local:
                    break
                continue
            if snapshot['native_revision'] < item.native_revision:
                # The outbox points at an unlocated later snapshot; can't revise older rows.
                item._set_pending('unmatched_snapshot_point')
                flush_commit(self.env.cr, local)
                continue
            attempt = str(uuid.uuid4())
            item.sudo().write({
                'delivery_attempt_id': attempt,
                'delivery_snapshot': {
                    **snapshot,
                    'partner_id': item.partner_id.id,
                    'native_revision': str(snapshot['native_revision']),
                },
            })
            flush_commit(self.env.cr, local)
            try:
                request = self.transport_request(item, issued=int(time.time()) if now is None else now, delivery_id=attempt)
                response = transport(request) if local else self._send(request)
                admitted = response and response.get('status') == 'accepted' and response.get('native_event_id') == item.event_id and response.get('delivery_id') == attempt
            except Exception as exc:
                logger.debug('Native delivery admission unavailable: %s', exc)
                admitted = False
            self._acknowledge(item.id, attempt, admitted, local)
            item.invalidate_recordset()
            self.env.cr.execute('SELECT delivery_state,accepted_at,last_error,delivery_attempts,delivery_attempt_id FROM layi_crm_note_outbox WHERE id=%s', (item.id,))
            persisted = self.env.cr.dictfetchone()
            details[item.id] = persisted
            accepted += int(admitted)
        return {'accepted': accepted, 'pending': count()}

    def _acknowledge(self, row_id, attempt, admitted, local):
        cr = self.env.cr
        cr.execute('UPDATE layi_crm_note_outbox SET delivery_attempt_id=NULL,delivery_attempts=delivery_attempts+1,accepted_at=%s,last_error=%s,delivery_state=%s WHERE id=%s AND delivery_state=%s AND delivery_attempt_id=%s',
            (None if not admitted else fields.Datetime.now(),
             None if admitted else 'delivery_unavailable',
             'accepted' if admitted else 'pending', row_id, 'pending', attempt))
        self.env.cr.flush()
        if not local:
            cr.commit()


def flush_commit(cr, local):
    cr.flush()
    if not local:
        cr.commit()


def _target_origin():
    raw = config.get('layi_crm_scope.event_publisher.base_url', '')
    if not isinstance(raw, str):
        return ''
    parsed = urllib.parse.urlsplit(raw)
    allowed = parsed.scheme == 'https' or (parsed.scheme == 'http' and config.get('layi_crm_scope.allow_local_guarded_transport') is True and parsed.hostname in {'127.0.0.1', 'localhost'})
    origin = parsed.hostname and allowed and not parsed.username and not parsed.password and not parsed.query and not parsed.fragment and not parsed.path.rstrip('/')
    return f'{parsed.scheme}://{parsed.netloc}' if origin else ''


class LayiContactNoteAdmission(models.AbstractModel):
    _name = 'layi.crm.note.admission'
    _description = 'Signed fixed installed service native note receipt'

    def admit(self, headers, raw):
        if not isinstance(raw, bytes) or not 2 <= len(raw) <= 65_536 or headers.get('X-Layi-Event-Contract') != EVENT_CONTRACT:
            raise AccessDenied('Bounded versioned native note event required')
        signature = headers.get('X-Layi-Signature', '')
        match = re.fullmatch(r't=(\d+),v1=([a-f0-9]{64})', signature)
        key = config.get('layi_crm_scope.event_receiver.key', '')
        if not match or not isinstance(key, str) or len(key.encode()) < 32 or abs(int(time.time()) - int(match[1])) > 300:
            raise AccessDenied('Native note signature or timestamp is invalid')
        supplied = match[2]
        if not hmac.compare_digest(supplied, hmac.new(key.encode(), f'{EVENT_CONTRACT}.{match[1]}.'.encode() + raw, hashlib.sha256).hexdigest()):
            raise AccessDenied('Invalid native note signature')
        try:
            body = json.loads(raw)
        except (ValueError, UnicodeError) as error:
            raise AccessDenied('Invalid native event JSON') from error
        expected = {'contract_version', 'transport_event_id', 'registry_ref', 'authority_revision', 'native_actor_proof', 'source_revision', 'note_kind', 'event'}
        if not isinstance(body, dict) or set(body) != expected or body['contract_version'] != EVENT_CONTRACT or not isinstance(body['transport_event_id'], str) or not UUID.fullmatch(body['transport_event_id']) or headers.get('X-Layi-Event-Id') != body['transport_event_id'] or not UUID.fullmatch(headers.get('X-Layi-Delivery-Id', '')):
            raise AccessDenied('Native event envelope or identity invalid')
        existing = self.env['layi.crm.note.outbox'].search([('event_id', '=', body['transport_event_id'])], limit=1)
        if existing:
            if existing.payload_digest != hashlib.sha256(raw).hexdigest():
                raise AccessDenied('Native event replay changed bytes')
            # An external reader cannot use delivery status to change the frozen registration.
            if existing.envelope['event']['service_binding_id'] != config.get('layi_crm_scope.event_receiver.service_binding_id') or existing.database_ref != config.get('layi_crm_scope.event_receiver.native_database_ref'):
                raise AccessDenied('Actual event registration is not configured')
        else:
            event, actor = body.get('event'), body.get('native_actor_proof')
            if not isinstance(event, dict) or set(event) != {'version', 'kind', 'company_id', 'project_id', 'service_binding_id', 'native_database_ref', 'source_record', 'native_revision', 'payload'} or event['version'] != 1 or event['kind'] != UPSERT or event['source_record'].get('model') != 'res.partner' or event['native_database_ref'] != config.get('layi_crm_scope.event_receiver.native_database_ref') or event['service_binding_id'] != config.get('layi_crm_scope.event_receiver.service_binding_id'):
                raise AccessDenied('Only configured actual native contact-note event accepted')
            if not isinstance(actor, dict) or actor.get('binding') != 'layi_crm_scope.operation_registration' or actor.get('record_ref') != f"res.partner,{event['source_record'].get('id')}" or body['registry_ref'] != config.get('layi_crm_scope.event_receiver.registry_ref'):
                raise AccessDenied('Actual native actor/record registration required')
            if not isinstance(event['native_revision'], str) or not re.fullmatch(r'[1-9]\d{0,19}', event['native_revision']):
                raise AccessDenied('Ordered native revision required; versionless calls never decrement it')
        return {'status': 'accepted', 'native_event_id': body['transport_event_id'],
            'delivery_id': headers['X-Layi-Delivery-Id'], 'replayed': bool(existing),
            'registration_confirmed': False}
