# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
from odoo import http
from odoo.exceptions import AccessDenied, UserError
from odoo.http import request


class LayiAgentInteractionController(http.Controller):
    @http.route(
        '/layi/agent-interaction/current', type='jsonrpc', auth='user',
        methods=['POST'], csrf=True, readonly=False, max_content_length=16384,
    )
    def current(self, payload=None):
        """Only a named, exact-intent API; no caller-selected ORM methods/models.

        Odoo's normal user authentication and CSRF-protected JSON-RPC framing
        are retained, unlike a public callback or service-token endpoint.
        """
        if (request.env.su or not self._envelope(payload)
                or not request.validate_csrf(request.params.pop('csrf_token', None))):
            raise AccessDenied('This interaction requires a non-elevated authenticated employee request.')
        return request.env['layi.agent.interaction'].sudo(False)._current_intent(payload)

    @http.route('/layi/sales/<int:record>/worker', type='http', auth='user', methods=['POST'],
                csrf=True, readonly=False, max_content_length=16384)
    def sales_worker(self, record, **form):
        # Odoo's HTTP dispatcher validates and removes the form CSRF token.
        headers = [('Cache-Control', 'private, no-store')]
        posted = request.httprequest.form
        if (request.httprequest.args or request.httprequest.files or 'record' in posted
                or any(len(values) != 1 for _, values in posted.lists())):
            return request.make_json_response({'error': 'invalid_form'}, headers=headers, status=400)
        try:
            # Roll back incomplete local metadata before returning a generic denial.
            with request.env.cr.savepoint():
                mapping = request.env['layi.workspace.browser.session'].verify_current_person()
                result = request.env['layi.agent.interaction']._sales_panel(mapping, record, form)
        except UserError:
            return request.make_json_response({'error': 'worker_unavailable'}, headers=headers, status=403)
        return request.make_json_response(result, headers=headers)

    @staticmethod
    def _envelope(payload):
        return (isinstance(payload, dict)
                and payload.get('intent') in {'open', 'send', 'cancel', 'history', 'current', 'catalog'}
                and 'agentUid' not in payload and 'agentID' not in payload
                and set(payload).issubset({
                    'intent', 'recording', 'prompt', 'conversation_id', 'since_seq', 'agent_uid',
                }))
