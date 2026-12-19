# SPDX-License-Identifier: LGPL-3.0-or-later
from odoo import _, api, fields, models
from odoo.exceptions import AccessDenied, ValidationError


class MailingMailing(models.Model):
    _name = 'mailing.mailing'
    _inherit = ['mailing.mailing', 'layi.marketing.native.scope']

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.context.get('layi_marketing_native_user'):
            for values in vals_list:
                if values.get('state', 'draft') != 'draft' or values.get('schedule_date') or values.get('schedule_type', 'now') != 'now':
                    raise AccessDenied(_('The curated workspace can only create unscheduled drafts.'))
                if 'mailing_model_id' in values and values['mailing_model_id'] != self.env.ref('mass_mailing.model_mailing_list').id:
                    raise AccessDenied(_('This slice does not accept arbitrary recipient models.'))
        return super().create(vals_list)

    def write(self, values):
        if self.env.context.get('layi_marketing_native_user') and (
            set(values) - {'subject', 'preview', 'body_arch'} or any(record.state != 'draft' for record in self)
        ):
            raise AccessDenied(_('Only draft content may be edited in the curated workspace.'))
        if self.env.context.get('layi_marketing_native_user') and (
            'schedule_date' in values or 'schedule_type' in values or 'state' in values
        ):
            raise AccessDenied(_('Native scheduling and sending release authority is not in this slice.'))
        return super().write(values)


class MailingContact(models.Model):
    _name = 'mailing.contact'
    _inherit = ['mailing.contact', 'layi.marketing.native.scope']

    @api.constrains('partner_id', 'layi_company_id')
    def _check_marketing_partner_company(self):
        for contact in self:
            partner = contact.partner_id
            if partner and partner.company_id and partner.company_id != contact.layi_company_id:
                raise ValidationError(_('A linked customer contact must belong to the same company.'))


class UtmCampaign(models.Model):
    _name = 'utm.campaign'
    _inherit = ['utm.campaign', 'layi.marketing.native.scope', 'mail.thread']


class CrmLead(models.Model):
    _inherit = 'crm.lead'

    @api.model
    def _search(self, domain, *args, **kwargs):
        expected = self.env.context.get('layi_marketing_company_id')
        if expected is not None:
            if 'layi_company_id' in self._fields and not self._fields['layi_company_id'].related:
                domain = [('layi_company_id', '=', expected)] + list(domain)
            else:
                domain = [('company_id', '=', expected)] + list(domain)
        elif self.env.user.has_group('layi_marketing_workspace.group_layi_marketing_operator') and not self.env.su:
            raise AccessDenied(_('This Marketing role uses only the finite native operation facade.'))
        return super()._search(domain, *args, **kwargs)
