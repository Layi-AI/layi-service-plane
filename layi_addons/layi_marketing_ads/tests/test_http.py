import json
import time
from unittest.mock import patch
from uuid import uuid4

from odoo.addons.layi_workspace_auth.tests import test_browser_session as browser


class TestAdsSession(browser.TestNativeDirectSession):
    def test_ads_requires_current_authority_and_config(self):
        self.assertEqual(self.call().status_code, 303)
        customer = str(uuid4())
        config = dict(company=browser.COMPANY, application=self.application, database=self.database_ref,
                      binding=self.binding, origin='https://agency.example.test', customer=customer,
                      verified=True, evidence=str(uuid4()), expires=int(time.time()) + 600)
        with patch.dict('os.environ', LAYI_MARKETING_ADS=''):
            response = self.url_open('/layi/marketing', allow_redirects=False)
            self.assertIn('Ads unavailable', response.text)
            self.assertNotIn('/portal/advertising', response.text)
        from datetime import datetime, timezone
        projection = dict(workspaceOrigin='https://work.example.test', issuePrefix='SPA', goals=[],
                          budgetMonthlyCents=25000, spentMonthlyCents=100, interactions=[],
                          asOf=datetime.now(timezone.utc).isoformat())
        with patch.dict('os.environ', LAYI_MARKETING_ADS=json.dumps(config)), patch(
                'odoo.addons.layi_workspace_auth.authority.workbench_context', return_value=projection) as read:
            response = self.url_open('/layi/marketing?page=overview', allow_redirects=False)
            read.assert_called_once()
            self.assertEqual(read.call_args.args[0]['bindingId'], self.binding)
            self.assertIn('https://work.example.test/SPA/company/knowledge', response.text)
            self.assertIn('id="layi-dashboard"', response.text)
            self.assertIn('id="layi-manager"', response.text)
            for widget in ['goals', 'knowledge', 'budget', 'activity', 'delivery', 'drafts']:
                self.assertIn(f'data-widget="{widget}"', response.text)
            self.assertNotIn('data-widget="pipeline"', response.text)
            self.assertEqual(response.status_code, 200)
            url = f'https://agency.example.test/portal/advertising?customer={customer}'
            self.assertIn(f'href="{url}"', response.text)
            self.assertIn(f'href="{url}#campaign-planning"', response.text)
            self.assertNotIn(config['evidence'], response.text)
            self.assertIn('no-store', response.headers['Cache-Control'])
            self.member_active = False
            denied = self.url_open('/layi/marketing', allow_redirects=False)
            self.assertNotEqual(denied.status_code, 200)
            self.assertNotIn(customer, denied.text)
