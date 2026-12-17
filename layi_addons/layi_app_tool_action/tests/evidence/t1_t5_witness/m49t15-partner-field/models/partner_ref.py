# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
# DISPOSABLE PROOF FIXTURE (Task 49 T5, scratch — never committed).
"""The *only* thing this fixture does: declare a stored char field on
``res.partner`` so Odoo's installer (not the T0 reader) registers the metadata
row. No derivation, no reader, no monkey-patch.
"""
from odoo import fields, models


class ResPartner(models.Model):
    _inherit = 'res.partner'

    m49t5_partner_ref = fields.Char(
        string='M49T5 Partner Reference',
        help='Field added at reinstall to prove derived app_tool_action auto-extension.',
    )
