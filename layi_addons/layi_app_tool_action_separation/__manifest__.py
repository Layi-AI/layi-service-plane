# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
{
    'name': 'Layi authored-vs-derived app_tool_action separation',
    'version': '1.0',
    'category': 'Services/Layi',
    'summary': 'T3/T4 proofs over the derived app_tool_action set (ADR-027 Task 49).',
    'author': 'Layi',
    'license': 'LGPL-3',
    # Extends the T0 derivation model (`layi.app.tool.action`). It owns no
    # derivation, registry, receipt model or tool system of its own — only the
    # authored-vs-derived classification and the fence / fail-closed / no-
    # passthrough proofs ADR-027 §7 (acceptance 3/6/7/8) requires.
    'depends': ['base', 'layi_app_tool_action'],
    'data': [],
    'application': False,
    'installable': True,
    'auto_install': False,
}
