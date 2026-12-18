# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later

from odoo.tests import HttpCase, tagged


@tagged('at_install', 'layi_workspace_brand')
class TestWorkspaceBrandRendering(HttpCase):
    def test_default_login_and_favicon_are_not_upstream_fallbacks(self):
        response = self.url_open('/web/login?error=access&unsupported_reseller_id=2')
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('odoo.com', response.text)
        self.assertNotIn('/web/static/img/favicon.ico', response.text)
        self.assertNotIn('/web/binary/company_logo', response.text)
        brand = self.env['layi.workspace.brand'].public()
        self.assertIn(brand['display_name'], response.text)
        self.assertIn(brand['icon_url'], response.text)
        icon = self.url_open(brand['icon_url'] + '?db=ignored')
        self.assertEqual(icon.status_code, 404)
        self.assertEqual(self.url_open(brand['icon_url']).status_code, 200)
        self.assertEqual(self.url_open(brand['icon_url']).headers['Content-Security-Policy'], "default-src 'none'; sandbox; style-src 'unsafe-inline'")

    def test_root_lands_on_the_layi_app_path_not_odoo(self):
        # A customer must never see the vendor name in the address bar.
        response = self.url_open('/', allow_redirects=False)
        self.assertIn(response.status_code, (301, 302, 303))
        self.assertTrue(response.headers['Location'].startswith('/app'))

    def test_odoo_paths_redirect_to_the_layi_app_alias(self):
        # A direct `/odoo` visit (or a bookmarked `/odoo/<sub>`) must never keep
        # the vendor name in the address bar; it bounces to `/app`.
        root = self.url_open('/odoo', allow_redirects=False)
        self.assertIn(root.status_code, (301, 302, 303))
        self.assertEqual(root.headers['Location'], '/app')
        sub = self.url_open('/odoo/crm', allow_redirects=False)
        self.assertIn(sub.status_code, (301, 302, 303))
        self.assertEqual(sub.headers['Location'], '/app/crm')

    def test_app_path_serves_the_branded_web_client(self):
        self.authenticate('admin', 'admin')
        response = self.url_open('/app')
        self.assertEqual(response.status_code, 200)
        self.assertIn(self.env['layi.workspace.brand'].public()['display_name'], response.text)
        self.assertNotIn('/web/static/img/favicon.ico', response.text)

    def test_login_redirect_target_is_translated_off_odoo(self):
        # Odoo's default post-login destination is `/odoo`; it must become `/app`.
        response = self.url_open('/web/login?redirect=%2Fodoo%2Fcrm', allow_redirects=False)
        self.assertIn(response.status_code, (200, 303))
        self.assertNotIn('/odoo', response.headers.get('Location', ''))

    def test_frontend_session_has_runtime_pwa_name(self):
        response = self.url_open('/web/login')
        self.assertEqual(response.status_code, 200)
        self.assertIn('"web.web_app_name": "Layi"', response.text)
        self.assertIn('"layi_workspace_brand"', response.text)
        self.assertIn('"display_name": "Layi"', response.text)

    def test_web_manifest_and_authenticated_chrome_use_database_brand(self):
        data = self.url_open('/web/manifest.webmanifest').json()
        self.assertNotIn('Odoo', data['name'])
        self.assertNotIn('/web/static/img/odoo-icon-', str(data['icons']))
        self.authenticate('admin', 'admin')
        response = self.url_open('/odoo')
        self.assertIn(self.env['layi.workspace.brand'].public()['display_name'], response.text)
        self.assertIn(self.env['layi.workspace.brand'].public()['icon_url'], response.text)
        self.assertNotIn('/web/static/img/favicon.ico', response.text)

    def test_public_error_has_message_not_traceback(self):
        response = self.url_open('/layi_workspace_brand/error?x=1')
        self.assertEqual(response.status_code, 404)
        self.assertNotIn('Traceback', response.text)
        self.assertNotIn('Odoo logo', response.text)
        response = self.url_open('/layi_workspace_brand/error')
        self.assertEqual(response.status_code, 503)
        self.assertIn('workspace', response.text)
        self.assertNotIn('stack', response.text)
        self.assertNotIn('<script', response.text)
        self.assertIn("default-src 'none'", response.headers['Content-Security-Policy'])

    def test_management_page_replaces_labels_and_uses_matching_nonce(self):
        response = self.url_open('/web/database/manager')
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('img src="/web/static/img/logo2.png"', response.text)
        self.assertNotIn('odoo.com/privacy', response.text)
        import re
        nonces = set(re.findall(r'<script[^>]*\bnonce="([^"]+)"', response.text))
        self.assertEqual(len(nonces), 1)
        nonce = nonces.pop()
        self.assertIn(f"script-src 'nonce-{nonce}'", response.headers['Content-Security-Policy'])
        self.assertNotIn('script-src *', response.headers['Content-Security-Policy'])
        self.assertIn('Layi', response.text)
        self.assertNotIn('href="https://www.odoo.com', response.text)
        self.assertNotIn('your Odoo database manager', response.text)
        self.assertNotIn('Need to know if this database was moved or copied', response.text)

    def test_login_successful_page_branding_with_internal_caller(self):
        response = self.url_open('/web/login_successful')
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('Powered by <span>Odoo</span>', response.text)
        self.assertIn('Layi', response.text)
        self.assertNotIn('/web/static/img/logo.png', response.text)

    def test_inherited_layout_error_gets_public_error_not_unbound_brand(self):
        response = self.url_open('/layi_workspace_brand/does-not-exist')
        self.assertEqual(response.status_code, 404)
        self.assertNotIn('Traceback (most recent call last)', response.text)
        self.assertIn('Layi', response.text)
        self.assertNotIn('/web/static/img/odoo-icon.svg', response.text)
