# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
"""Fixed native workspace commands; no model, method or arbitrary SQL selection."""
import base64
import uuid
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import AccessDenied
from odoo.tools import config
from odoo.tools.mail import html_sanitize

from .contracts import DELIVERY_CONTRACT, MAX_BODY, MAX_FILE_BYTES, text, uuid4, validate_reference

SCHEMAS = {
    'manifest': {'contract', 'operation', 'requestId'},
    'directory': {'contract', 'operation', 'requestId'},
    'open_channel': {'contract', 'operation', 'requestId', 'channelType', 'name', 'participants', 'groupId'},
    'open_record': {'contract', 'operation', 'requestId', 'recordRef'},
    'history': {'contract', 'operation', 'requestId', 'threadId', 'nativeUserId'},
    'post_message': {'contract', 'operation', 'requestId', 'threadId', 'body', 'files'},
    'deliver_message': {'contract', 'operation', 'requestId', 'deliveryId', 'idempotencyKey', 'threadId', 'body', 'externalId', 'asUserId', 'context', 'files', 'replyTo'},
    'update_message': {'contract', 'operation', 'requestId', 'messageId', 'body'},
    'delete_message': {'contract', 'operation', 'requestId', 'messageId'},
    'attachments': {'contract', 'operation', 'requestId', 'messageId'},
    'read_file': {'contract', 'operation', 'requestId', 'attachmentId'},
    'poll_events': {'contract', 'operation', 'requestId', 'threadId', 'afterEventId'},
    'acknowledge_events': {'contract', 'operation', 'requestId', 'threadId', 'receiptIds'},
    'receipt': {'contract', 'operation', 'requestId', 'deliveryId'},
    'replay_delivery': {'contract', 'operation', 'requestId', 'deliveryId', 'leaseId'},
    'leave_thread': {'contract', 'operation', 'requestId', 'threadId', 'nativeUserId'},
    'publish_pending': {'contract', 'operation', 'requestId', 'threadId'},
    'activate_document': {'contract', 'operation', 'requestId', 'authorization'},
    'synchronize_document': {'contract', 'operation', 'requestId', 'authorization'},
}


class LayiNativeCommands(models.AbstractModel):
    _name = 'layi.native.commands'
    _description = 'Fixed native commands; Task46 owns transport and existing Ankole scheduling'

    @api.model
    def execute(self, command):
        if self.env.context.get('layi_native_admit_execution'):
            # Per-command check even though a delivery can use a mapped worker;
            # ordinary browser employee commands never use this bypass.
            if not self.env.context.get('layi_native_worker_operation') and not self.env.user.has_group('layi_native_workspace.group_layi_native_operator'):
                raise AccessDenied(_('No current native conversation operator entitlement.'))
        else:
            self.env['layi.native.person'].current()
        if self.env.context.get('layi_native_worker_operation') and not self.env.uid:
            raise AccessDenied(_('No numeric native worker identity was selected.'))
        if 'layi_native_read_budget' not in self.env.context:
            self = self.with_context(layi_native_read_budget=4 * 1024 * 1024, layi_native_read_count=0)
        document_v2 = isinstance(command, dict) and command.get('operation') in {'activate_document', 'synchronize_document'} and set(command) == {
            'contract', 'operation', 'requestId', 'authorization', 'transportV2',
        }
        if (not isinstance(command, dict) or command.get('contract') != DELIVERY_CONTRACT
                or command.get('operation') not in SCHEMAS or set(command) != SCHEMAS[command['operation']] and not document_v2):
            raise AccessDenied(_('Use the exact fixed native workspace command schema.'))
        for field in ('requestId', 'deliveryId', 'leaseId', 'idempotencyKey'):
            if field in command:
                uuid4(command[field], field)
        for field in ('messageId', 'attachmentId', 'afterEventId', 'nativeUserId'):
            if field in command and command[field] is not None and (type(command[field]) is not int or command[field] < 1):
                raise AccessDenied(_('Native integer reference is required.'))
        if self.env.context.get('layi_native_transport_registration'):
            registered = config.get('layi_native_workspace.transport_registration')
            if (not isinstance(registered, dict)
                    or self.env.context['layi_native_transport_registration'] != registered.get('registrationId')
                    or registered.get('contractVersion') != 'ODOO-WS-001.native-v1'
                    or registered.get('nativeUserId') != self.env.user.id):
                raise AccessDenied(_('The registered Task46 transport and native actor do not match.'))
        if (command['operation'] in {'activate_document', 'synchronize_document'}
                and set(command) == {'contract', 'operation', 'requestId', 'authorization', 'transportV2'}):
            validator = self.env['layi.native.document.authorization']
            invoke = validator.activate if command['operation'] == 'activate_document' else validator.synchronize
            if command['operation'] == 'activate_document':
                return invoke(command['requestId'], command)
            proof = validator._transport(command['requestId'], command)
            return invoke(command['requestId'], command['authorization'], operation_id=proof['operationId'])
        if command['operation'] in {'deliver_message', 'replay_delivery'}:
            self = self.with_context(layi_native_transport_delivery_ids={command['deliveryId']})
        return getattr(self, f'_{command["operation"]}')(command)

    @staticmethod
    def render_content(value):
        if not isinstance(value, dict) or set(value) != {'format', 'text'} or value['format'] not in {'text', 'markdown', 'html'}:
            raise AccessDenied(_('Body has exactly an explicit text/markdown/html format and UTF-8 content.'))
        raw = text(value['text'], MAX_BODY, True)
        if value['format'] == 'text':
            # A plain str is escaped by Odoo's message_post/update. Returns of
            # structured bodies are separately sanitized so transport HTML
            # payload cannot become an implicit safe-Markup interpretation.
            return raw, {'format': 'text', 'text': raw,
                         'html': str(Markup(html_sanitize(raw, sanitize_attributes=True, sanitize_style=True)))}
        if value['format'] == 'markdown':
            # Odoo Community 20's existing image has no external Markdown
            # library. Support bounded Markdown structure without invoking
            # embedded raw HTML as an implicit privileged renderer.
            from .rendering import render_markdown
            source = render_markdown(raw)
        else:
            source = raw
        sanitized = html_sanitize(source, sanitize_attributes=True, sanitize_style=True)
        return Markup(sanitized), {'format': value['format'], 'text': raw, 'html': sanitized}

    def binding(self, command, operation='read'):
        return self.env['layi.native.thread'].binding_by_id(command['threadId'], operation=operation)

    def _manifest(self, raw):
        return self.env['layi.native.contract'].manifest()

    def _directory(self, raw):
        return {'people': self.env['layi.native.person'].directory()}

    def _open_channel(self, raw):
        if raw['channelType'] not in {'direct', 'group', 'private'}:
            raise AccessDenied(_('Only real direct, private or group discussions are admitted.'))
        ids = raw['participants']
        if not isinstance(ids, list) or len(set(ids)) != len(ids) or len(ids) > 50 or self.env.uid not in ids:
            raise AccessDenied(_('Current exact employee and distinct mapped participants are required.'))
        people = self.env['layi.native.person'].mapped_users(ids)
        if raw['channelType'] == 'direct' and len(ids) != 2:
            raise AccessDenied(_('A DM requires the current employee and exactly one other person.'))
        if raw['channelType'] == 'group' and len(ids) < 3:
            raise AccessDenied(_('A native group requires at least three distinct participants.'))
        if raw['channelType'] == 'direct':
            native = self.env['discuss.channel']._get_or_create_chat((people - self.env.user).partner_id.ids)
        else:
            values = {'name': text(raw['name'], 200, True), 'channel_type': 'channel' if raw['channelType'] == 'private' else raw['channelType']}
            if raw['channelType'] == 'group':
                values['channel_partner_ids'] = [(4, person.partner_id.id) for person in people]
            else:
                group = self.env['res.groups'].browse(raw['groupId']).exists()
                if (len(group) != 1 or group in (self.env.ref('base.group_public'), self.env.ref('base.group_portal'))
                        or self.env.user not in group.user_ids):
                    raise AccessDenied(_('A designated ordinary native group containing this employee is required.'))
                values['group_public_id'] = group.id
            native = self.env['discuss.channel'].create(values)
        if not native.has_access('read') or native.channel_type in {'chat', 'group'} and not native.self_member_id:
            raise AccessDenied(_('Current native employee cannot administer this discussion.'))
        binding = self.env['layi.native.binding'].ensure_thread(native)
        native._add_members(users=people)
        self.env['layi.native.events'].register(binding, 'context.bound', payload=binding.context())
        return self._binding_readback(binding)

    def _open_record(self, raw):
        binding = self.env['layi.native.thread'].bind_ref(raw['recordRef'])
        self.env['layi.native.events'].register(binding, 'context.bound', payload=binding.context())
        return self._binding_readback(binding)

    def _binding_readback(self, binding):
        self.ensure_native_operator_present()
        return {
            'contractVersion': 'ODOO-WS-001.native-v1', 'threadId': binding.thread_id,
            'nativeRef': self.env['layi.native.thread'].native_ref(binding),
            'scope': binding.scope, 'context': binding.context(),
            'participants': self.env['layi.native.person'].directory(binding.members()) if binding.is_channel else [],
            'resources': {'modelRef': binding.record_model, 'resourceId': binding.record_id},
        }

    def ensure_native_operator_present(self):
        if not self.env.context.get('layi_native_worker_operation') and not self.env.user.has_group('layi_native_workspace.group_layi_native_operator'):
            raise AccessDenied(_('Install/revoke the native provider extension permission before access.'))

    def _history(self, raw):
        binding = self.binding(raw)
        readback = self._binding_readback(binding)
        messages = binding.messages()
        source_read = {
            'readerUserId': self.env.uid, 'sourceMessageIds': messages.ids,
            'messageAuthors': [{'messageId': message.id, 'authorUserIds': message.author_id.user_ids.ids}
                               for message in messages],
        }
        if raw.get('nativeUserId') is not None:
            if (self.env.uid != config.get('layi_native_workspace.delivery_author_uid')
                    or config.get('layi_native_workspace.transport_registration', {}).get('nativeUserId') != self.env.uid
                    or not self.env.context.get('layi_native_transport_registration')):
                raise AccessDenied(_('Source readback is restricted to the fixed registered transport actor.'))
            # The internal read-only endpoint may inspect immutable event author
            # identity; every native business read/write stays in exact ordinary
            # ACL above. This is not a caller-selected ORM or arbitrary actor route.
            author = self.env['layi.native.person'].sudo().mapped_users([raw['nativeUserId']])
            self.env['layi.native.thread'].with_user(author).access(binding)
            source_read['sourceAuthorUserId'] = raw['nativeUserId']
            source_read['tombstoneAuthors'] = [{
                'eventId': event.source_event_id, 'messageId': event.native_message_id,
                'authorUserId': event.actor_user_id, 'actorKey': event.external_actor_key or None,
            } for event in self.env['layi.native.event'].sudo().search([
                ('binding_id', '=', binding.id), ('event_type', '=', 'message.deleted'),
            ], order='id desc', limit=100)]
        return {**readback, 'sourceRead': source_read, 'messages': [
            self.env['layi.native.events'].message_payload(message) for message in messages
        ]}

    def _files(self, raw):
        files = raw['files']
        if not isinstance(files, list) or len(files) > 8:
            raise AccessDenied(_('A message may link at most eight explicitly admitted files.'))
        records, total = [], 0
        for value in files:
            if not isinstance(value, dict) or set(value) != {'name', 'dataBase64'} or not isinstance(value['name'], str) or not isinstance(value['dataBase64'], str) or len(value['dataBase64']) > 4 * MAX_FILE_BYTES // 3 + 4:
                raise AccessDenied(_('Files contain exactly a native bounded name and base64 data; never remote fetch.'))
            try:
                data = base64.b64decode(value['dataBase64'], validate=True)
            except (ValueError, TypeError) as error:
                raise AccessDenied(_('Invalid attachment base64.')) from error
            total += len(data)
            encoded_size = len(value['dataBase64']) if isinstance(value['dataBase64'], str) else MAX_BODY + 1
            if encoded_size > 4 * MAX_FILE_BYTES // 3 + 4 or not data or len(data) > MAX_FILE_BYTES or total > 4 * 1024 * 1024 or '\x00' in value['name']:
                raise AccessDenied(_('File exceeds the admitted native payload budget.'))
            records.append((text(value['name'], 255, True), data, {}))
        return records

    def _post_to(self, binding, raw):
        markup, rendered = self.render_content(raw['body'])
        # Bound native thread is fixed; message_post escapes plain text and
        # sanitizer/native normal rendering handles admitted HTML content.
        native = binding.native_thread()
        parent_id = False
        if raw.get('replyTo') is not None:
            parent_id = raw['replyTo']
            if type(parent_id) is not int or parent_id < 1:
                raise AccessDenied(_('A valid native message parent is required.'))
            parent = self.env['mail.message'].browse(parent_id).exists()
            if (len(parent) != 1 or parent.model != binding.record_model
                    or parent.res_id != binding.record_id or parent.message_type not in {'comment', 'email'}):
                raise AccessDenied(_('Native thread parent must be a visible message on the exact thread.'))
            parent.check_access('read')
        message = native.with_context(
            layi_native_bound_thread_id=binding.thread_id,
            layi_native_bound_ref=(binding.record_model, binding.record_id),
        ).message_post(
            body=markup, message_type='comment', subtype_xmlid='mail.mt_note',
            attachments=self._files(raw), parent_id=parent_id or False,
        )
        return message

    def _post_message(self, raw):
        return self.env['layi.native.events'].message_payload(self._post_to(self.binding(raw, 'write'), raw))

    def _deliver_message(self, raw):
        self.env['layi.native.person'].current()
        if raw['asUserId'] != self.env.uid:
            raise AccessDenied(_('Only the fixed mapped delivery author may deliver a native response.'))
        # The direct path admits the exact raw command itself; the transport
        # wrapper setting the same key is idempotent with this.
        row = self.env['layi.native.delivery'].with_context(
            layi_native_admit_execution=True, layi_native_delivery_payload=raw,
        ).deliver(raw)
        self.env.invalidate_all()
        return self.env['layi.native.delivery'].receipt(row)

    def own_message(self, raw):
        message = self.env['mail.message'].browse(raw['messageId']).exists()
        if len(message) != 1:
            raise AccessDenied(_('Only the actual current native author may change their message.'))
        binding = self.env['layi.native.binding'].for_message(message)
        binding.native_thread()._check_can_update_message_content(message)
        self.ensure_native_operator_present()
        return binding, message

    def _update_message(self, raw):
        binding, message = self.own_message(raw)
        markup, _ = self.render_content(raw['body'])
        binding.native_thread()._message_update_content(message, body=markup, strict=True)
        return self.env['layi.native.events'].message_payload(message)

    def _delete_message(self, raw):
        binding, message = self.own_message(raw)
        if message.author_id != self.env.user.partner_id:
            raise AccessDenied(self.env._('Only the actual native author may delete a message.'))
        delete_id = message.id
        # The validator below records a native tombstone with the stored content
        # digest before removing the message; it never emits a delivery receipt
        # without an actual DB change and never fetches linked previews.
        message.with_context(layi_native_delete_intent=True).unlink()
        if message.exists():
            raise AccessDenied(self.env._('Odoo native message deletion was denied; the durable event was not completed.'))
        return {'deleted': True, 'messageId': delete_id, 'threadId': binding.thread_id}

    def _leave_thread(self, raw):
        binding = self.binding(raw)
        if not binding.is_channel:
            raise AccessDenied(_('Only actual native discussion membership can be left.'))
        thread = binding.native_thread()
        target = self.env['layi.native.person'].mapped_users([raw['nativeUserId']])
        if len(target) != 1:
            raise AccessDenied(_('An exact native current participant is required.'))
        own = self.env['discuss.channel.member'].search([
            ('channel_id', '=', thread.id), ('partner_id', '=', self.env.user.partner_id.id),
        ], limit=2)
        if len(own) != 1:
            raise AccessDenied(_('Current employee must be an actual native participant.'))
        member = self.env['discuss.channel.member'].search([
            ('channel_id', '=', thread.id), ('partner_id', '=', target.partner_id.id),
        ], limit=2)
        if len(member) != 1:
            raise AccessDenied(_('Selected native participant is not current.'))
        member.unlink()
        return {'left': not member.exists(), 'threadId': binding.thread_id}

    def _attachments(self, raw):
        message = self.env['mail.message'].browse(raw['messageId']).exists()
        if len(message) != 1:
            raise AccessDenied(_('Native message is not accessible.'))
        self.env['layi.native.binding'].for_message(message)
        return {'attachments': [self.env['layi.native.events'].attachment_manifest(a) for a in message.attachment_ids]}

    def _read_file(self, raw):
        manifest = self.env['layi.native.events'].attachment_manifest(self.env['ir.attachment'].browse(raw['attachmentId']))
        remaining = self.env.context['layi_native_read_budget'] - manifest['size']
        if self.env.context['layi_native_read_count'] >= 8 or remaining < 0 or manifest['size'] > MAX_FILE_BYTES:
            raise AccessDenied(_('Native file read budget exhausted; retry a new bounded command.'))
        self = self.with_context(layi_native_read_budget=remaining,
                                 layi_native_read_count=self.env.context['layi_native_read_count'] + 1)
        data = self.env['ir.attachment'].browse(raw['attachmentId']).raw
        return {**manifest, 'dataBase64': base64.b64encode(data).decode()}

    def _poll_events(self, raw):
        native_rows = self.env['layi.native.event'].search([
            ('binding_id', '=', self.binding(raw).id), ('id', '>', raw['afterEventId']),
            ('acknowledged_at', '=', False),
        ], order='id', limit=50)
        return {'events': [self.env['layi.native.events'].transport_envelope(row) for row in native_rows],
                'nextCursor': native_rows[-1].id if native_rows else raw['afterEventId']}

    def _acknowledge_events(self, raw):
        if not self.env.context.get('layi_native_transport_registration'):
            raise AccessDenied(_('Consumer acknowledgement needs a registered Task46 integration transport.'))
        self.binding(raw)
        ids = raw['receiptIds']
        binding = self.binding(raw)
        if not isinstance(ids, list) or len(ids) != len(set(ids)) or len(ids) > 50 or not ids or any(not isinstance(x, str) for x in ids):
            raise AccessDenied(_('A bounded set of native immutable event references is required.'))
        rows = self.env['layi.native.event'].search([('delivery_id', 'in', ids), ('binding_id', '=', binding.id)])
        if len(rows) != len(ids):
            raise AccessDenied(_('Some immutable events do not belong to the exact native thread.'))
        rows.write({'acknowledged_at': fields.Datetime.now(), 'acknowledgement_id': str(uuid.uuid4())})
        return {'acknowledged': True, 'count': len(rows)}

    def _receipt(self, raw):
        row = self.env['layi.native.delivery'].by_delivery_id(raw['deliveryId'])
        self.env['layi.native.thread'].access(row.binding_id)
        return self.env['layi.native.delivery'].receipt(row)

    def _activate_document(self, raw):
        with self.env.cr.savepoint():
            return self.env['layi.native.document.authorization'].activate(raw['requestId'], raw['authorization'])

    def _synchronize_document(self, raw):
        with self.env.cr.savepoint():
            return self.env['layi.native.document.authorization'].synchronize(raw['requestId'], raw['authorization'])

    def _publish_pending(self, raw):
        self.binding(raw)
        if not self.env.context.get('layi_native_transport_registration'):
            raise AccessDenied(_('Replay requires the registered Task46 integration transport, not browser/admin authorization.'))
        return self.env['layi.native.events'].republish_pending(raw['threadId'])

    def _replay_delivery(self, raw):
        if not self.env.context.get('layi_native_transport_registration'):
            raise AccessDenied(_('Delivery reconciliation requires a registered Task46 integration transport.'))
        row = self.env['layi.native.delivery'].by_delivery_id(raw['deliveryId'])
        self.env['layi.native.thread'].access(row.binding_id, 'write')
        validate_reference(row.external_context.get('workspaceReference'), row.binding_id)
        return self.env['layi.native.delivery'].reconcile(row, lease_id=raw['leaseId'])
