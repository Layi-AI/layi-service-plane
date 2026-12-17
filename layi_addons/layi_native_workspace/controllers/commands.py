# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
from odoo import http
from odoo.exceptions import AccessDenied
from odoo.http import request


class LayiNativeWorkspaceController(http.Controller):
    @http.route('/layi/native/workspace/command', type='jsonrpc', auth='user', methods=['POST'], csrf=True, readonly=False, max_content_length=15 * 1024 * 1024)
    def command(self, command=None):
        if (not isinstance(command, dict) or request.env.su or not request.env.user.has_group('base.group_user')
                or not request.validate_csrf(request.params.pop('csrf_token', None))):
            raise AccessDenied('A mapped, authenticated ordinary employee request is required.')
        return request.env['layi.native.commands'].execute(command)

    @http.route('/layi/native/workspace/state', type='jsonrpc', auth='user', methods=['POST'], csrf=True, readonly=True, max_content_length=16384)
    def state(self):
        if request.env.su or not request.validate_csrf(request.params.pop('csrf_token', None)):
            raise AccessDenied('Native state requires an ordinary authenticated request.')
        return request.env['layi.native.contract'].manifest()
