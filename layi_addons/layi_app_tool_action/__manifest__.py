# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
{
    'name': 'Layi derived app tool actions',
    'version': '1.0',
    'category': 'Services/Layi',
    'summary': 'Read-only derivation of app_tool_action from Odoo declared metadata (ADR-027 Task 49 T0).',
    'author': 'Layi',
    'license': 'LGPL-3',
    # `base_automation` is required for `ir.actions.server` to exist; on Community
    # the base module only *declares* `ir.actions.server` when that bridge is
    # installed, so the reader must depend on it explicitly.
    'depends': ['base', 'base_automation'],
    'data': [],
    'application': False,
    'installable': True,
    'auto_install': False,
}
