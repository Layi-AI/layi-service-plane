# SPDX-License-Identifier: LGPL-3.0-or-later
import os
import time

from odoo.http import request
from odoo.addons.layi_marketing_workspace.controllers.workspace import LayiMarketingWorkspaceController

from .destination import resolve


class MarketingAdsController(LayiMarketingWorkspaceController):
    def _identity(self, mapping):
        identity = super()._identity(mapping)
        # Parent _scope verifies current person, grants and exact mapping whenever
        # this native session marker is present. Ordinary Odoo login isn't enough.
        context = request.session.context
        if (context.get('layi_native_mapping_id') == mapping.id and mapping.service_key == 'marketing'
                and not mapping.customer_project_id):
            identity['ads_url'] = resolve(os.environ.get('LAYI_MARKETING_ADS'), {
                'database': mapping.native_database_ref,
                'company': mapping.company_id.layi_company_uuid,
                'application': mapping.application_id,
                'binding': context.get('layi_binding_id'),
            }, time.time())
        return identity
