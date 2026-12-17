# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later

from odoo import http
from odoo.http import request
from odoo.http.stream import Stream


class LayiBrandAssets(http.Controller):
    @http.route('/favicon.ico', type='http', auth='public', methods=['GET'], readonly=True, sitemap=False)
    def favicon(self, **kw):
        if kw:
            raise request.not_found()
        return self.brand_favicon()

    @http.route('/layi_workspace_brand/asset/<string:kind>/<string:digest>', type='http', auth='public', methods=['GET'], readonly=True, sitemap=False)
    def brand_asset(self, kind, digest, **kw):
        if kw:
            raise request.not_found()
        asset = request.env['layi.workspace.brand'].asset(kind, digest)
        if asset is None:
            raise request.not_found()
        data, mimetype = asset
        stream = Stream(
            type='data', data=data, mimetype=mimetype, etag=digest,
            download_name=f'brand-{kind}.{"svg" if mimetype.endswith("svg+xml") else "png"}',
            public=True,
        )
        return stream.get_response(
            max_age=31536000, immutable=True,
            content_security_policy="default-src 'none'; sandbox; style-src 'unsafe-inline'",
        )

    @http.route('/layi_workspace_brand/favicon.ico', type='http', auth='public', methods=['GET'], readonly=True, sitemap=False)
    def brand_favicon(self, **kw):
        if kw:
            raise request.not_found()
        brand = request.env['layi.workspace.brand'].public()
        return request.redirect(brand['icon_url'], code=302)

    @http.route('/layi_workspace_brand/error', type='http', auth='public', methods=['GET'], readonly=True, sitemap=False)
    def public_error(self, **kw):
        if kw:
            raise request.not_found()
        return request.make_response(request.env['ir.ui.view']._render_template(
            'layi_workspace_brand.public_error', {
                'brand': request.env['layi.workspace.brand'].public(), 'incident_id': None,
            }
        ), {
            'Cache-Control': 'no-store',
            'X-Content-Type-Options': 'nosniff',
            'Content-Security-Policy': "default-src 'none'; img-src 'self'; style-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
        }, status=503)
