# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
"""Resolve native references through host descriptors, never model/method enumeration."""
from odoo import api, fields, models
from odoo.exceptions import AccessDenied


def company_matched(env, descriptor):
    # This is ordinary database-company fencing, NOT reseller customer isolation.
    return descriptor.get('context', {}).get('companyId') == env.company.layi_company_uuid


def bound_company_uuid(binding):
    """The authoritative company for a native thread binding.

    The owning company is the persisted ``companyId`` written into the binding's
    descriptor context by :meth:`layi.native.thread.descriptor_for` (from the
    registered ``layi.native.contract`` installation, never from request input).
    A client-supplied ``companyId`` is never authority: only the stored binding
    row is consulted.
    """
    return (binding.context_json or {}).get('companyId') or False


def installation_company_uuid(env):
    """The company UUID of the single active contract installation in this env."""
    contract = env['layi.native.contract'].current()
    return contract.company_uuid or False


class LayiNativeThread(models.AbstractModel):
    _name = 'layi.native.thread'
    _description = 'Native discuss.channel and registered host-app mail.thread access'

    def _extension_manifest(self):
        return {}

    def enforce_company(self, binding):
        """Deny any native thread operation whose owning company is not this one.

        ``binding`` is the persisted native binding; its owning company comes
        from the stored descriptor context, not from request input. This is the
        one place every native thread read/write path is fenced.
        """
        if not company_matched(self.env, {'context': {'companyId': bound_company_uuid(binding)}}):
            raise AccessDenied(self.env._('This native thread belongs to a different native company.'))
        return binding

    def _thread_descriptor(self, record):
        return None

    @staticmethod
    def native_ref(binding):
        return f'odoo:{binding.record_model}:{binding.record_id}'

    def parse_native_ref(self, native_ref):
        if not isinstance(native_ref, str) or not native_ref.startswith('odoo:'):
            raise AccessDenied(self.env._('A persisted provider reference is required.'))
        parts = native_ref.split(':')
        if len(parts) != 3:
            raise AccessDenied(self.env._('Use one complete persisted native reference, not model enumeration.'))
        _, reference, raw_id = parts
        for descriptor in self._extension_manifest().values():
            if descriptor['reference'] == reference and raw_id.isdigit() and int(raw_id) > 0:
                return descriptor['nativeModel'], int(raw_id)
        raise AccessDenied(self.env._('No host-app descriptor accepts this native reference.'))

    def _thread_scope(self, channel):
        if channel.channel_type == 'chat':
            return 'direct'
        if channel.channel_type == 'group':
            return 'group'
        # Odoo 20's default all-internal-employees channel is not this resource's
        # private designated-group scope. Public publishing is not implied.
        if channel.channel_type == 'channel' and channel.group_public_id and channel.group_public_id != self.env.ref('base.group_user'):
            return 'private'
        raise AccessDenied(self.env._('Only direct, group, designated-private or record scopes are admitted.'))

    def descriptor_for(self, native, access_operation='read', contract=None):
        if native._name == 'discuss.channel':
            if not native.exists().has_access('read'):
                raise AccessDenied(self.env._('The native discussion is not accessible.'))
            if native.channel_type in {'chat', 'group'} and not native.self_member_id:
                raise AccessDenied(self.env._('A direct/group thread requires actual current membership.'))
            return {'scope': self._thread_scope(native), 'descriptorVersion': 'v1',
                    'modelRef': 'discuss.channel', 'recordId': native.id,
                    'digest': f'native:discuss.channel:{native.id}:{native.uuid}',
                    'context': {'channelType': native.channel_type,
                                'authorizedGroupId': native.group_public_id.id or None,
                                'companyId': installation_company_uuid(self.env)}}
        descriptor = self._thread_descriptor(native)
        if (not isinstance(descriptor, dict)
                or set(descriptor) != {'scope', 'descriptorVersion', 'modelRef', 'recordId', 'context', 'digest'}):
            raise AccessDenied(self.env._('The requested host record extension does not admit this reference.'))
        required = {'scope', 'descriptorVersion', 'modelRef', 'recordId', 'context', 'digest'}
        if (not isinstance(descriptor, dict) or set(descriptor) != required
                or descriptor['scope'] != 'record' or descriptor['modelRef'] != native._name
                or descriptor['recordId'] != native.id or not isinstance(descriptor['context'], dict)
                or not native.exists().has_access(access_operation)):
            raise AccessDenied(self.env._('This host record has no valid ThreadDescriptor or native ACL access.'))
        return descriptor

    def bind_ref(self, native_ref):
        model, native_id = self.parse_native_ref(native_ref)
        record = self.env[model].browse(native_id).exists()
        if len(record) != 1:
            raise AccessDenied(self.env._('The registered native record is unavailable.'))
        return self.enforce_company(self.env['layi.native.binding'].ensure_thread(record))

    def binding_by_id(self, thread_id, operation='read'):
        import uuid
        try:
            thread_uuid = str(uuid.UUID(thread_id))
        except (ValueError, AttributeError) as error:
            raise AccessDenied(self.env._('A complete native provider thread UUID is required.')) from error
        if thread_uuid != thread_id:
            raise AccessDenied(self.env._('Native provider thread ID must be canonical lowercase.'))
        binding = self.env['layi.native.binding'].search([('thread_id', '=', thread_uuid)], limit=1)
        if not binding:
            raise AccessDenied(self.env._('Unknown native thread reference.'))
        return self.access(binding, operation)

    def access(self, binding, operation='read'):
        if len(binding) != 1 or not self.env['layi.native.person'].current():
            raise AccessDenied(self.env._('Exact current native human mapping required.'))
        self.enforce_company(binding)
        self.descriptor_for(binding.native_thread(), 'read')
        return binding

    def binding_for_message(self, message, operation='read'):
        binding = self.env['layi.native.binding'].for_message(message)
        # The fixed command has already checked this source binding/current
        # person. Further provider commands validate edit/delete native access.
        return binding


class LayiNativeBinding(models.Model):
    _name = 'layi.native.binding'
    _description = 'Native provider ref to actual Discuss/mail.thread; never a conversation copy'
    _thread_unique = models.Constraint('UNIQUE(thread_id)', 'Stable provider thread ID must be unique.')
    _native_thread_unique = models.Constraint('UNIQUE(record_model, record_id)', 'One provider ref per native thread.')
    _scope_check = models.Constraint("CHECK(scope IN ('direct','group','private','record'))", 'Only actual provider thread scopes.')

    thread_id = fields.Char(required=True, readonly=True, index=True)
    record_model = fields.Char(required=True, readonly=True)
    record_id = fields.Integer(required=True, readonly=True, index=True)
    scope = fields.Selection([('direct', 'Direct'), ('group', 'Group'), ('private', 'Private'), ('record', 'Record thread')], required=True, readonly=True)
    descriptor_version = fields.Char(required=True, readonly=True)
    descriptor_digest = fields.Char(required=True, readonly=True)
    context_json = fields.Json(required=True, readonly=True)
    channel_type = fields.Char(readonly=True)
    active = fields.Boolean(default=True, required=True, readonly=True)
    is_channel = fields.Boolean(compute='_compute_channel', compute_sudo=True)
    channel_id = fields.Many2one('discuss.channel', compute='_compute_channel', compute_sudo=True)

    @api.depends('record_model')
    def _compute_channel(self):
        for row in self:
            row.is_channel = row.record_model == 'discuss.channel'
            row.channel_id = row.record_id if row.is_channel else False

    def ensure_thread(self, native):
        # Descriptor acquisition checks native ACL with the current ordinary
        # user. The technical reference-fixture row does not confer authority.
        descriptor = self.env['layi.native.thread'].descriptor_for(native)
        binding = self.search([
            ('record_model', '=', descriptor['modelRef']), ('record_id', '=', descriptor['recordId']),
        ], limit=1)
        values = {'record_model': descriptor['modelRef'], 'record_id': descriptor['recordId'],
                  'scope': descriptor['scope'], 'descriptor_version': str(descriptor['descriptorVersion']),
                  'descriptor_digest': descriptor['digest'], 'context_json': descriptor['context'],
                  'channel_type': native.channel_type if native._name == 'discuss.channel' else False,
                  'active': True}
        if binding:
            if binding.context_json != values['context_json'] and binding.channel_type in {'chat', 'group'}:
                raise AccessDenied(self.env._('An existing direct/group binding must not change native scope.'))
            current_values = {field: binding[field] for field in values}
            if current_values != values:
                binding.write(values)
            return binding
        import uuid
        return self.create({'thread_id': str(uuid.uuid4()), **values})

    def native_thread(self):
        self.ensure_one()
        self.env['layi.native.thread'].enforce_company(self)
        return self.env[self.record_model].browse(self.record_id).exists().with_context(
            layi_native_bound_ref=(self.record_model, self.record_id),
        )

    def messages(self):
        self.ensure_one()
        return self.env['mail.message'].search([
            ('model', '=', self.record_model), ('res_id', '=', self.record_id),
            ('message_type', 'in', ['comment', 'email']),
        ], order='id', limit=100)

    def members(self):
        self.ensure_one()
        if not self.is_channel:
            return []
        return self.native_thread().channel_member_ids.partner_id.user_ids.filtered(
            lambda user: self.env.company in user.company_ids,
        ).ids

    def context(self):
        self.ensure_one()
        return {**self.context_json, 'descriptorVersion': self.descriptor_version,
                'descriptorDigest': self.descriptor_digest}

    def for_message(self, message):
        if len(message) != 1:
            raise AccessDenied(self.env._('Exactly one native message reference is required.'))
        binding = self.search([('record_model', '=', message.model), ('record_id', '=', message.res_id)], limit=1)
        if not binding:
            raise AccessDenied(self.env._('Message is not a registered native provider thread message.'))
        self.env['layi.native.thread'].enforce_company(binding)
        return binding
