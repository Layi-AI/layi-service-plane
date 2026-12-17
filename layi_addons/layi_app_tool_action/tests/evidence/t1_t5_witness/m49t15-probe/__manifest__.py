# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
# DISPOSABLE PROOF FIXTURE (Task 49 T1, scratch — never committed).
#
# Two honest proofs that need *no* change to the T0 reader:
#   * T1 — a declared `type="object"` button on `crm.lead` (three apps must then
#     each show a declared verb read from real metadata).
#   * T5 — a witness abstract model that drives the *committed* reader through a
#     before/after module upgrade (the field arrives via the metadata-only
#     fixture above, not via any reader change).
#
# It depends on the T0 addon (`layi_app_tool_action`) and installs the two
# app-owning modules the ADR names so `apps()` resolves `sale`/`calendar`/`crm`.
{
    'name': 'T1/T5 app_tool_action witness probe fixture',
    'version': '1.0',
    'category': 'Services/Layi',
    'summary': 'Declared crm.lead button + T1/T5 witness over the committed derivation.',
    'author': 'Layi',
    'license': 'LGPL-3',
    # `crm` is a dependency so its button views are installable and so
    # `_declared_apps` classifies `crm.lead` as owned by the `crm` app.
    'depends': ['base', 'crm', 'layi_app_tool_action'],
    'data': ['views/crm_lead_button.xml'],
    'application': False,
    'installable': True,
    'auto_install': False,
}
