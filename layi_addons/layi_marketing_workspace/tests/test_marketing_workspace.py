# SPDX-License-Identifier: LGPL-3.0-or-later
import uuid
from datetime import datetime
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import AccessDenied, AccessError, MissingError, UserError

from .common import APPLICATION, DATABASE, MarketingFixture


class TestMarketingWorkspace(MarketingFixture):
    def setUp(self):
        super().setUp()

    def test_overview_filters_drafts_and_non_production_traces(self):
        mailings = self.env['mailing.mailing']
        local = mailings.create({'subject': 'Local', 'layi_company_id': self.company.id})
        foreign = mailings.create({'subject': 'Other', 'layi_company_id': self.other_company.id})
        overview = self.executed('marketing.overview.read', {})['records']
        self.assertEqual(overview['draft_count'], 1)
        self.assertFalse(overview['days'])
        self.assertEqual(self.executed('marketing.overview.read', {'record': local.id})['records']['record']['subject'], 'Local')
        self.assertFalse(self.executed('marketing.overview.read', {'record': foreign.id})['records']['record'])
        for mailing in (local, foreign):
            mailing.write({'state': 'done', 'sent_date': '2026-12-01 12:00:00'})
            for status, test in [('sent', False), ('bounce', True)]:
                contact = self.contact(f'{mailing.subject}-{status}', mailing.layi_company_id)
                self.env['mailing.trace'].create({'model': 'mailing.contact', 'res_id': contact.id,
                                                  'mass_mailing_id': mailing.id, 'trace_status': status,
                                                  'is_test_trace': test})
        with patch('odoo.fields.Datetime.now', return_value=datetime(2026, 12, 2)):
            result = self.executed('marketing.overview.read', {})['records']
            self.assertEqual(result['days'], [('2026-12-01', 1, 0)])
            html = self.env['ir.ui.view']._render_template('layi_marketing_workspace.overview', {
                'overview': result, 'day': None, 'workspace': {
                    'page_title': 'Marketing', 'display_name': 'Marketing', 'company_name': self.company.name,
                },
            })
            self.assertIn('<meter', str(html))
            self.assertIn('day=2026-12-01', str(html))

    def test_direct_company_browse_and_exact_masking(self):
        included = self.contact('Company contact', self.company)
        record = self.contact('Unmapped company contact')
        other = self.contact('Other company', self.other_company)
        with self.assertRaises((AccessDenied, AccessError)):
            self.scoped('mailing.contact').search([])
        with self.assertRaises(AccessDenied):
            self.scoped('layi.marketing.document.receipt').search([])
        with self.subTest(scope='direct explicitly mapped company'):
            result = self.executed('marketing.contacts.read', {'limit': 25, 'offset': 0})
            self.assertEqual(result['records']['items'], [{'id': included.id, 'name': included.name, 'email': included.email}])
            self.assertNotIn(record.id, [item['id'] for item in result['records']['items']])
            self.assertNotIn(other.id, [item['id'] for item in result['records']['items']])
            scoped = self.scoped('mailing.contact').sudo().with_context(
                layi_marketing_company_id=self.company.id,
            )
            self.assertEqual(scoped.search([]).mapped('name'), [included.name])
            self.assertEqual(scoped.browse(included.id).read(['name']), [{'id': included.id, 'name': included.name}])
            with self.assertRaises((AccessError, MissingError)):
                scoped.browse(record.id).read(['name'])
            self.assertNotIn(record.email, str(result))
            self.assertNotIn(other.email, str(result))
            self.assertFalse(self.scoped('mailing.contact').env['layi.marketing.scope']._browser_context)
            self.assertTrue(self.env['layi.marketing.operations']._abstract)
            self.assertFalse(self.env['layi.marketing.scope']._auto)
        with self.assertRaises((AccessDenied, AccessError)):
            self.scoped('mailing.contact').search_count([])
        with self.assertRaises(AccessDenied, msg='Operator must not escape through another database binding'):
            self.scoped().with_context(layi_marketing_database_ref='unknown')._execute_browser('marketing.contacts.read', {})

    def test_campaign_read_masks_company_and_summarizes_actual_state(self):
        campaign = self.env['utm.campaign'].create({'title': 'Welcome campaign', 'layi_company_id': self.company.id})
        foreign = self.env['utm.campaign'].create({'title': 'Foreign campaign', 'layi_company_id': self.other_company.id})
        mailing = self.env['mailing.mailing'].create({
            'subject': 'Draft announcement', 'campaign_id': campaign.id,
            'layi_company_id': self.company.id, 'state': 'draft',
        })
        foreign_mailing = self.env['mailing.mailing'].create({
            'subject': 'Foreign mailing', 'campaign_id': foreign.id,
            'layi_company_id': self.other_company.id,
        })
        campaigns = self.executed('marketing.campaigns.read', {})['records']['items']
        self.assertEqual(campaigns, [{'id': campaign.id, 'name': campaign.title, 'mailing_count': 1}])
        mailings = self.executed('marketing.mailings.read', {'campaign_id': campaign.id})['records']
        self.assertEqual(mailings['items'][0]['id'], mailing.id)
        self.assertEqual(mailings['items'][0]['source_state'], 'draft')
        self.assertEqual(mailings['items'][0]['schedule']['type'], 'now')
        self.assertEqual(mailings['items'][0]['outcome']['scheduled'], 0)
        foreign_read = self.executed('marketing.mailings.read', {'id': foreign_mailing.id})['records']
        self.assertEqual(foreign_read['items'], [])
        with self.assertRaises((AccessError, AccessDenied), msg='No generic model/RPC search is granted'):
            self.scoped('mailing.mailing').browse(foreign_mailing.id).read(['subject'])
        self.assertFalse(self.executed('marketing.mailings.read', {'campaign_id': foreign.id})['records']['items'])

    def test_draft_create_is_atomic_and_never_schedules_or_sends(self):
        campaign = self.env['utm.campaign'].create({'title': 'Spring news', 'layi_company_id': self.company.id})
        result = self.executed('marketing.mailings.draft.create', {
            'subject': 'Spring draft', 'campaign_id': campaign.id, 'preview': 'Coming soon',
        })
        mailing = self.env['mailing.mailing'].browse(result['records']['id'])
        self.assertEqual((mailing.state, mailing.schedule_type, mailing.schedule_date, mailing.sent_date), ('draft', 'now', False, False))
        self.assertEqual((mailing.create_uid, mailing.layi_company_id), (self.user, self.company))
        self.assertFalse(mailing.schedule_date)
        with patch.object(type(self.env['mailing.mailing']), 'action_launch') as launch, patch.object(type(self.env['mailing.mailing']), 'action_schedule') as schedule, patch.object(type(self.env['mailing.mailing']), 'action_put_in_queue') as queue:
            self.executed('marketing.mailings.draft.create', {'subject': 'Second draft', 'campaign_id': campaign.id})
            self.assertFalse(launch.called or schedule.called or queue.called)

    def test_document_preparation_is_explicitly_finite(self):
        with self.assertRaises(AccessDenied):
            self.executed('marketing.mailings.draft.prepare_from_source', {})


    def test_native_state_and_test_trace_statistics_without_sending(self):
        from odoo import fields
        campaign = self.env['utm.campaign'].create({'title': 'Outcome campaign', 'layi_company_id': self.company.id})
        mailing = self.env['mailing.mailing'].create({
            'subject': 'Recorded native outcome', 'campaign_id': campaign.id,
            'layi_company_id': self.company.id, 'email_from': self.user.email_formatted,
            'state': 'in_queue', 'schedule_type': 'scheduled', 'schedule_date': fields.Datetime.now(),
        })
        included = self.contact('Outcome recipient', self.company)
        statuses = ('outgoing', 'sent', 'open', 'bounce', 'error')
        self.env['mailing.trace'].create([{
            'mass_mailing_id': mailing.id, 'model': 'mailing.contact', 'res_id': included.id,
            'email': f'outcome-{status}@example.test', 'trace_status': status,
            'is_test_trace': True, 'failure_type': 'unknown' if status in {'error', 'bounce'} else False,
            'sent_datetime': fields.Datetime.now() if status != 'outgoing' else False,
            'open_datetime': fields.Datetime.now() if status == 'open' else False,
        } for status in statuses])
        result = self.executed('marketing.mailings.read', {'id': mailing.id})['records']['items'][0]
        self.assertEqual(result['source_state'], 'in_queue')
        self.assertEqual(result['outcome']['scheduled'], 1)
        self.assertEqual(result['outcome']['expected'], 5)
        self.assertEqual(result['outcome']['sent'], 4)
        self.assertEqual(result['outcome']['delivered'], 2)
        self.assertEqual(result['outcome']['opened'], 1)
        self.assertEqual(result['outcome']['failed'], 2)
        mailing.invalidate_recordset()
        mailing.state = 'done'
        self.assertEqual(self.executed('marketing.mailings.read', {'id': mailing.id})['records']['items'][0]['source_state'], 'done')

    def test_unmapped_sales_public_admin_reseller_and_cross_company_denied(self):
        self.mapping.service_key = 'sales'
        with self.assertRaises(AccessDenied, msg='Ordinary RPC must not inherit a model grant'):
            self.scoped('mailing.contact').search([])
        with self.assertRaises(AccessDenied):
            self.executed('marketing.contacts.read', {})
        self.mapping.service_key = 'marketing'
        with self.assertRaises(AccessDenied):
            self.mapping.customer_project_id = 'a342c1d9-38d9-447d-a3b2-e97978814128'
        self.assertFalse(self.mapping.customer_project_id)
        with self.assertRaises((AccessDenied, AccessError)):
            self.scoped('mailing.contact').search([])
        with self.assertRaises(AccessDenied):
            self.env['layi.marketing.operations']._execute_machine({'contract_version': 'layi.odoo.command.v1', 'body': {}}, 'not-a-signature')

    def test_only_finite_plain_draft_payload_is_accepted(self):
        campaign = self.env['utm.campaign'].create({'title': 'Plain campaign', 'layi_company_id': self.company.id})
        cases = [
            {'subject': 'Bad fields', 'campaign_id': campaign.id, 'schedule_date': '2050-01-01'},
            {'subject': 'Wrong target', 'campaign_id': campaign.id, 'mailing_model_name': 'res.partner'},
            {'subject': '<image> not markup</image>', 'campaign_id': campaign.id, 'body_text': '<img src=x onerror=alert(1)>'},
            {'subject': 'No campaign', 'campaign_id': 2147483647},
            {'subject': 'Bad identity', 'campaign_id': campaign.id, 'id': 1},
        ]
        for body in cases:
            with self.subTest(body=body), self.assertRaises((UserError, AccessError)):
                self.executed('marketing.mailings.draft.create', body)
        nonoperating = self.env['layi.workspace.mapping'].create({
            'native_user_id': self.env['res.users'].create({
                'name': 'Browse only', 'login': 'browse-only-marketing',
                'company_id': self.company.id, 'company_ids': [Command.link(self.company.id)],
                'group_ids': [Command.set([
                    self.env.ref('base.group_user').id,
                    self.env.ref('layi_workspace_auth.group_layi_workspace_browse').id,
                    self.env.ref('layi_marketing_workspace.group_layi_marketing_operator').id,
                ])],
            }).id,
            'actor_user_id': 'browse-only-marketing', 'native_database_ref': DATABASE,
            'company_id': self.company.id, 'application_id': APPLICATION,
            'service_key': 'marketing', 'mapped_roles': ['browse'],
        })
        with self.assertRaises(AccessDenied):
            self.env['layi.marketing.operations'].with_user(nonoperating.native_user_id).with_context(layi_marketing_database_ref=DATABASE)._execute_browser('marketing.mailings.draft.create', {'subject': 'No write', 'campaign_id': campaign.id})

    def test_workspace_scope_cannot_be_rebound_to_another_actor_or_registry(self):
        self.assertTrue(self.env['layi.marketing.scope']._abstract)
        self.assertFalse(self.env['layi.marketing.operations']._auto)
        with self.assertRaises((AccessError, AccessDenied, UserError)):
            self.executed('marketing.leads.read', {'domain': []})

    def test_financial_effect_protection_infinite_states_and_source_chronology(self):
        self.assertEqual(dict(self.env['mailing.mailing']._fields['state'].selection), {
            'draft': 'Draft', 'in_queue': 'In Queue', 'sending': 'Sending', 'done': 'Sent',
        })
        self.assertTrue(hasattr(self.env['mailing.mailing'], '_process_mass_mailing_queue'))
        self.assertFalse(hasattr(self.env['layi.marketing.operations'], 'action_send'))
