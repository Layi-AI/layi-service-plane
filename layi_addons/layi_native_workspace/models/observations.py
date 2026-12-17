# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
from odoo import _, api, models
from odoo.exceptions import AccessDenied
from odoo.tools import config


def observe_message(message):
    if message.message_type not in {'comment', 'email'}:
        return
    binding = message.env['layi.native.binding'].search([
        ('record_model', '=', message.model), ('record_id', '=', message.res_id),
    ], limit=1)
    contexts = (
        message.env.context.get('layi_native_expected_message_id') == message.id,
        binding and message.env.context.get('layi_native_bound_ref') == (message.model, message.res_id)
        and message.env.context.get('layi_native_bound_thread_id') == binding.thread_id,
        message.model == 'discuss.channel',
    )
    if not any(contexts):
        return
    if binding:
        message.env['layi.native.events'].register(binding, 'message.created', message=message)
        delivery_id = message.env.context.get('layi_native_delivery_row_id')
        if delivery_id:
            event = message.env['layi.native.event'].search([('binding_id', '=', binding.id), ('native_message_id', '=', message.id), ('event_type', '=', 'message.created')], order='id desc', limit=1)
            if len(event) == 1:
                delivery = message.env['layi.native.delivery'].search([('delivery_id', '=', delivery_id)], limit=1)
                if delivery and len(event) == 1:
                    event.write({'source_delivery_id': delivery_id})


class LayiNativeMessagePost(models.AbstractModel):
    _inherit = 'mail.thread'

    def message_post(self, **kwargs):
        delivery_id = self.env.context.get('layi_native_delivery_row_id')
        if delivery_id:
            from uuid import UUID
            try:
                delivery_uuid = str(UUID(delivery_id))
            except (ValueError, AttributeError, TypeError) as error:
                raise AccessDenied(_('A canonical native delivery identity is required.')) from error
            event = self.env['layi.native.delivery'].search([('delivery_id', '=', delivery_uuid)], limit=1)
            key = self.env.context.get('layi_native_external_actor_key')
            binding = self.env['layi.native.binding'].search([
                ('record_model', '=', self._name), ('record_id', '=', self.id),
                ('thread_id', '=', self.env.context.get('layi_native_bound_thread_id')),
            ], limit=1)
            expected_author = config.get('layi_native_workspace.delivery_author_uid')
            registration = config.get('layi_native_workspace.transport_registration')
            command = self.env.context.get('layi_native_delivery_payload')
            if (len(self) != 1 or not self.env.context.get('layi_native_delivery_admitted')
                    or self.env.context.get('layi_native_transport_registration') != (registration or {}).get('registrationId')
                    or (registration or {}).get('nativeUserId') != self.env.uid
                    or len(binding) != 1 or len(event) != 1 or event.binding_id != binding
                    or event.as_native_user_id != self.env.uid or self.env.uid <= 2
                    or event.as_native_user_id != expected_author or event.external_id != key
                    or event.state != 'pending' or event.native_message_id
                    or not isinstance(command, dict)
                    or command.get('deliveryId') != event.delivery_id
                    or command.get('idempotencyKey') != event.idempotency_key
                    or command.get('externalId') != key
                    or command.get('threadId') != binding.thread_id
                    or command.get('asUserId') != expected_author):
                raise AccessDenied(_('A pending native command and exact native worker/thread must bound this message.'))
            self = self.with_context(
                layi_native_delivery_row_id=delivery_uuid,
                layi_native_external_actor_key=key,
                layi_native_bound_ref=(self._name, self.id),
                layi_native_from_delivery=True,
            )
        return super().message_post(**kwargs)


class LayiNativeMessage(models.Model):
    _inherit = 'mail.message'

    @api.model_create_multi
    def create(self, vals_list):
        messages = super().create(vals_list)
        if not self.env.context.get('layi_native_skip_observation'):
            for message in messages:
                observe_message(message)
        return messages

    def write(self, values):
        if not values.keys() & {'body', 'attachment_ids', 'subject'}:
            return super().write(values)
        observed = self.env['mail.message']
        for message in self:
            binding = self.env['layi.native.binding'].search([
                ('record_model', '=', message.model), ('record_id', '=', message.res_id),
            ], limit=1)
            if binding:
                observed |= message
                if message.message_type not in {'comment', 'email'}:
                    raise AccessDenied(_('Only actual native comments can be edited through the provider.'))
                thread = message.env[message.model].browse(message.res_id).with_context(layi_native_observed_update=True)
                thread._check_can_update_message_content(message.sudo())
        if self.env.context.get('layi_native_delete_intent'):
            return super().write(values)
        before = {message.id: message.snapshot_for_provider() for message in observed}
        result = super().write(values)
        for message in observed.exists():
            binding = self.env['layi.native.binding'].for_message(message)
            if before[message.id]['body'] != str(message.body or ''):
                self.env['layi.native.events'].register(binding, 'message.updated', message=message)
            before_attachments = before[message.id]['attachments']
            after_attachments = message.snapshot_for_provider()['attachments']
            if before_attachments != after_attachments:
                self.env['layi.native.events'].register_file_change(message, before_attachments, after_attachments)
        return result

    def unlink(self):
        if not self.env.context.get('layi_native_delete_intent'):
            for message in self:
                if self.env['layi.native.binding'].search_count([
                    ('record_model', '=', message.model), ('record_id', '=', message.res_id),
                ]) and message.message_type in {'comment', 'email'}:
                    raise AccessDenied(_('Only fixed native commands can mutate provider messages..'))
        snapshots = []
        for message in self:
            binding = self.env['layi.native.binding'].search([
                ('record_model', '=', message.model), ('record_id', '=', message.res_id),
            ], limit=1)
            if binding:
                snapshots.append((message.id, binding, self.env['layi.native.events'].message_payload(message)))
        result = super().unlink()
        for message_id, binding, payload in snapshots:
            # Native record body/author/file digests were read before removal;
            # continue only through the bound persistent thread and old values.
            event_payload = {'nativeMessageId': message_id, 'prior': payload,
                           'deletedNativeMessageId': message_id,
                           'nativeEventRevision': binding.descriptor_version}
            self.env['layi.native.events'].with_context(layi_native_skip_observation=True).register(binding, 'message.deleted', payload=event_payload)
        return result

    def snapshot_for_provider(self):
        self.ensure_one()
        return {
            'body': str(self.body or ''),
            'attachments': [
                {'id': a.id, 'name': a.name, 'mimetype': a.mimetype,
                 'size': a.file_size, 'digest': a.checksum} for a in self.attachment_ids
            ],
        }


class LayiNativeMember(models.Model):
    _inherit = 'discuss.channel.member'

    @api.model_create_multi
    def create(self, vals_list):
        members = super().create(vals_list)
        for member in members:
            if member.guest_id:
                continue
            binding = self.env['layi.native.binding'].search([
                ('record_model', '=', 'discuss.channel'), ('record_id', '=', member.channel_id.id),
            ], limit=1)
            if binding:
                self.env['layi.native.events'].register(binding, 'member.joined', payload={
                    'threadId': binding.thread_id, 'nativeUserIds': member.partner_id.user_ids.ids,
                    'memberId': member.id, 'memberRevision': f'odoo://discuss.channel.member/{member.id}/joined',
                })
        return members

    def unlink(self):
        snapshots = []
        for member in self:
            binding = self.env['layi.native.binding'].search([
                ('record_model', '=', 'discuss.channel'), ('record_id', '=', member.channel_id.id),
            ], limit=1)
            if binding:
                snapshots.append((member, binding, member.partner_id.user_ids.ids))
        result = super().unlink()
        for member, binding, users in snapshots:
            self.env['layi.native.events'].register(binding, 'member.left', payload={
                'threadId': binding.thread_id, 'nativeUserIds': users,
                'memberId': member.id, 'memberRevision': f'odoo://discuss.channel.member/{member.id}/left',
            })
        return result
