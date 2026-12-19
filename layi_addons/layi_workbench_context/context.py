# SPDX-License-Identifier: LGPL-3.0-or-later
from datetime import datetime, timezone
import re

from odoo import models
from odoo.exceptions import AccessDenied
from odoo.http import request
from odoo.addons.layi_workspace_auth import authority, relay


def present(data):
    origin, prefix = data['workspaceOrigin'], data['issuePrefix']
    if not re.fullmatch(r'https://[a-zA-Z0-9.-]+(?::[0-9]{1,5})?', origin) or not re.fullmatch(r'[a-zA-Z0-9_-]+', prefix):
        raise ValueError('Expected a trusted company workspace')
    observed = datetime.fromisoformat(data['asOf'].replace('Z', '+00:00'))
    if not -5 <= (datetime.now(timezone.utc) - observed).total_seconds() <= 90:
        raise ValueError('Stale workspace projection')
    if (len(data['goals']) > 3 or len(data['interactions']) > 5
            or any(not relay._uuid(goal['id']) for goal in data['goals'])
            or any(not relay._uuid(item['taskId']) for item in data['interactions'])):
        raise ValueError('Invalid workbench references')
    return dict(data, base=f'{origin}/{prefix}', refreshed=observed.strftime('%Y-%m-%d %H:%M UTC'))


class WorkbenchContext(models.Model):
    _inherit = 'layi.workspace.mapping'

    def _workbench_widgets(self):
        self.ensure_one()
        return {'goals': 'Goals', 'knowledge': 'Knowledge', 'budget': 'Workforce budget',
                'activity': 'Worker activity', **self._service_widgets()}

    def _workbench_shell(self):
        if not request or request.session.context.get('layi_native_mapping_id') != self.id:
            return None
        return {'binding': relay.service_binding_id(self.service_key), 'service': self.service_key,
                'csrf': request.csrf_token()}

    def _workbench_selection(self):
        return {'bindingId': request.session.context['layi_binding_id'], 'companyId': self.company_id.layi_company_uuid,
                'applicationId': self.application_id, 'actorUserId': self.actor_user_id,
                'nativeDatabaseRef': self.native_database_ref, 'serviceKey': self.service_key}

    def _workbench_context(self):
        self.ensure_one()
        if (not request or self.customer_project_id or not self.active
                or request.env.su or request.env.uid != self.native_user_id.id
                or request.session.context.get('layi_native_mapping_id') != self.id
                or request.session.context.get('layi_service_key') != self.service_key
                or request.env.companies != self.company_id):
            return None
        try:
            return present(authority.workbench_context(self._workbench_selection()))
        except (AccessDenied, ValueError, TypeError, KeyError, AttributeError):
            return None

    def _sales_overview(self, *, record=None, stage=None):
        result = super()._sales_overview(record=record, stage=stage)
        result['workbench'] = self._workbench_shell()
        if record is None:
            result['desk'] = self._workbench_context()
        return result
