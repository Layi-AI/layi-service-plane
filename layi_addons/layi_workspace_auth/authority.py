# SPDX-License-Identifier: LGPL-3.0-or-later
"""Only a pinned HTTPS parent callback; no cookies, redirects, or public fallback."""
import ipaddress
import json
import socket
import ssl
import time
import uuid
import urllib.error
import urllib.parse
import urllib.request

from odoo.exceptions import AccessDenied
from odoo.tools import config

from . import relay

HTTP_CALLBACK = 'native_http:consume'
ENDPOINT_PARAMETER = 'layi_workspace_auth.http_endpoint'
HOST_PARAMETER = 'layi_workspace_auth.http_allowed_host'
MAX_BODY = 16384
TIMEOUT = 5


def validate_endpoint(raw):
    if not isinstance(raw, str) or len(raw) > 2048:
        raise AccessDenied('Private authority endpoint is not configured')
    parsed = urllib.parse.urlsplit(raw)
    try:
        port = parsed.port
    except ValueError as error:
        raise AccessDenied('Invalid authority port') from error
    if (parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password
            or parsed.query or parsed.fragment or not parsed.path.startswith('/')
            or parsed.path in ('', '/') or port not in (443, None)):

        raise AccessDenied('Authority callback requires a pinned HTTPS path on port 443')
    expected_host = config.get(HOST_PARAMETER, '')
    if not expected_host or parsed.hostname.lower() != expected_host.lower():
        raise AccessDenied('Authority hostname is not pinned')
    if expected_host.lower() != 'localhost':
        infos = socket.getaddrinfo(parsed.hostname, 443, type=socket.SOCK_STREAM)
        for info in infos:
            ip = ipaddress.ip_address(info[4][0])
            if not ip.is_global:
                raise AccessDenied('Authority DNS is not a global address')
    return parsed.geturl()


def current_member_http(command):
    if not isinstance(command, dict):
        raise AccessDenied('Current-human selection must be non-null exact object')
    provider = config.get('layi_workspace_auth.local_human_member_provider')
    if config.get('layi_workspace_auth.fixture_authority') and callable(provider):
        return provider(command)
    return _current_member_https(command)


CURRENT_CALLBACK_PARAMETER = 'layi_workspace_auth.current_member_http_endpoint'
EXPECTED_MEMBER_FIELDS = {
    'companyId', 'applicationId', 'bindingId', 'nativeDatabaseRef', 'actorUserId', 'serviceKey',
}
MEMBER_RESPONSE_FIELDS = {
    'accepted', 'roles', 'issuer', 'subject', 'identityClaimType',
    'provisionedByUserId', 'mappingEvidenceRef',
}

def _current_member_https(selection):
    return _workspace_read(selection, 'layi.workspace.current-member.v1', 'member')


def workbench_context(selection):
    return _workspace_read(selection, 'layi.workspace.context.v1', 'context')


def workbench_manager(selection, command):
    return _workspace_read(selection, 'layi.workspace.manager.v1', 'result', command)


def _workspace_read(selection, contract, field, command=None):
    if not isinstance(selection, dict) or set(selection) != EXPECTED_MEMBER_FIELDS:
        raise AccessDenied('Current member selection must be exact and complete')
    for key in ('companyId', 'applicationId', 'bindingId', 'nativeDatabaseRef'):
        if not relay._uuid(selection[key]):
            raise AccessDenied('Invalid current-member scope identifier')
    if ((not relay._string(selection['actorUserId']) or selection['serviceKey'] not in ('sales', 'marketing')
            or selection['bindingId'] != relay.service_binding_id(selection['serviceKey'])
            or selection['nativeDatabaseRef'] != config.get('layi_workspace_auth.native_database_ref', ''))):
        raise AccessDenied('Current exact direct service not registered')
    data = dict(selection, contract=contract)
    if command is not None:
        data.update(input=command, nonce=str(uuid.uuid4()), issuedAt=int(time.time()))
    endpoint = validate_endpoint(config.get(CURRENT_CALLBACK_PARAMETER, ''))
    raw = relay._canonical(data)
    if len(raw) > MAX_BODY:
        raise AccessDenied('Workspace request too large')
    signature = relay.sign_blob(raw, relay.decode_key())
    req = urllib.request.Request(endpoint, data=raw, method='POST', headers={
        'Content-Type': 'application/json', 'Accept': 'application/json',
        'X-Layi-Workspace-Operator-Signature': signature if command is not None else f'{raw.decode()}.{signature}',
        'Connection': 'close',
    })
    context = ssl.create_default_context()
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    try:
        opener = urllib.request.build_opener(_NoRedirect(), urllib.request.HTTPSHandler(context=context))
        with opener.open(req, timeout=TIMEOUT) as response:
            if response.status != 200 or response.geturl() != endpoint or response.headers.get_content_type() != 'application/json':
                raise AccessDenied('Parent current-member read is unavailable')
            body = response.read(MAX_BODY + 1)
            if len(body) > MAX_BODY:
                raise AccessDenied('Oversized current-member proof')
            supplied = response.headers.get('X-Layi-Workspace-Operator-Signature', '')
            expected = relay.sign_blob(body, relay.decode_key())
            # Unlike consume responses, current-member.v1 carries only the MAC.
            if not supplied.isascii() or not hmac_compare(supplied, expected):
                raise AccessDenied('Untrusted current-member proof')
            result = relay._load(body.decode(), MAX_BODY)
            if command is not None and result.pop('nonce', None) != data['nonce']:
                raise AccessDenied('Manager response does not match request')
            if (set(result) != {'contract', 'selection', field} or result['contract'] != contract
                    or result['selection'] != selection or not isinstance(result[field], dict)
                    or (field == 'member' and set(result[field]) != MEMBER_RESPONSE_FIELDS)):
                raise AccessDenied('Workspace result audience or scope mismatch')
            return result[field]
    except AccessDenied:
        raise
    except (urllib.error.URLError, urllib.error.HTTPError, ValueError, OSError, TimeoutError) as error:
        raise AccessDenied('Current-member read failed closed') from error


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

    http_error_301 = http_error_302 = http_error_303 = http_error_307 = http_error_308 = None


def decode_response(body, signature, nonce):
    data, sep, supplied = signature.rpartition('.')
    if not sep or data.encode() != body:
        raise AccessDenied('Invalid authority response framing')
    expected = relay.sign_blob(body, relay.decode_key())
    if not hmac_compare(supplied, expected):
        raise AccessDenied('Invalid authority signature')
    result = relay._load(body.decode(), MAX_BODY)
    if set(result) != {'contractVersion', 'transport', 'nonce', 'context'}:
        raise AccessDenied('Invalid authority response envelope')
    if (result['contractVersion'] != relay.CONTRACT_VERSION
            or result['transport'] != 'native_workspace_proof' or result['nonce'] != nonce):
        raise AccessDenied('Authority response nonce/audience mismatch')
    return result['context']


def hmac_compare(left, right):
    import hmac
    return hmac.compare_digest(left, right)


def consume_http(command, _assertion, _command_signature, opener=None):
    """Production authenticated broker; command is signed over canonical body.

    The server's callback returns the same HMAC encoding over
    {contractVersion, transport: native_workspace_proof, nonce, context}.
    Non-200, oversized, unauthenticated, redirecting and malformed responses deny.
    The callback does NOT create a session; its sole authority operation is
    consumeWorkspaceHandoff(ticket, actor, expected) and its exact structured result.
    """
    if not isinstance(command, dict) or not isinstance(_assertion, str) or len(command) != 6:
        raise AccessDenied('Invalid workspace authority command')
    endpoint = validate_endpoint(config.get(ENDPOINT_PARAMETER, ''))
    body = relay._canonical(command)
    signature = relay.sign_blob(body, relay.decode_key())
    http_request = urllib.request.Request(
        endpoint, data=body, method='POST',
        headers={
            'Content-Type': 'application/json', 'Accept': 'application/json',
            'X-Layi-Workspace-Signature': f'{body.decode()}.{signature}',
            # Only the fixed HTTPS URL receives the ticket, inside the signed JSON.
            # No Paperclip assertion or session is forwarded from the browser.
            'Connection': 'close',
        },
    )
    ssl_context = ssl.create_default_context()
    ssl_context.minimum_version = ssl.TLSVersion.TLSv1_2
    opener = opener or urllib.request.build_opener(_NoRedirect(), urllib.request.HTTPSHandler(context=ssl_context))
    try:
        with opener.open(http_request, timeout=TIMEOUT) as response:
            if response.status != 200 or response.geturl() != endpoint:
                raise AccessDenied('Authority denied this workspace handoff')
            if response.headers.get_content_type() != 'application/json':
                raise AccessDenied('Authority response is not JSON')
            raw = response.read(MAX_BODY + 1)
            if len(raw) > MAX_BODY:
                raise AccessDenied('Authority response exceeds its bound')
            signature = response.headers.get('X-Layi-Workspace-Signature', '')
            context = decode_response(raw, signature, command['nonce'])
    except AccessDenied:
        raise
    except (urllib.error.URLError, urllib.error.HTTPError, ValueError, OSError, TimeoutError) as error:
        raise AccessDenied('Workspace authority unavailable') from error
    return context
