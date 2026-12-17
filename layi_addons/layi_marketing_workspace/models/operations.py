# SPDX-License-Identifier: LGPL-3.0-or-later
"""Finite native model operations; no user-supplied model, method or domain."""

from odoo import _, api, fields, models
from odoo.exceptions import AccessDenied, AccessError, UserError
from odoo.tools import config


MAX_ID = 2147483647


class LayiMarketingOperations(models.AbstractModel):
    _name = 'layi.marketing.operations'
    _description = 'Bounded direct-company Marketing business operations'

    @api.model
    def _execute_browser(self, operation, body):
        if self.env.su and not self.env.user.has_group('layi_marketing_workspace.group_layi_marketing_operator'):
            raise AccessDenied(_('Native elevated environment cannot invoke a customer marketing view.'))
        handlers = {
            'marketing.campaigns.read': self._read_campaigns,
            'marketing.mailings.read': self._read_mailings,
            'marketing.mailings.draft.create': self._create_draft,
            'marketing.mailings.draft.prepare_from_source': self._prepare_from_source,
            'marketing.contacts.read': self._read_contacts,
            'marketing.leads.read': self._read_leads,
        }
        if operation not in handlers or not isinstance(body, dict):
            raise AccessDenied(_('Only registered native Marketing operations are available.'))
        mapping = self.env['layi.workspace.mapping'].sudo().search([
            ('native_user_id', '=', self.env.uid), ('service_key', '=', 'marketing'),
            ('native_database_ref', '=', self.env.context.get('layi_marketing_database_ref')),
        ], limit=2)
        if (len(mapping) != 1 or bool(mapping.customer_project_id) or not mapping.active
                or self.env.uid != mapping.native_user_id.id
                or not self.env.user.has_group('layi_marketing_workspace.group_layi_marketing_operator')
                or self.env.context.get('layi_marketing_database_ref') != config.get('layi_marketing_workspace.native_database_ref')):
            raise AccessDenied(_('Only one current direct-company human Marketing mapping is accepted.'))
        context = {'layi_marketing_company_id': mapping.company_id.id}
        scoped = self.with_context(**context)
        scoped = scoped.sudo()
        if not scoped.env.su or scoped.env.context.get('layi_marketing_company_id') != mapping.company_id.id:
            raise AccessDenied(_('Private model elevation did not preserve its company invariant.'))
        purpose = 'operate' if operation in {'marketing.mailings.draft.create', 'marketing.mailings.draft.prepare_from_source'} else 'browse'
        scoped._validate_mapping(mapping, purpose)
        handler = handlers[operation]
        if operation == "marketing.mailings.draft.prepare_from_source":
            records = scoped._prepare_from_source(body, mapping)
        elif operation == "marketing.mailings.draft.create":
            records = scoped._create_draft(body)
        else:
            records = getattr(scoped, dict(handlers)[operation].__name__)(body)
        return {
            'contract_version': 'layi.odoo.marketing.result.v1',
            'operation': operation,
            'service_key': 'marketing',
            'records': records,
            'source': {'kind': 'native_business_records', 'company_id': mapping.company_id.id},
        }

    def _prepare_from_source(self, body, mapping):
        return self.env['layi.marketing.document.receipt']._prepare(mapping, body)

    @api.model
    def _validate_mapping(self, mapping, purpose):
        if mapping.env.su:
            mapping = mapping.sudo(False)
        mapping.with_user(mapping.native_user_id)._validate_grants('marketing', purpose)
        if purpose == 'operate' and purpose not in mapping.mapped_roles:
            raise AccessDenied(_('The current workspace role only permits browsing.'))

    @api.model
    def _execute_machine(self, envelope, signature):
        """Do not reuse Sales's layi.service.operation authentication as a grant.

        Install an exact-scoped, Marketing-aware existing token verifier first.
        This entry deliberately fails without that integration, rather than
        accepting untrusted envelope/scope as a browser UI or identity substitute.
        """
        raise AccessDenied(_('Marketing machine operation transport is not installed.'))

    def _finite_paging(self, body, allowed):
        if set(body) - allowed or not isinstance(body.get('limit', 25), int) or isinstance(body.get('limit'), bool):
            raise UserError(_('Only the supported fields and finite paging are allowed.'))
        limit, offset = body.get('limit', 25), body.get('offset', 0)
        if not 1 <= limit <= 50 or not isinstance(offset, int) or isinstance(offset, bool) or not 0 <= offset <= 10000:
            raise UserError(_('Limit must be 1..50 and offset 0..10000.'))
        return limit, offset

    def _exact_id(self, value, field='id'):
        if value is not None and (type(value) is not int or not 1 <= value <= MAX_ID):
            raise UserError(_('%s must be a positive native record identifier.', field))
        return value

    def _read_campaigns(self, body):
        limit, offset = self._finite_paging(body, {'id', 'limit', 'offset'})
        native_id = self._exact_id(body.get('id'))
        campaigns = self.env['utm.campaign'].search([('id', '=', native_id)] if native_id else [], limit=limit + 1, offset=offset, order='id')
        return {
            'items': [{
                'id': campaign.id, 'name': campaign.title,
                'mailing_count': len(self.env['mailing.mailing'].search([('campaign_id', '=', campaign.id)])),
            } for campaign in campaigns[:limit]],
            'limit': limit, 'offset': offset, 'has_more': len(campaigns) > limit,
        }

    def _read_contacts(self, body):
        limit, offset = self._finite_paging(body, {'id', 'limit', 'offset'})
        native_id = self._exact_id(body.get('id'))
        contacts = self.env['mailing.contact'].search(
            [('id', '=', native_id)] if native_id else [], limit=limit + 1, offset=offset, order='id',
        )
        return {
            'items': [{'id': contact.id, 'name': contact.name, 'email': contact.email or None} for contact in contacts[:limit]],
            'limit': limit, 'offset': offset, 'has_more': len(contacts) > limit,
        }

    def _read_leads(self, body):
        limit, offset = self._finite_paging(body, {'id', 'limit', 'offset'})
        native_id = self._exact_id(body.get('id'))
        leads = self.env['crm.lead'].search(
            [('id', '=', native_id)] if native_id else [], limit=limit + 1, offset=offset, order='id',
        )
        return {
            'items': [{
                'id': lead.id, 'name': lead.name, 'contact_name': lead.partner_name or lead.contact_name or None,
                'email': lead.email_normalized or lead.email_from or None,
                'stage': lead.stage_id.name or None, 'source_state': lead.type,
                'active': lead.active,
            } for lead in leads[:limit]],
            'limit': limit, 'offset': offset, 'has_more': len(leads) > limit,
        }

    def _read_mailings(self, body):
        limit, offset = self._finite_paging(body, {'id', 'campaign_id', 'limit', 'offset'})
        native_id = self._exact_id(body.get('id'))
        campaign_id = self._exact_id(body.get('campaign_id'), 'campaign_id')
        domain = []
        if native_id:
            domain.append(('id', '=', native_id))
        if campaign_id:
            domain.append(('campaign_id', '=', campaign_id))
        mailings = self.env['mailing.mailing'].search(domain, limit=limit + 1, offset=offset, order='id desc')
        return {
            'items': [self._mailing_dto(mailing) for mailing in mailings[:limit]],
            'limit': limit, 'offset': offset, 'has_more': len(mailings) > limit,
        }

    def _mailing_dto(self, mailing):
        # reading stored aggregate fields on a company-filtered recordset still
        # applies the record scope; summaries never expose recipients or traces.
        fields_to_read = [
            'subject', 'state', 'schedule_type', 'schedule_date', 'sent_date', 'campaign_id',
        ]
        source = mailing.read(fields_to_read)[0]
        counts = dict.fromkeys(('outgoing', 'process', 'pending', 'sent', 'open', 'reply', 'bounce', 'error', 'cancel'), 0)
        grouped = self.env['mailing.trace']._read_group(
            [('mass_mailing_id', '=', mailing.id), ('is_test_trace', 'in', (True, False))], ['trace_status'], ['__count'],
        )
        for status, count in grouped:
            counts[status] = count
        source.update({
            'total': 0 if mailing.state == 'draft' else sum(counts.values()),
            'scheduled': counts['outgoing'], 'expected': sum(counts.values()),
            'canceled': counts['cancel'],
            'sent': sum(trace.sent_datetime is not False for trace in self.env['mailing.trace'].search([('mass_mailing_id', '=', mailing.id)])),
            'process': counts['process'], 'pending': counts['pending'],
            'delivered': counts['sent'] + counts['open'] + counts['reply'],
            'opened': counts['open'] + counts['reply'], 'replied': counts['reply'],
            'clicked': len(self.env['mailing.trace'].search([('mass_mailing_id', '=', mailing.id), ('links_click_datetime', '!=', False)])),
            'bounced': counts['bounce'], 'failed': counts['error'] + counts['bounce'],
        })
        campaign = mailing.campaign_id
        if campaign and campaign.layi_company_id.id != mailing.layi_company_id.id:
            raise AccessError(_('A mailing cannot use a foreign campaign.'))
        return {
            'id': mailing.id, 'subject': source['subject'],
            'campaign': {'id': campaign.id, 'name': campaign.title} if campaign else None,
            'source_state': source['state'],
            'schedule': {
                'type': source['schedule_type'], 'date': self._dt(source['schedule_date']),
                'sent_at': self._dt(source['sent_date']),
            },
            'outcome': {
                key: source[key] for key in (
                    'total', 'scheduled', 'expected', 'canceled', 'sent', 'process',
                    'pending', 'delivered', 'opened', 'clicked', 'replied', 'bounced', 'failed',
                )
            },
            'note': None,
        }

    def _create_draft(self, body):
        if set(body) - {'subject', 'preview', 'body_text', 'campaign_id'}:
            raise UserError(_('Only subject, preview, plain-text body and campaign are accepted.'))
        subject, preview = self._canonical_text(body.get('subject'), 'Subject'), self._optional_text(body.get('preview'))
        body_text = self._optional_text(body.get('body_text'))
        if any('<' in value or '>' in value for value in (subject, preview, body_text)):
            raise UserError(_('This initial vertical accepts plain text, not markup or embedded assets.'))
        campaign_id = self._exact_id(body.get('campaign_id'), 'campaign_id')
        if campaign_id is None:
            raise UserError(_('Select an exact existing company campaign.'))
        campaign = self.env['utm.campaign'].search([('id', '=', campaign_id)])
        if len(campaign) != 1 or campaign.layi_company_id.id != self.env.context['layi_marketing_company_id']:
            raise AccessError(_('The selected campaign is not in this Marketing company.'))
        sender = self.env.user.email_formatted
        if not sender:
            raise AccessDenied(_('A configured native sender is required before creating a draft.'))
        mailing = self.env['mailing.mailing'].create({
            'subject': subject, 'preview': preview or False, 'body_arch': body_text or False,
            'campaign_id': campaign.id, 'mailing_model_id': self.env.ref('mass_mailing.model_mailing_list').id,
            'state': 'draft', 'schedule_type': 'now', 'schedule_date': False, 'sent_date': False,
            'is_template': False, 'active': True,
            'email_from': sender,
            'ab_testing_enabled': False, 'ab_testing_schedule_datetime': False,
            'contact_list_ids': [], 'mailing_filter_ids': [],
            'mailing_domain': '[("id", "=", 0)]',
        })
        if mailing.state != 'draft' or mailing.schedule_date or mailing.sent_date:
            raise UserError(_('Draft creation did not preserve native unscheduled state.'))
        return self._mailing_dto(mailing)

    @staticmethod
    def _canonical_text(value, field):
        if not isinstance(value, str) or not 1 <= len(value.strip()) <= 200 or any(ord(c) < 32 for c in value):
            raise UserError(_('%s is required and must be at most 200 characters.', field))
        return ' '.join(value.split())

    def _optional_text(self, value):
        if value is None or value == '':
            return ''
        if len(value) > 20_000:
            raise UserError(_('Content is limited to 20,000 characters.'))
        value = value.strip()
        if any(ord(character) < 32 and character not in '\n\r\t' for character in value):
            raise UserError(_('Content contains an invalid character.'))
        return value

    @staticmethod
    def _reject_long_content():
        raise UserError(_('Content is limited to 20,000 characters.'))

    @staticmethod
    def _dt(value):
        return fields.Datetime.to_string(value) if value else None
