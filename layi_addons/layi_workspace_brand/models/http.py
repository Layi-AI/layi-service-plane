# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later

import uuid
from werkzeug.exceptions import HTTPException

import logging

from odoo import models
from odoo.tools import config

from odoo.http import request

_logger = logging.getLogger(__name__)


def public_brand():
    if request and request.db:
        return request.env['layi.workspace.brand'].public()
    return BrandFacade.standalone()


class BrandFacade:
    """Non-ORM rendering facade for database-free database-management views."""
    @classmethod
    def standalone(cls):
        from .config import DEFAULT_ERROR, DEFAULT_SUPPORT, text

        name = config.get('layi_workspace_brand.display_name', 'Layi')
        support = config.get('layi_workspace_brand.support_message', DEFAULT_SUPPORT)
        name = name if text(name, 80, branded=True) else 'Layi'
        return {
            'display_name': name, 'short_name': name, 'page_title': name,
            'support_message': support if text(support, 160) else DEFAULT_SUPPORT,
            'error_message': DEFAULT_ERROR, 'success_message': 'Signed in',
            'logo_url': '/layi_workspace_brand/static/img/logo.svg',
            'icon_url': '/layi_workspace_brand/static/img/favicon.svg',
            'logo_mimetype': 'image/svg+xml', 'icon_mimetype': 'image/svg+xml',
        }


class BrandQweb(models.AbstractModel):
    _inherit = 'ir.qweb'

    def _prepare_environment(self, values):
        if self.env.uid is not None:
            brand = self.env['layi.workspace.brand'].public()
            values.setdefault('layi_brand', brand)
            values.setdefault('brand', brand)
        return super()._prepare_environment(values)


class BrandIrHttp(models.AbstractModel):
    _inherit = 'ir.http'

    def session_info(self):
        info = super().session_info()
        info['layi_workspace_brand'] = self._brand_for_client_web()
        info['web.web_app_name'] = info['layi_workspace_brand']['display_name']
        return info

    def get_frontend_session_info(self):
        info = super().get_frontend_session_info()
        info['layi_workspace_brand'] = self._brand_for_client_web()
        info['web.web_app_name'] = info['layi_workspace_brand']['display_name']
        return info

    def _brand_for_client_web(self):
        brand = self.env['layi.workspace.brand'].public()
        # Fixed projection only; no project, DB or operator authority fields.
        return {key: brand[key] for key in ('display_name', 'short_name', 'page_title', 'icon_url', 'icon_mimetype', 'logo_url')}

    def webclient_rendering_context(self):
        context = super().webclient_rendering_context()
        brand = self.env['layi.workspace.brand'].public()
        context.update(layi_brand=brand, title=brand['page_title'])
        return context

    @classmethod
    def _handle_error(cls, exception):
        response = super()._handle_error(exception)
        if response is None or not isinstance(exception, HTTPException):
            return response
        if hasattr(response, 'response') and response.response is not None:
            response = response.response
        if isinstance(exception, HTTPException) and not cls._consumer_error(response):
            return response
        incident_id = uuid.uuid4().hex
        # Native logging remains operator-only and unmodified: exception name,
        # traceback and upstream module attribution are important diagnostics.
        _logger.info('Layi public HTTP error incident %s; original error logged separately.', incident_id)
        return request.make_response(request.env['ir.ui.view']._render_template('layi_workspace_brand.public_error', {
            'brand': request.env['layi.workspace.brand'].public(), 'incident_id': incident_id,
        }), headers=cls._error_headers(), status=response.status_code if hasattr(response, 'status_code') else getattr(exception, 'code', 500))

    @classmethod
    def _consumer_error(cls, response):
        if getattr(response, 'mimetype', 'text/html') != 'text/html' or getattr(response, 'template', None):
            return False
        return not bool(request.session.debug)

    @classmethod
    def _error_headers(cls):
        return {
            'Cache-Control': 'no-store',
            'X-Content-Type-Options': 'nosniff',
            'Content-Security-Policy': "default-src 'none'; img-src 'self'; style-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
        }
