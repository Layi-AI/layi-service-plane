# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
from odoo import api, models
from odoo.fields import Domain


class LayiProjectWorkspaceThread(models.AbstractModel):
    _inherit = 'layi.native.thread'

    @api.model
    def _extension_manifest(self):
        return {**super()._extension_manifest(), 'project.project': {
            'reference': 'project.project', 'nativeModel': 'project.project',
            'scope': 'record', 'contextField': 'project_id',
            'operations': ['thread.read', 'message.post'], 'permissions': 'native-record-acl',
        }}

    @api.model
    def _thread_descriptor(self, record):
        if record._name != 'project.project':
            return super()._thread_descriptor(record)
        binding = self.env['layi.native.contract'].current()
        if not binding or len(record) != 1 or not record.exists() or not record.has_access('read'):
            return None
        return {
            'scope': 'record', 'descriptorVersion': 'v1',
            'modelRef': record._name, 'recordId': record.id,
            'digest': record.write_date.isoformat() if record.write_date else 'unversioned',
            'context': {'kind': 'project', 'nativeProjectId': record.id,
                        'companyId': binding.company_uuid, 'projectId': binding.project_uuid or None,
                        'projectConfinement': 'not-established',
                        'operations': ['thread.read', 'message.post'],
                        'referenceId': f'odoo://project.project/{record.id}/v1'},
        }


class LayiProjectThreadAccess(models.Model):
    _inherit = 'project.project'

    def _mail_get_operation_for_mail_message_operation(self, message_operation):
        if message_operation == 'create':
            # Native project chatter has public employee access. This follows
            # existing project.task/email conventions, never sudo or a model proxy.
            return [(Domain.TRUE, 'read')]
        return super()._mail_get_operation_for_mail_message_operation(message_operation)
