# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
"""Versioned native registry projection of a real scoped operation outcome.

This is deliberately not an event-outbox implementation. Replay of the already
persisted create receipt revalidates the original command and current authority.
"""
import hashlib
import json

from odoo import _, models
from odoo.exceptions import AccessDenied


class QualifiedOutcomePublisher(models.AbstractModel):
    _name = 'layi.crm.qualified_outcome.publisher'
    _description = 'Registry-backed projection without an independent Goal claim'

    def project(self, receipt_id, target_origin):
        receipt = self.env['layi.crm.operation.receipt'].search([
            ('receipt_id', '=', str(receipt_id)),
        ], limit=1)
        if len(receipt) != 1 or receipt.operation != 'crm.opportunities.create':
            raise AccessDenied(_('No scoped native qualification receipt.'))
        stored = receipt.stored_command
        if not isinstance(stored, dict):
            raise AccessDenied(_('Scoped create identity is unavailable.'))
        from .binding import operation_envelope
        command = operation_envelope(stored, stored.get('command'))
        binding = self.env['layi.scope.registry'].search([
            ('registry_ref', '=', receipt.registry_ref),
            ('operation', '=', receipt.operation),
            ('company_uuid', '=', command['company_id']),
        ], limit=1)
        if len(binding) != 1 or binding.revoked:
            raise AccessDenied(_('Current authority for this receipt is unavailable.'))
        admission = self.env['layi.scope.registry']._resolve_admission(
            command, None, hashlib.sha256(
                json.dumps(command, separators=(',', ':')).encode(),
            ).hexdigest(), registry_ref=receipt.registry_ref,
        )
        registry = {
            'registry_ref': receipt.registry_ref,
            'company_uuid': admission['company_uuid'],
            'project_uuid': admission['project_uuid'],
            'authority_revision': receipt.authority_revision,
            'application_binding_id': command['application_binding_id'],
            'service_binding_id': command['service_binding_id'],
            'database_ref': command['database_ref'],
            'target_origin': target_origin,
            'provision_mode': 'direct' if admission['binding_type'] == 'direct_company' else 'reseller',
        }
        return {
            'type': 'native.create_result.readback',
            'synthetic': False,
            'outbox': False,
            'registry': registry,
            'command': stored,
            'receipt': receipt.result,
        }
