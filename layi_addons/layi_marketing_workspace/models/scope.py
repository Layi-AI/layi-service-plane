# SPDX-License-Identifier: LGPL-3.0-or-later
"""Direct-company native record scope; never a global project/search bypass."""

from odoo import _, api, fields, models
from odoo.exceptions import AccessDenied, AccessError


class LayiMarketingScope(models.AbstractModel):
    _name = 'layi.marketing.scope'
    _description = 'Exact native human direct-company admission'

    @api.model
    def _human_context(self, scope):
        user, mapping = scope
        if (not self.env.context.get('layi_marketing_native_user') or not scope
                or self.env.user != user or self.env.su or not user.active or user.share
                or self.env.company != mapping.company_id or self.env.companies != mapping.company_id):
            raise AccessDenied(_('Only an exact native human Marketing workspace is admitted.'))
        mapping._validate_grants('marketing', 'browse')
        if (mapping.service_key != 'marketing' or mapping.customer_project_id not in (False, None)
                or not user.has_group('layi_marketing_workspace.group_layi_marketing_operator')):
            raise AccessDenied(_('Marketing requires one direct-company native mapping.'))
        return {'layi_marketing_company_id': mapping.company_id.id}

    @property
    def _browser_context(self):
        return self.env.context.get('layi_marketing_company_id')


class LayiMarketingNativeScope(models.AbstractModel):
    _name = 'layi.marketing.native.scope'
    _description = 'Exact owned company scope for curated marketing models'

    layi_company_id = fields.Many2one('res.company', index=True, ondelete='restrict')

    @api.model_create_multi
    def create(self, vals_list):
        values = []
        for value in vals_list:
            expected = self.env.context.get('layi_marketing_company_id')
            if expected is not None:
                if 'layi_company_id' in value and value['layi_company_id'] not in (False, expected):
                    raise AccessError(_('Marketing company mismatch.'))
                value['layi_company_id'] = expected
            values.append(value)
        return super().create(values)

    def write(self, values):
        expected = self.env.context.get('layi_marketing_company_id')
        if expected is not None and 'layi_company_id' in values and values['layi_company_id'] not in (False, expected):
            raise AccessError(_('Marketing company is immutable.'))
        # Native upsert/recompute paths do not always carry the ownership tag.
        # Set only the already admitted direct-company tag, never a project one.
        if expected is not None and 'layi_company_id' not in values:
            values = dict(values) | {'layi_company_id': expected}
        return super().write(values)

    @api.model
    def _search(self, domain, *args, **kwargs):
        expected = self.env.context.get('layi_marketing_company_id')
        if expected is not None:
            domain = [('layi_company_id', '=', expected)] + list(domain)
        elif self.env.user.has_group('layi_marketing_workspace.group_layi_marketing_operator') and not self.env.su:
            raise AccessDenied(_('Model access belongs only to the finite native operations facade.'))
        return super()._search(domain, *args, **kwargs)

    def read(self, fields=None, load='_classic_read'):
        expected = self.env.context.get('layi_marketing_company_id')
        if expected is not None and any(record.layi_company_id.id != expected for record in self):
            raise AccessError(_('This record is not in the current direct Marketing company.'))
        return super().read(fields, load)
