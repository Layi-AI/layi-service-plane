# SPDX-License-Identifier: LGPL-3.0-or-later
import json
from odoo.tests import HttpCase
from .common import MarketingFixture


class TestMarketingNativeHttp(MarketingFixture, HttpCase):
    def setUp(self):
        super().setUp()
        self.authenticate(self.user.login, self.user.password)
        self.campaign = self.env['utm.campaign'].create({'title': 'Curated HTTP campaign', 'layi_company_id': self.company.id})

    def test_page_and_csrf_draft_post(self):
        response = self.url_open('/layi/marketing')
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn('Layi — Marketing', response.text)
        self.assertIn('Curated HTTP campaign', response.text)
        # Derive the anti-CSRF field from the actual rendered trusted form.
        import re
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', response.text).group(1)
        denied = self.url_open('/layi/marketing/mailings/draft', data={
            'subject': 'Denied CSRF draft', 'campaign_id': str(self.campaign.id),
        })
        self.assertEqual(denied.status_code, 400)
        accepted = self.url_open('/layi/marketing/mailings/draft', data={
            'subject': 'Actual HTTP draft', 'campaign_id': str(self.campaign.id),
            'preview': 'A plain preview', 'body_text': 'Customer draft body', 'csrf_token': csrf,
        }, headers={'Referer': 'http://localhost:8069/layi/marketing'})
        self.assertEqual(accepted.status_code, 200, accepted.text)
        self.assertIn('/layi/marketing/campaigns/', accepted.url)
        mailing = self.env['mailing.mailing'].search([('subject', '=', 'Actual HTTP draft')])
        self.assertEqual(len(mailing), 1)
        self.assertEqual((mailing.state, mailing.schedule_date, mailing.layi_company_id), ('draft', False, self.company))

    def test_password_session_has_no_record_interaction(self):
        url = '/layi/marketing/campaigns/%s' % self.campaign.id
        page = self.url_open(url)
        self.assertNotIn('name="revision"', page.text)
        csrf = self.url_open('/layi/marketing').text.split('name="csrf_token" value="')[1].split('"')[0]
        response = self.url_open(url + '/activity', data={
            'csrf_token': csrf, 'intent': 'ask', 'revision': '0' * 64, 'body': 'Review',
        })
        self.assertEqual(response.status_code, 403)

    def test_api_is_finite_not_generic_model_access(self):
        response = self.url_open('/layi/v1/marketing/shipping', data=json.dumps({'operation': 'mass_mailing.action_send', 'body': {}}), headers={'Content-Type': 'application/json', 'X-CSRF-Token': self.url_open('/layi/marketing').text.split('name="csrf_token" value="')[1].split('"')[0]})
        self.assertEqual(response.status_code, 404)
        response = self.url_open('/layi/v1/marketing/operations', data=json.dumps({'operation': 'mass_mailing.action_send', 'body': {}}), headers={'Content-Type': 'application/json', 'X-CSRF-Token': self.url_open('/layi/marketing').text.split('name="csrf_token" value="')[1].split('"')[0]})
        self.assertEqual(response.status_code, 422, response.text)
        response = self.url_open('/layi/v1/marketing/operations', data=json.dumps({'operation': 'marketing.contacts.read', 'body': {'id': None}}), headers={'Content-Type': 'application/json', 'X-CSRF-Token': self.url_open('/layi/marketing').text.split('name="csrf_token" value="')[1].split('"')[0]})
        self.assertEqual(response.status_code, 200, response.text)
