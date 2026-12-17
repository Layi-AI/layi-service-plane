# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
"""Checked source mutation exclusively through finite native commands."""
import hmac
import uuid
from odoo import api, models
from odoo.exceptions import AccessDenied
from odoo.addons.layi_native_workspace.models.contracts import canonical


class LayiNativeSourceMutationGuard(models.AbstractModel):
    _name = 'layi.native.source.mutation.guard'
    _description = 'Endpoint-derived native source authority; no general editable Source API'

    def admitted_command(self):
        values = self.env.context.get('layi_native_source_command')
        request_id = self.env.context.get('layi_native_source_request_id')
        if not isinstance(values, dict) or not isinstance(request_id, str):
            raise AccessDenied(self.env._('Only an exact finite command may mutate native source facts.'))
        expected = hmac.new(
            self.env['layi.native.document.authorization']._key(),
            canonical(self.env['layi.native.document.authorization'].validate(values)).encode(), 'sha256',
        ).hexdigest()
        if self.env.context.get('layi_native_source_guard') != expected:
            raise AccessDenied(self.env._('Signed native source graph proof does not match this operation.'))
        return values

    @api.model_create_multi
    def create(self, values_list):
        values = self.admitted_command()
        required = {
            'layi.native.source.authorization': {'registration_request_id', 'registered_source_id',
                'attachment_revision', 'document_name', 'company_id', 'project_id', 'service_binding_id',
                'native_database_ref', 'native_thread_id', 'native_message_id', 'native_attachment_id',
                'authority_revision', 'authority_reference'},
            'layi.native.source.generation': {'authorization_id', 'generation_id', 'host_generation',
                'reserved_native_revision', 'attachment_revision', 'document_name', 'withdrawn',
                'document_bytes', 'document_mimetype'},
        }.get(self._name)
        for row in values_list:
            replay_fields = {'operation_id', 'request_hash'} if self._name == 'layi.native.source.generation' else set()
            if required is None or set(row) not in (required, required | replay_fields) or required - set(row):
                raise AccessDenied(self.env._('Immutable source records accept only their finite command fields.'))
            if replay_fields and (len(row.get('request_hash', '')) != 64
                                  or uuid.UUID(row.get('operation_id', '00000000-0000-0000-0000-000000000000')).version != 4):
                raise AccessDenied(self.env._('Signed source operation identity is invalid.'))
            if self._name == 'layi.native.source.authorization':
                if (row['registered_source_id'] != values['registeredSourceId']
                        or row['company_id'] != values['companyId']
                        or row['project_id'] != values['projectId']
                        or row['service_binding_id'] != values['serviceBindingId']
                        or row['native_thread_id'] != values['threadId']
                        or row['native_message_id'] != values['nativeMessageId']
                        or row["native_database_ref"] != values["databaseRef"]):
                    raise AccessDenied(self.env._('The registered source identity may not be substituted.'))
            elif row['generation_id'] != self.env.context['layi_native_source_request_id']:
                raise AccessDenied(self.env._('Only the exact finite generation request may be persisted.'))
        return super().create(values_list)

    def write(self, values):
        command = self.admitted_command()
        request_id = self.env.context['layi_native_source_request_id']
        for row in self:
            if self._name == 'layi.native.source.authorization' and set(values) == {'activation_intent_id', 'activation_intent_hash'}:
                uuid.UUID(values['activation_intent_id']).version
                if len(values['activation_intent_hash']) != 64:
                    raise AccessDenied(self.env._('Malformed activation intent replay facts.'))
                continue
            generation = self.env['layi.native.source.generation'].search([
                ('generation_id', '=', request_id), ('authorization_id', '=', row.id),
            ], limit=1) if self._name == 'layi.native.source.authorization' else row
            if (len(generation) != 1 or generation.authorization_id.registered_source_id != command['registeredSourceId']
                    or generation.reserved_native_revision != generation.authorization_id.native_revision + 1):
                raise AccessDenied(self.env._('Only the exact pending source generation can receive progress.'))
            if self._name == 'layi.native.source.generation':
                if (generation.generation_id != request_id or set(values) != {'native_revision', 'event_json', 'result_json'}
                        or generation.result_json or generation.native_revision != 0
                        or type(values.get('native_revision')) is not int
                        or values['native_revision'] != generation.reserved_native_revision
                        or values.get('result_json', {}).get('nativeRevision') != str(generation.reserved_native_revision)):
                    raise AccessDenied(self.env._('Immutable generation receipt must be its exact finite document event.'))
            else:
                if (set(values) != {'native_revision', 'host_generation', 'attachment_revision', 'document_name', 'withdrawn'}
                        or type(values.get('native_revision')) is not int
                        or values['native_revision'] != generation.reserved_native_revision
                        or values['host_generation'] != generation.host_generation
                        or values['withdrawn'] != generation.withdrawn
                        or (row.withdrawn and not values['withdrawn'])):
                    raise AccessDenied(self.env._('Source progress cannot rebind identifiers, revision, receipt or withdrawal.'))
        return super().write(values)

    def unlink(self):
        raise AccessDenied(self.env._('Registered sources and generations cannot be deleted through caller ORM access.'))
