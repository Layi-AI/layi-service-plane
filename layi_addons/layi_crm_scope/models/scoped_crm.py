# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


SCOPE_KEYS = ('layi_registry_ref', 'layi_binding_type', 'layi_customer_project_id', 'layi_company_uuid')


def _context(scope):
    return {
        key: scope.env.context[key] for key in (
            'lang', 'allowed_company_ids', 'layi_scope_active', *SCOPE_KEYS,
            'layi_company_numeric_id', 'layi_actor_id', 'layi_authority_revision',
            'layi_expected_authority_revision',
        )
    }


class LayiScopedFields(models.AbstractModel):
    _name = 'layi.scoped.fields'
    _description = 'Exact immutable scope carried by selected CRM rows'

    layi_registry_ref = fields.Char(index=True, copy=False, readonly=True)
    layi_customer_project_id = fields.Char(index=True, copy=False, readonly=True)
    layi_company_uuid = fields.Char(index=True, copy=False, readonly=True)
    layi_binding_type = fields.Selection([
        ('direct_company', 'Direct company service binding'),
        ('reseller_project', 'Reseller delegated Paperclip project'),
    ], copy=False, readonly=True, index=True)

    @api.constrains('layi_registry_ref', 'layi_binding_type', 'layi_customer_project_id', 'layi_company_uuid', 'company_id')
    def _layi_confine_record(self):
        for record in self:
            refs = tuple(record[key] for key in SCOPE_KEYS if key != 'layi_customer_project_id')
            requires_project = record.layi_binding_type == 'reseller_project' and not record.layi_customer_project_id
            if record.layi_binding_type == 'direct_company' and record.layi_customer_project_id:
                raise ValidationError(_('Direct service has no Paperclip project claim.'))
            if any(refs and not part for part in refs) or requires_project:
                raise ValidationError(_('Scoped records require a complete binding and company UUID.'))
            if self.env.context.get('layi_scope_active'):
                if requires_project or not all(refs) or any(
                    (record[key] or None) != self.env.context.get(key) for key in SCOPE_KEYS
                ) or record.company_id.id != self.env.context.get('layi_company_numeric_id'):
                    raise ValidationError(_('Cross-project or company write rejected.'))

    @api.model
    def _layi_scoped_defaults(self, values):
        if not self.env.context.get('layi_scope_active'):
            return values
        if vals_has_scope_mismatch(values, self.env.context):
            raise ValidationError(_('Exact single-record confinement required.'))
        return values | {key: self.env.context[key] for key in SCOPE_KEYS} | {
            'company_id': self.env.context['layi_company_numeric_id'],
        }

    @api.model_create_multi
    def create(self, vals_list):
        return super().create([
            self._layi_scoped_defaults(dict(values)) for values in vals_list
        ])

    def write(self, values):
        if any(key in values for key in SCOPE_KEYS):
            raise ValidationError(_('Layi scope is immutable.'))
        return super().write(values)

    @api.model
    def default_get(self, field_names):
        values = super().default_get(field_names)
        if self.env.context.get('layi_scope_active'):
            values.update(
                {key: self.env.context[key] for key in SCOPE_KEYS if key in field_names},
                company_id=self.env.context['layi_company_numeric_id'],
            )
        return values

    @api.model
    def _layi_scoped_search(self, domain=None):
        if not self.env.context.get('layi_scope_active'):
            raise ValidationError(_('This private search requires a trusted binding.'))
        return self.search(domain or [])

    def _layi_scoped_read(self):
        for record in self:
            if self.env.context.get('layi_scope_active') and any(
                (record[key] or None) != self.env.context.get(key) for key in SCOPE_KEYS
            ):
                raise ValidationError(_('Orphaned or cross-project record is not available.'))
        return self


def vals_has_scope_mismatch(values, context):
    return any(key in values and (values[key] or None) != context[key] for key in SCOPE_KEYS)


class ResCompany(models.Model):
    _inherit = 'res.company'
    layi_company_uuid = fields.Char(index=True, copy=False)


class ResPartner(models.Model):
    _name = 'res.partner'
    _inherit = ['res.partner', 'layi.scoped.fields']

    layi_company_id = fields.Many2one(string='Layi Company', related='company_id', index=True, store=True)

    def _layi_related_same_project(self, related):
        return all(
            record.layi_registry_ref == self.layi_registry_ref
            and record.layi_customer_project_id == self.layi_customer_project_id
            and record.layi_company_uuid == self.layi_company_uuid
            for record in related
        )


class CrmLead(models.Model):
    layi_company_id = fields.Many2one('res.company', string='Layi Company', related='company_id', index=True, store=True)

    _name = 'crm.lead'
    _inherit = ['crm.lead', 'layi.scoped.fields']

    layi_registry_ref = fields.Char(copy=False, readonly=True, index=True)
    layi_customer_project_id = fields.Char(copy=False, readonly=True, index=True)
    layi_binding_type = fields.Selection([
        ('direct_company', 'Direct company (never a Paperclip project)'),
        ('reseller_project', 'Reseller delegated Paperclip project'),
    ], copy=False, readonly=True, index=True)

    @api.depends('partner_id')
    def _compute_partner_name(self):
        scoped = self.filtered(lambda lead: lead.layi_binding_type == 'reseller_project')
        for lead in scoped:
            lead._check_partner_scope()
            lead.partner_name = lead.partner_id.name if lead.partner_id else False
        return super(CrmLead, self - scoped)._compute_partner_name()

    @api.depends('partner_id')
    def _compute_contact_name(self):
        scoped = self.filtered(lambda lead: lead.layi_binding_type == 'reseller_project')
        for lead in scoped:
            lead.contact_name = lead.partner_id.name if lead.partner_id else False
        return super(CrmLead, self - scoped)._compute_contact_name()

    @api.constrains('partner_id')
    def _check_partner_scope(self):
        for lead in self:
            partner = lead.partner_id
            if partner and (any(
                partner[key] != lead[key] for key in SCOPE_KEYS
            ) or any(
                parent and any(parent[key] != lead[key] for key in SCOPE_KEYS)
                for parent in (partner.parent_id,)
            )):
                raise ValidationError(_('Orphaned or cross-project partner rejected.'))

    @api.depends('team_id', 'user_id')
    def _compute_company_id(self):
        scoped = self.filtered(lambda lead: self.env.context.get('layi_scope_active') or lead.layi_registry_ref)
        for lead in scoped:
            lead.company_id = self.env.context.get('layi_company_numeric_id') or lead.company_id
        return super(CrmLead, self - scoped)._compute_company_id()

    def _compute_team_id(self):
        if self.env.context.get('layi_scope_active'):
            self = self.with_context(default_user_id=False)
            self.user_id = False
        return super()._compute_team_id()

    def _compute_stage_id(self):
        if self.env.context.get('layi_scope_active'):
            self.team_id = False
            return super()._compute_stage_id()
        return super()._compute_stage_id()

    @api.model
    def default_get(self, field_names):
        values = super().default_get(field_names)
        if self.env.context.get('layi_scope_active'):
            values.update({
                'type': 'opportunity',
                'user_id': False,
                'team_id': False,
                'company_id': self.env.context['layi_company_numeric_id'],
            })
        return values

    def _create_customer(self):
        self.ensure_one()
        Partner = self.env['res.partner'].with_context(default_parent_id=False, default_company_id=False)
        if self.partner_id:
            self._check_partner_scope()
            return self.partner_id
        return Partner.create({
            'name': self.contact_name or self.partner_name or self.name,
            'email': lead_email(self),
            'parent_id': False,
            'company_id': self.company_id.id,
            'type': 'contact',
            'user_id': False,
        })

    def _find_matching_partner(self):
        self.ensure_one()
        expected = self.layi_customer_project_id or self.env.context.get('layi_customer_project_id')
        own_type = self.layi_binding_type or self.env.context.get('layi_binding_type')
        if own_type != 'reseller_project' or not expected:
            if own_type == 'direct_company' and expected:
                raise ValidationError(_('Direct binding cannot claim a Paperclip project.'))
            return super()._find_matching_partner() if not own_type else self.env['res.partner']
        if self.partner_id:
            self._check_partner_scope()
            return self.partner_id
        email = lead_email(self)
        if not email:
            return self.env['res.partner']
        partner = self.env['res.partner'].search([
            ('email_normalized', '=', email),
            ('layi_registry_ref', '=', self.layi_registry_ref or self.env.context.get('layi_registry_ref')),
            ('layi_binding_type', '=', own_type),
            ('layi_customer_project_id', '=', expected),
            ('layi_company_uuid', '=', self.layi_company_uuid or self.env.context.get('layi_company_uuid')),
            ('company_id', '=', self.company_id.id or self.env.context.get('layi_company_numeric_id')),
        ], order='id', limit=2)
        return partner[:1]

    def _prepare_partner_name_from_partner(self, partner):
        if self.env.context.get('layi_scope_active') or self.layi_customer_project_id:
            return {'partner_name': partner.name}
        return super()._prepare_partner_name_from_partner(partner)

    def _prepare_contact_name_from_partner(self, partner):
        if self.env.context.get('layi_scope_active') or self.layi_customer_project_id:
            return {'contact_name': partner.name}
        return super()._prepare_contact_name_from_partner(partner)


def lead_email(lead):
    return lead.email_normalized or False
