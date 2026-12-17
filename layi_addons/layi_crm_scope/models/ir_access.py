# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
from odoo import models
from odoo.http import request


class IrAccess(models.Model):
    _inherit = 'ir.access'

    def _eval_context(self):
        values = super()._eval_context()
        context = self.env.context
        if context.get('layi_scope_active'):
            # with_user re-evaluates under the current narrow service identity;
            # the request never supplies this binding expression directly.
            values['layi_scope'] = {
                'registry_ref': context['layi_registry_ref'],
                'binding_type': context['layi_binding_type'],
                'project_uuid': context['layi_customer_project_id'],
                'company_row_id': context['layi_company_numeric_id'],
                'company_id': context['layi_company_uuid'],
                'actor_id': context['layi_actor_id'],
            }
        else:
            # Install-time validation must not guess or grant a project.
            values['layi_scope'] = {
                'registry_ref': '', 'binding_type': 'unauthorized',
                'project_uuid': False, 'company_row_id': -1,
                'company_id': '', 'actor_id': '',
            }
        return values

    def _get_access_context(self):
        yield from super()._get_access_context()
        import json
        yield tuple(sorted(
            (key, json.dumps(value, sort_keys=True, separators=(',', ':'), default=str))
            for key, value in self.env.context.items() if key.startswith('layi_')
        ))
