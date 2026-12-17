# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later


def post_init_hook(env):
    from odoo.tools import BinaryBytes, file_path
    from .models.config import DEFAULT_PATHS

    env['ir.config_parameter'].set_str('web.web_app_name', 'Layi')
    # Keep the source/config name reserved for operators, not a literal
    # upstream product name in customer-facing company logos.
    company = env['res.company'].sudo().search([('layi_company_uuid', '=', False)])
    with open(file_path(DEFAULT_PATHS['logo'], filter_ext=('.svg', '.png')), 'rb') as logo:
        company.logo = BinaryBytes(logo.read())
