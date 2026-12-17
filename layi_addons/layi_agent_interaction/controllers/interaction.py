# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
from odoo import http
from odoo.exceptions import AccessDenied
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

    @staticmethod
    def _envelope(payload):
        return (isinstance(payload, dict)
                and payload.get('intent') in {'open', 'send', 'cancel', 'history', 'current', 'catalog'}
                and 'agentUid' not in payload and 'agentID' not in payload
                and set(payload).issubset({
                    'intent', 'recording', 'prompt', 'conversation_id', 'since_seq', 'agent_uid',
                }))
