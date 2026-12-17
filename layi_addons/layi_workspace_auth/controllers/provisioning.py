# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
import hmac
import json

from odoo import http, _
from odoo.exceptions import AccessDenied
from odoo.http import request
from ..models.service_provisioner import operator_assertion


class LayiServiceProvisioningController(http.Controller):
    @http.route('/layi/internal/provisioning/operations', type='http', auth='none',
                methods=['POST'], csrf=False, save_session=False, readonly=False)
    def provision(self):
        request.session.can_save = False
        if request.httprequest.mimetype != 'application/json':
            raise AccessDenied(_('A bounded signed operator JSON command is required'))
        raw = request.httprequest.get_data(cache=True)
        if len(raw) > 16_384:
            raise AccessDenied(_('Native operator body must be bounded'))
        try:
            command = json.loads(raw)
        except (UnicodeDecodeError, ValueError) as error:
            raise AccessDenied(_('Invalid native operator JSON')) from error
        supplied = request.httprequest.headers.get('X-Layi-Workspace-Operator-Signature', '')
        data, marker, signature = supplied.rpartition('.')
        expected = operator_assertion(command)
        if not marker or not hmac.compare_digest(data.encode(), raw) or not hmac.compare_digest(signature, expected.rsplit('.', 1)[-1]):
            raise AccessDenied(_('Native operator signature is untrusted'))
        result = request.env(user=1, su=True)['layi.workspace.native.pilot'].execute(command)
        return request.make_json_response(result, headers={'Cache-Control': 'no-store'})
