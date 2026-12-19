# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
"""Fixed authenticated worker-service catalog, not an anonymous worker listing.

This is the one selected existing Passthrough broker boundary for native
Sales account research. It does not register operations or instantiate an
Odoo integration user; a separate service validates mapping/company/task scope.
"""
from odoo import _, api, models
from odoo.exceptions import AccessDenied

from .broker import SERVICE_WORKER_BASE, VERSION


class LayiWorkerCatalog(models.AbstractModel):
    _name = 'layi.worker.catalog'
    _description = 'Authorized Passthrough worker display projection only'

    @api.private
    def _workers(self, binding):
        # Server-resolved mapping only. Callers never supply an HTTP path,
        # adapter, company/database target, anonymous body, or credential.
        envelope = {
            'contract': VERSION,
            'operation': 'catalog',
            'recording': {'model': binding['record']._name, 'id': binding['record'].id},
            'service_worker_path': SERVICE_WORKER_BASE,
            'worker': {
                'application_uuid': binding['application'],
                'project_uuid': binding['project'] or None,
                'company_uuid': binding['company'].layi_company_uuid,
                'actor_user_id': binding['mapping'].actor_user_id,
                'native_database_uuid': binding['mapping'].native_database_ref,
                'sender_mapping_id': binding['mapping'].native_user_id.id,
            },
        }
        result = self.env['layi.interaction.broker']._dispatch('catalog', envelope)
        # The normalized reply contains only agent_uid, worker_id/name and the
        # current user-role label. No business worker hiring occurs here.
        return {
            'contract': VERSION,
            'operation': 'catalog',
            'recording': {'model': binding['record']._name, 'id': binding['record'].id},
            'workers': result['workers'],
        }
