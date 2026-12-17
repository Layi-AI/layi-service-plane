# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
# DISPOSABLE PROOF FIXTURE (Task 49 T1, scratch — never committed).
"""Minimal `crm.lead` method so the declared `type="object"` button in
``views/crm_lead_button.xml`` passes Odoo's view validator. It is *not* wire
logic and never runs during the probe: the T0 reader only reads the button
*definition* from the view arch, so the button must merely be a valid action.
"""
from odoo import models


class CrmLead(models.Model):
    _inherit = 'crm.lead'

    def m49t15_declared_button(self):
        return True
