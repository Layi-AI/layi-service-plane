# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later

from odoo import http, _
from odoo.exceptions import AccessDenied
from odoo.http import request
from ..models.service_provisioner import verify_operator_command


class LayiServiceProvisioningController(http.Controller):
    @http.route('/layi/internal/provisioning/operations', type='http', auth='none',
                methods=['POST'], csrf=False, save_session=False, readonly=False)
    def provision(self):
        request.session.can_save = False
        if request.httprequest.mimetype != 'application/json':
            raise AccessDenied(_('A bounded signed operator JSON command is required'))
        raw = request.httprequest.get_data(cache=True)
        supplied = request.httprequest.headers.get("X-Layi-Workspace-Operator-Signature", "")
        command = verify_operator_command(raw, supplied)
        result = request.env(user=1, su=True)["layi.workspace.native.pilot"]._execute(command)
        return request.make_json_response(result, headers={'Cache-Control': 'no-store'})
