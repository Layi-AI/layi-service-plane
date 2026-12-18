# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later

import secrets
from lxml import html

from odoo.http import request, route
from odoo.http.stream import Stream
from odoo.tools.translate import _

from odoo.addons.web.controllers.binary import Binary
from odoo.addons.web.controllers.database import Database
from odoo.addons.web.controllers.home import Home
from odoo.addons.web.controllers.utils import is_user_internal
from odoo.addons.web.controllers.webmanifest import WebManifest


from ..models.http import BrandFacade

DATABASE_SHELL = '''<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title t-out="brand['page_title']">Layi</title><link rel="icon" t-att-href="brand['icon_url']"/>
<t t-out="resources"/><link rel="stylesheet" href="/layi_workspace_brand/static/src/scss/brand_public.css"/></head>
<body class="container py-5"><main style="max-width:56rem;margin:auto"><div class="text-center mb-4"><img t-att-src="brand['logo_url']" t-att-alt="brand['display_name']" style="max-height:80px;max-width:100%;height:auto"/>
<h1 t-out="brand['display_name']" class="h4">Layi</h1></div><t t-out="content"/></main></body></html>'''


def current_brand():
    return request.env['layi.workspace.brand'].public() if request and request.db else BrandFacade.standalone()


class LayiBrandBinary(Binary):
    @route()
    def company_logo(self, dbname=None, **kw):
        # Company/query identifiers cannot select a brand in a shared database.
        brand = current_brand()
        if not request or not request.db:
            return super().company_logo(dbname=dbname, **kw)
        response = request.env['layi.workspace.brand'].asset('logo', brand['logo_version'])
        if response is None:
            raise request.not_found()
        data, mimetype = response
        stream = Stream(type='data', data=data, mimetype=mimetype, etag=brand['logo_version'], download_name='workspace-logo.png', public=True)
        return stream.get_response(max_age=86400, content_security_policy="default-src 'none'; sandbox")


class LayiBrandHome(Home):
    @route()
    def index(self, s_action=None, db=None, **kw):
        """Land the customer on the Layi app path, not Odoo's `/odoo`.

        Odoo's stock root redirects to `/odoo`, which puts the vendor name in
        the address bar and in every bookmarked URL. The customer-facing
        application path is `/app` (an alias of Odoo's web client), so an
        anonymous root visit goes to the Layi login with a Layi redirect target.
        """
        if request.db and request.session.uid and not is_user_internal(request.session.uid):
            return request.redirect_query('/web/login_successful', query=request.params)
        return request.redirect_query('/app', query=request.params)

    @route(['/app', '/app/<path:subpath>'], type='http', auth='none', readonly=False)
    def app_client(self, s_action=None, subpath=None, **kw):
        """Serve the web client under the Layi `/app` path.

        This is the customer-visible alias of Odoo's `/odoo`-namespaced web
        client: the address bar stays on `/app/...` while the same native client
        (and its native routes/assets) loads behind it. It introduces no new
        authority — the session, database selection and ACL checks are Odoo's.
        """
        return super().web_client(s_action=s_action, **kw)

    @route()
    def web_client(self, s_action=None, **kw):
        # The stock client is reachable at `/odoo` (and `/web`, `/scoped_app`).
        # A customer must never see the vendor name in the address bar, so a
        # direct `/odoo...` visit is bounced to the `/app` alias before the
        # client renders; the redirected request then serves normally.
        #
        # `request.httprequest.path` is the inbound path; only the `/odoo`
        # namespace is rewritten, so `/web` (API/marketing assets) is untouched.
        path = request.httprequest.path or ""
        if path == "/odoo" or path.startswith("/odoo/"):
            target = "/app" + path[len("/odoo"):]
            query = request.httprequest.query_string
            if query:
                target = f"{target}?{query.decode()}"
            return request.redirect(target, code=303)
        response = super().web_client(s_action=s_action, **kw)
        if isinstance(getattr(response, 'template', None), str) and response.template == 'web.webclient_bootstrap':
            response.qcontext['title'] = current_brand()['page_title']
            response.flatten()
        return response

    @route()
    def web_login(self, redirect=None, **kw):
        # Keep the customer on the Layi app path. Odoo's default post-login
        # destination is `/odoo`; translate any `/odoo`-rooted redirect target
        # (bare, with a subpath, or with a query) to its `/app` alias so the
        # vendor name never reaches the login URL or the post-login URL.
        if isinstance(redirect, str) and (redirect == "/odoo" or redirect.startswith("/odoo/") or redirect.startswith("/odoo?")):
            redirect = "/app" + redirect[len("/odoo"):]
        response = super().web_login(redirect=redirect, **kw)
        # Avoid upstream's generic employee screen diagnostic in public login;
        # retain whether access was rejected and keep credentials/session native.
        values = response.qcontext if response is not None else {}
        if values.get('error') == 'Only employees can access this database. Please contact the administrator.':
            values['error'] = current_brand()['support_message']
        return response


class LayiBrandDatabase(Database):
    @route()
    def selector(self, **kw):
        return self._database_page(super().selector(**kw))

    @route()
    def manager(self, **kw):
        return self._database_page(super().manager(**kw))

    def _database_page(self, upstream_response):
        # Flatten before supervisor's database closure; never request a model
        # after obtaining the generic response unless the DB is still active.
        if getattr(upstream_response, 'is_qweb', False):
            upstream_response.flatten()
        source = html.fromstring(upstream_response.get_data(as_text=True))
        # The base controller closes request.env before returning. Never read
        # the DB here: the fixed server display and bundled asset remain safe.
        brand = BrandFacade.standalone()
        nonce = secrets.token_urlsafe(24)
        body = html.fromstring(DATABASE_SHELL)
        content = body.xpath('//t[@t-out="content"]')[0]
        content.tag = 'div'
        content.attrib.pop('t-out')
        for child in source.xpath('//body/*'):
            _replace_and_translate(child, brand)
            content.append(child)
        resources = body.xpath('//t[@t-out="resources"]')[0]
        resources.tag = 'div'
        resources.attrib.pop('t-out')
        for resource in source.xpath('//head/link[@rel="stylesheet"] | //head/script | //head/style'):
            resources.append(resource)
        rendered = html.tostring(body, encoding='unicode')
        html_document = html.document_fromstring(rendered)
        for node in html_document.xpath('//script'):
            node.set('nonce', nonce)
        # Replace upstream promotion and external-site hints without changing
        # server connection/IAP state or removing upstream license source files.
        for node in html_document.xpath('//a[contains(@href,"odoo.com")]'):
            node.getparent().remove(node)
        return request.make_response(html.tostring(html_document, encoding='unicode'), {
            'Content-Security-Policy': f"default-src 'self'; script-src 'nonce-{nonce}'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
            'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'no-store',
        })


def _replace_and_translate(node, brand):
    """Translate database QWeb fragments; not traceback/log rebranding."""
    for img in node.xpath('.//img'):
        img.set('src', brand['logo_url'])
        img.set('alt', brand['display_name'])
    for element in node.iter():
        if not isinstance(element.tag, str):
            continue
        text_value = element.text
        if text_value and 'Odoo' in text_value:
            element.text = _(text_value).replace('Odoo', brand['display_name'])
        # Upstream links are not brand selectors: remove upstream commercial
        # destination/navigation assets while preserving local DB operations.
        for anchor in node.xpath('.//a[contains(@href,"odoo.com")]'):
            anchor.set('href', '#')
            anchor.attrib.pop('target', None)
        for key, value in element.attrib.items():
            if 'odoo' in value.lower() and key not in ('href', 'data-target', 'data-bs-target'):
                element.attrib[key] = brand['display_name']


class LayiBrandManifest(WebManifest):
    def _get_webmanifest(self):
        manifest = super()._get_webmanifest()
        brand = request.env['layi.workspace.brand'].public()
        manifest.update({
            'name': brand['display_name'],
            'short_name': brand.get('short_name') or brand['display_name'],
            'icons': [{'src': brand['icon_url'], 'sizes': 'any', 'type': brand['icon_mimetype']}],
        })
        return manifest

    def _icon_path(self):
        # The shipped PNG is this addon's artwork, not a modified upstream file.
        return 'layi_workspace_brand/static/img/layi-icon-192x192.png'
