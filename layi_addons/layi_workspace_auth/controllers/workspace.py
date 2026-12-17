# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
import logging
import re

from odoo import _, http
from odoo.exceptions import AccessDenied
from odoo.http import request
from .. import relay

_logger = logging.getLogger(__name__)
RESPONSE_HEADERS = {
    'Cache-Control': 'no-store, private', 'Pragma': 'no-cache',
    'X-Frame-Options': 'DENY', 'X-Content-Type-Options': 'nosniff',
    'Content-Security-Policy': "default-src 'none'",
    'Referrer-Policy': 'no-referrer',
}


class LayiWorkspaceAuthController(http.Controller):
    @http.route(
        '/layi/v1/workspace/handoff/<string:token_hash>', type='http', auth='none',
        methods=['GET'], csrf=False, save_session=False, readonly=False,
    )
    def handoff(self, token_hash):
        """Bounded context response, never a native interactive/session redirect.

        The request carries a server-signed assertion but does not receive native
        credentials. No cookie is accepted as an authority, nor a raw Paperclip
        ticket placed in the URL: only its SHA-256 identifies the signed path.
        """
        try:
            if request.session.uid is not None:
                raise AccessDenied(_('A pre-existing native session cannot consume this ticket.'))
            if len(token_hash) != 64 or re.fullmatch('[0-9a-f]{64}', token_hash) is None:
                raise AccessDenied(_('Invalid token hash.'))
            if request.httprequest.args:
                raise AccessDenied(_('Query parameters cannot select a native identity or scope.'))
            assertion = request.httprequest.headers.get('X-Layi-Workspace-Assertion', '')
            if not assertion:
                raise AccessDenied(_('A bound workspace assertion is required.'))
            result = request.env['layi.workspace.proof']._exchange(assertion, token_hash)
        except AccessDenied:
            # Do not log request, raw assertion or Paperclip ticket. Generic response
            # avoids disclosing whether actor/mapping/project/callback independently failed.
            return request.make_json_response(
                {'error': 'invalid_workspace_handoff', 'sessionIssued': False},
                headers=RESPONSE_HEADERS, status=401,
            )
        return request.make_json_response(result, headers=RESPONSE_HEADERS)

    @http.route('/layi/v1/workspace/browser-entry/<string:token_hash>', type='http', auth='none',
                methods=['GET', 'POST'], csrf=False, save_session=False, readonly=False)
    def browser_entry(self, token_hash):
        try:
            if len(token_hash) != 64 or re.fullmatch('[0-9a-f]{64}', token_hash) is None:
                raise AccessDenied(_('Invalid token hash.'))
            if request.session.uid or request.httprequest.args:
                raise AccessDenied(_('No existing session or browser selector is trusted.'))
            assertion = request.httprequest.headers.get('X-Layi-Workspace-Assertion', '')
            if request.httprequest.method == 'POST':
                if assertion or set(request.params) - {'token_hash'} != {'assertion'} or request.httprequest.files:
                    raise AccessDenied(_('Browser handoff is a single signed form assertion, no identity selection.'))
                assertion = request.params.get('assertion', '')
            if not assertion:
                raise AccessDenied(_('Missing one-time native handoff assertion.'))
            request.env['layi.workspace.native.member.session'].authenticate_mapping(assertion, token_hash)
            return request.redirect('/layi/marketing', 303)
        except (AccessDenied, AssertionError, ValueError, TypeError, KeyError) as error:
            return request.make_json_response({'error': 'invalid_workspace_browser_entry', 'sessionIssued': False},
                                              headers=RESPONSE_HEADERS, status=401)


