# SPDX-License-Identifier: LGPL-3.0-or-later
from datetime import timedelta

from odoo import fields, models
from odoo.exceptions import AccessDenied
from odoo.tools import config

from .. import relay
from ..pipeline import pipeline_domain


class SalesOverview(models.Model):
    _inherit = 'layi.workspace.mapping'

    def _service_widgets(self):
        return {'pipeline': 'Open pipeline', 'overdue': 'Overdue closes'} if self.service_key == 'sales' else {}

    def _sales_overview(self, *, record=None, stage=None):
        user, company = self._validate_grants('sales', 'browse')
        if (user != self.env.user or self.customer_project_id or self.mapped_roles != ['browse']
                or company != self.env.company or company != self.env.companies
                or self.native_database_ref != config.get('layi_workspace_auth.native_database_ref')
                or not user.has_group('layi_workspace_auth.group_sales_overview')):
            raise AccessDenied('Direct Sales overview access required')

        ref = config.get('layi_workspace_auth.scope_registry_ref')
        binding = relay.service_binding_id('sales')
        now = fields.Datetime.now()
        result = {'available': False, 'refreshed': now, 'currency': company.currency_id.name}
        # The registry identifies the operational partition, never the viewer.
        # A worker registration is not a human grant; the dedicated role above is required.
        if not (relay._uuid(ref) and relay._uuid(binding) and company.layi_company_uuid):
            return result
        registry = self.env['layi.scope.registry'].sudo().search([
            ('registry_ref', '=', ref), ('db_uuid', '=', self.native_database_ref),
            ('application_id', '=', self.application_id), ('service_id', '=', binding),
            ('service_key', '=', 'sales'), ('company_uuid', '=', company.layi_company_uuid),
            ('binding_type', '=', 'direct_company'), ('project_uuid', '=', False), ('revoked', '=', False),
            ('operation', '=', 'crm.contacts.read'),
        ], limit=1)
        if not registry:
            return result

        # As in Marketing, the curated reader has no general CRM model access.
        leads = self.env['crm.lead'].sudo()
        domain = pipeline_domain(company.id, company.layi_company_uuid, registry.registry_ref)
        result['available'] = True
        if record is not None:
            lead = leads.search(domain + [('id', '=', record)], limit=1)
            result['record'] = self._opportunity(lead) if lead else None
            result['worker_panel'] = bool(lead and 'layi.agent.interaction' in self.env.registry
                                          and user.has_group('layi_agent_interaction.group_layi_agent_interaction'))
            return result

        stages = leads._read_group(domain, ['stage_id'], ['expected_revenue:sum', '__count'])
        overdue = domain + [('date_deadline', '<', now.date())]
        queue = overdue if stage is None else domain + [('stage_id', '=', stage or False)]
        recent = domain + [('create_date', '>=', now - timedelta(days=7)), ('create_date', '<=', now)]
        previous = domain + [('create_date', '>=', now - timedelta(days=14)),
                             ('create_date', '<', now - timedelta(days=7))]
        result.update(
            amount=sum(amount for _, amount, _ in stages),
            stages=[(item.id or 0, item.name or 'Unassigned', amount, count) for item, amount, count in stages],
            overdue=leads.search_count(overdue), recent=leads.search_count(recent),
            previous=leads.search_count(previous),
            queue=[self._opportunity(lead) for lead in leads.search(queue, order='date_deadline, id', limit=51)],
        )
        return result

    @staticmethod
    def _opportunity(lead):
        return {'id': lead.id, 'name': lead.name, 'stage': lead.stage_id.name or 'Unassigned',
                'amount': lead.expected_revenue, 'deadline': lead.date_deadline or 'Not set'}
