# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later

import hashlib
import hmac
from odoo import api, models
from odoo.exceptions import ValidationError

from .config import DEFAULT_ERROR, DEFAULT_PATHS, DEFAULT_SUPPORT, DIGEST_RE, PREFIX, text


class LayiWorkspaceBrand(models.AbstractModel):
    _name = 'layi.workspace.brand'
    _description = 'Fixed public presentation projection without customer identity'

    @api.model
    def _parameter(self, key):
        # Fixed, deliberately non-private presentation parameters only. Never
        # request-selected users, arbitrary parameters, or generic ORM elevation.
        return self.env['ir.config_parameter'].sudo().get_str(PREFIX + key, '')

    def public(self):
        model = self.env['layi.workspace.brand.config'].with_context(layi_brand_source_company_id=None).sudo().search([], limit=1)
        name, short, support = 'Layi', 'Layi', DEFAULT_SUPPORT
        if model:
            name, short, support = model.name, model.short_name, model.support_message
        safe = {
            'display_name': name if text(name, 80, branded=True) else 'Layi',
            'short_name': short if text(short, 32, branded=True) else '',
            'support_message': support if text(support, 160) else DEFAULT_SUPPORT,
            'error_message': DEFAULT_ERROR,
            'success_message': 'Signed in',
        }
        safe['page_title'] = safe['display_name']
        for kind in ('logo', 'icon'):
            digest = self._parameter(kind)
            mime = self._parameter(kind + '_mimetype')
            if not isinstance(digest, str) or DIGEST_RE.fullmatch(digest) is None:
                raw, mime = self._read_static(DEFAULT_PATHS[kind])
                digest = hashlib.sha256(raw).hexdigest()
            safe[kind + '_version'] = digest
            safe[kind + '_url'] = f'/layi_workspace_brand/asset/{kind}/{digest}'
            safe[kind + '_mimetype'] = mime if mime in ('image/png', 'image/svg+xml') else 'image/svg+xml'
        return safe

    def _read_static(self, path):
        from odoo.tools.misc import file_path
        with open(file_path(path, filter_ext=('.svg', '.png')), 'rb') as file:
            return self.env['layi.workspace.brand.config'].validate_image(file.read(), 'image/svg+xml' if path.endswith('.svg') else 'image/png')

    def asset(self, kind, digest):
        if kind not in DEFAULT_PATHS or not isinstance(digest, str) or DIGEST_RE.fullmatch(digest) is None:
            return None
        config = self.env['ir.config_parameter'].sudo()
        configured = config.get_str(PREFIX + kind)
        if not configured:
            raw, mime = self._read_static(DEFAULT_PATHS[kind])
            return (raw, mime) if hmac.compare_digest(hashlib.sha256(raw).hexdigest(), digest) else None
        if not hmac.compare_digest(configured, digest):
            return None
        brand = self.env['layi.workspace.brand.config'].sudo().search([], limit=1)
        if not brand:
            return None
        attachment = self.env['ir.attachment'].sudo().search([
            ('res_model', '=', 'layi.workspace.brand.config'), ('res_id', '=', brand.id),
            ('res_field', '=', False), ('type', '=', 'binary'), ('public', '=', False),
            ('name', '=', f'layi_brand_asset_{kind}_{digest[:16]}{".svg" if config.get_str(PREFIX + kind + "_mimetype") == "image/svg+xml" else ".png"}'),
            # Mime is separately fixed by the active configuration, below.
            # Odoo's native attachment sanitization may persist XML as text/plain.
        ], limit=1)
        if not attachment:
            return None
        # Fixed ID from the singleton global config, never a client request.
        try:
            raw, mime = self.env['layi.workspace.brand.config'].validate_image(
                attachment.raw, config.get_str(PREFIX + kind + '_mimetype') or attachment.mimetype,
            )
        except (ValidationError, ValueError):
            return None
        if not hmac.compare_digest(hashlib.sha256(raw).hexdigest(), digest):
            return None
        return raw, mime
