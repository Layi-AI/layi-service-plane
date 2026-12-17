# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
# DISPOSABLE PROOF FIXTURE (Task 49 T5, scratch — never committed).
#
# A metadata-only module: it declares NO relationship to the derivation and NO
# reader logic. It exists purely so Odoo's OWN installer adds one ordinary
# `ir.model.fields` row (via the standard `IrModelFields.create` from
# `_auto_init`) for `res.partner`, then installs. It is the honest mechanism for
# "a field added to a module on reinstall" — the field arrives through Odoo's
# normal metadata/manifest install, not by patching the T0 reader.
{
    'name': 'T5 metadata-only partner field fixture',
    'version': '1.0',
    'category': 'Services/Layi',
    'summary': 'Adds res.partner.m49t5_partner_ref (char) through Odoo metadata only.',
    'author': 'Layi',
    'license': 'LGPL-3',
    'depends': ['base'],
    'data': [],
    'application': False,
    'installable': True,
    'auto_install': False,
}
