# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later

"""Signed transport codec. Signatures do not authorize a mapping or create a session.

Production issuer (Agency only):
  JWS compact HS256, typ=JWT; claims exactly CONTRACT_VERSION, transport,
  ticket/pcp ticket, ticketHash=SHA-256(ticket), signature-bound nonce, iat=nbf,
  exp <= iat+60, actor {userId}, expected {companyId, applicationId,
  customerProjectId, serviceKey, purpose}, and nativeDatabaseRef.
  X-Layi-Workspace-Assertion carries it only to the native exchange endpoint.
  ticketHash is also path identity; `nonce` is derived from the whole raw ticket,
  never supplied by a query parameter. The ticket stays out of URLs/cookies/logs.

Internal callback:
  payload exactly {contractVersion, transport='native_workspace_consume', nonce,
  ticket, actor:{userId}, expected}. HTTPS POST body is canonical JSON, signed by
  X-Layi-Workspace-Signature=<canonical body>.<base64url HMAC-SHA256>. The callback
  MUST execute the real OdooHumanWorkspaceRegistry.consumeWorkspaceHandoff once,
  passing exactly ticket, actor and expected (without any browser-selected native
  UID). On failures/replay/expiry deny its transaction; return no success envelope.
  The native consumer checks the exact v1 context_only fields against expected and
  its actual registered noninteractive UID. No UNSIGNED or static UID is trusted.
  The HTTPS callback endpoint, allowed hostname, and >=32-byte shared relay key
  are private server-configured secrets. The key is distinct from the CRM service
  verifier and worker auth. A caller cannot select a route or redirect.
  The only production callback path is this module's `native_http:consume`, its URL
  scheme is HTTPS, redirects/cookies are forbidden, endpoints are pinned, and reads
  bounded. No fallback to local/public user lookup exists. An explicitly enabled
  native isolated test adapter replaces only this broker in the test transaction.
  HTTPS and HMAC authenticate the direct backend (not an untrusted client); if
  aggregation is later needed both ends must authenticate an authorized hop.
"""
import base64
import hashlib
import hmac
import json
import re
import time
import uuid

from odoo.exceptions import AccessDenied
from odoo.tools import config

CONTRACT_VERSION = 'layi.odoo-human-workspace.v1'
TRANSPORT = 'native_workspace_relay'
ADAPTER_PATH = 'layi.scope.handoff_adapter'
SECRET_PATH = 'layi_workspace_auth.relay_secret'
MAX_TTL = 60
MAX_ASSERTION_BYTES = 8192
MAX_CONTEXT_BYTES = 16384
ACTOR_RE = re.compile(r'^[^\x00-\x1f\x7f]{1,256}$')
TICKET_RE = re.compile(r'^pcp_odoo_[A-Za-z0-9_-]{43}$')
TOKEN_HASH_RE = re.compile(r'^[0-9a-f]{64}$')
UUID4_RE = re.compile(
    r'^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$'
)
EXPECTED_FIELDS = {'companyId', 'applicationId', 'customerProjectId', 'serviceKey', 'purpose'}
ROLES = ('browse', 'operate', 'configure')
CONTEXT_FIELDS = {
    'contractVersion', 'transport', 'challengeId', 'companyId', 'applicationId',
    'serviceKey', 'customerProjectId', 'actorUserId', 'odooNativeUserId',
    'nativeDatabaseRef', 'roles', 'purpose', 'authorityRevision',
}
CLAIM_FIELDS = {
    'contractVersion', 'transport', 'ticket', 'ticketHash', 'nonce', 'iat', 'nbf',
    'exp', 'actor', 'expected', 'nativeDatabaseRef',
}


def _reject_constant(value):
    raise ValueError(value)


def _load(data, maximum=MAX_ASSERTION_BYTES):
    if not isinstance(data, str) or len(data.encode()) > maximum:
        raise AccessDenied('Invalid workspace assertion')
    try:
        value = json.loads(data, parse_constant=_reject_constant, parse_float=_reject_constant)
    except (ValueError, json.JSONDecodeError) as error:
        raise AccessDenied('Invalid workspace assertion') from error
    if not isinstance(value, dict):
        raise AccessDenied('Invalid workspace assertion')
    return value


def _base64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode()


def _unbase64url(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', value):
        raise AccessDenied('Invalid workspace assertion')
    try:
        return base64.b64decode(value + '=' * (-len(value) % 4), altchars=b'-_', validate=True)
    except ValueError as error:
        raise AccessDenied('Invalid workspace assertion') from error


def _canonical(value):
    return json.dumps(value, ensure_ascii=True, separators=(',', ':'), allow_nan=False).encode()


def _string(value, maximum=256):
    return isinstance(value, str) and 1 <= len(value) <= maximum and ACTOR_RE.fullmatch(value) is not None


def _uuid(value, nullable=False):
    return (nullable and value in (False, None)) or isinstance(value, str) and UUID4_RE.fullmatch(value) is not None


def service_binding_id(service_key):
    """Resolve only server-configured service refs, never a browser selector."""
    if service_key not in ('sales', 'marketing'):
        raise AccessDenied('Unknown direct service')
    other = 'marketing' if service_key == 'sales' else 'sales'
    explicit = config.get(f'layi_workspace_auth.{service_key}_service_binding_id')
    binding = explicit if explicit is not None else config.get('layi_workspace_auth.service_binding_id')
    if not _uuid(binding) or binding == config.get(f'layi_workspace_auth.{other}_service_binding_id'):
        raise AccessDenied('Missing or ambiguous direct service binding')
    return binding


def _roles(value):
    return isinstance(value, list) and value and len(value) <= len(ROLES) and all(
        isinstance(role, str) and role in ROLES for role in value
    ) and len(set(value)) == len(value)


def ticket_hash(ticket):
    return hashlib.sha256(ticket.encode()).hexdigest()


def workspace_nonce(ticket):
    return hashlib.sha256(b'layi.native-workspace.nonce.v1\0' + ticket.encode()).hexdigest()


def encode_key(key):
    return _base64url(key)


def decode_key(config_path=SECRET_PATH):
    try:
        raw = _unbase64url(config.get(config_path, ''))
    except AccessDenied as error:
        raise AccessDenied('Workspace authority unavailable') from error
    if len(raw) < 32:
        raise AccessDenied('Workspace authority unavailable')
    return raw


def sign_blob(data, key):
    return _base64url(hmac.new(key, data, hashlib.sha256).digest())


def sign_assertion(claims, key):
    """Reference signer for the authorized Agency issuer, not a native login API."""
    header = _base64url(_canonical({'alg': 'HS256', 'typ': 'JWT'}))
    payload = _base64url(_canonical(claims))
    message = f'{header}.{payload}'
    return f'{message}.{sign_blob(message.encode(), key)}'


def make_relay(ticket):
    return {
        'contractVersion': CONTRACT_VERSION, 'transport': TRANSPORT,
        'ticket': ticket, 'ticketHash': ticket_hash(ticket), 'nonce': workspace_nonce(ticket),
        'actor': {'userId': 'fixture-staff-1'},
        'expected': {
            'companyId': 'b140792c-521f-4c47-8779-0fb4d0464081',
            'applicationId': '27c43fa4-a37b-4c69-8ea9-4723ae8efc87',
            'customerProjectId': '6e011ff5-f9c4-4867-8bfd-ea82dfbacbb1',
            'serviceKey': 'sales', 'purpose': 'browse',
        },
        'nativeDatabaseRef': 'e828cf6f-ea00-4da4-915d-e0510509c726',
    }


def issue_assertion(ticket, expected, key, native_database_ref=None, **changes):
    """Test/reference only: assert every exact selection; no UID ever crosses the relay."""
    claims = make_relay(ticket)
    claims['expected'] = expected
    if 'expected' in changes:
        claims['expected'] = changes.pop('expected')
    claims.update(changes)
    if native_database_ref is not None:
        claims['nativeDatabaseRef'] = native_database_ref
    now = int(time.time())
    claims.update({key: now for key in ('iat', 'nbf') if key not in changes})
    claims.setdefault('exp', now + MAX_TTL)
    return sign_assertion(claims, key)


def _validate_untrusted_claim_shape(claims):
    if not isinstance(claims, dict) or set(claims) != CLAIM_FIELDS:
        raise AccessDenied('Invalid workspace assertion')
    selection = claims['expected']
    if not isinstance(selection, dict) or set(selection) != EXPECTED_FIELDS:
        raise AccessDenied('Invalid workspace selection')
    if claims['contractVersion'] != CONTRACT_VERSION or claims['transport'] != TRANSPORT:
        raise AccessDenied('Invalid workspace transport')
    ticket = claims['ticket']
    if not isinstance(ticket, str) or not TICKET_RE.fullmatch(ticket):
        raise AccessDenied('Invalid workspace identity')
    if (not isinstance(claims['ticketHash'], str) or not hmac.compare_digest(claims['ticketHash'], ticket_hash(ticket))
            or not isinstance(claims['nonce'], str) or not hmac.compare_digest(claims['nonce'], workspace_nonce(ticket))):
        raise AccessDenied('Workspace nonce does not match ticket')
    return claims


def decode_and_verify(assertion, key, token_hash=None, now=None):
    """Decode only after HMAC, exact header/claim/TTL/nonce/path validation."""
    if not isinstance(assertion, str) or len(assertion.encode()) > MAX_ASSERTION_BYTES:
        raise AccessDenied('Invalid workspace assertion')
    parts = assertion.split('.')
    if len(parts) != 3:
        raise AccessDenied('Invalid workspace assertion')
    signing_input = f'{parts[0]}.{parts[1]}'.encode()
    if len(signing_input) > MAX_ASSERTION_BYTES:
        raise AccessDenied('Invalid workspace assertion size')
    expected = sign_blob(signing_input, key)
    if not hmac.compare_digest(parts[2], expected):
        raise AccessDenied('Invalid workspace assertion signature')
    header = _load(_unbase64url(parts[0]).decode(), 256)
    if header != {'alg': 'HS256', 'typ': 'JWT'}:
        raise AccessDenied('Invalid workspace algorithm')
    claims = _load(_unbase64url(parts[1]).decode(), 4096)
    if set(claims) != CLAIM_FIELDS or claims['contractVersion'] != CONTRACT_VERSION or claims['transport'] != TRANSPORT:
        raise AccessDenied('Invalid workspace assertion schema')
    ticket = claims['ticket']
    if not isinstance(ticket, str) or not TICKET_RE.fullmatch(ticket):
        raise AccessDenied('Invalid workspace ticket')
    if not isinstance(claims['ticketHash'], str) or not hmac.compare_digest(claims['ticketHash'], ticket_hash(ticket)):
        raise AccessDenied('Ticket path binding mismatch')
    if token_hash is not None and (not TOKEN_HASH_RE.fullmatch(token_hash) or not hmac.compare_digest(token_hash, ticket_hash(ticket))):
        raise AccessDenied('Ticket hash mismatch')
    if not isinstance(claims['nonce'], str) or not hmac.compare_digest(claims['nonce'], workspace_nonce(ticket)):
        raise AccessDenied('Nonce is not interchangeable')
    timestamps = [claims[field] for field in ('iat', 'nbf', 'exp')]
    if any(type(value) is not int for value in timestamps) or claims['iat'] != claims['nbf']:
        raise AccessDenied('Invalid workspace time')
    issued, _, expires = timestamps
    if expires <= issued or expires - issued > MAX_TTL:
        raise AccessDenied('Invalid workspace lifetime')
    current = int(time.time()) if now is None else now
    if type(current) is not int or issued > current or expires <= current:
        raise AccessDenied('Expired or future workspace assertion')
    if not valid_selection(claims['expected'], claims['actor']) or not _uuid(claims['nativeDatabaseRef']):
        raise AccessDenied('Invalid workspace selection')
    expected_database = config.get('layi_workspace_auth.native_database_ref', '')
    if claims['nativeDatabaseRef'] != expected_database:
        raise AccessDenied('Native database does not match its installed application')
    return claims


def valid_selection(expected, actor=None):
    if not isinstance(expected, dict) or set(expected) != EXPECTED_FIELDS:
        return False
    if expected['serviceKey'] not in ('sales', 'marketing') or expected['purpose'] not in ('browse', 'configure'):
        return False
    if actor is not None and (not isinstance(actor, dict) or set(actor) != {'userId'} or not _string(actor['userId'])):
        return False
    return all(_uuid(expected[field]) for field in ('companyId', 'applicationId')) and _uuid(expected['customerProjectId'], nullable=True)


def build_consume_command(claims):
    # Exact native caller input: omit odooNativeUserId; never choose a mapping.
    return {
        'contractVersion': CONTRACT_VERSION, 'transport': 'native_workspace_consume',
        'nonce': claims['nonce'], 'ticket': claims['ticket'],
        'actor': dict(claims['actor']),
        'expected': claims['expected'] | {'nativeDatabaseRef': claims['nativeDatabaseRef']},
    }


def public_selection(claims, actor_id):
    return dict(claims['expected'])


def build_context(challenge, actor_id, uid, roles, purpose, project, revision):
    return {
        'contractVersion': CONTRACT_VERSION, 'transport': 'context_only', 'challengeId': challenge,
        'companyId': 'b140792c-521f-4c47-8779-0fb4d0464081', 'applicationId': '27c43fa4-a37b-4c69-8ea9-4723ae8efc87',
        'serviceKey': 'sales', 'customerProjectId': project, 'actorUserId': actor_id,
        'odooNativeUserId': uid, 'nativeDatabaseRef': 'e828cf6f-ea00-4da4-915d-e0510509c726',
        'roles': roles, 'purpose': purpose, 'authorityRevision': revision if project is not None else None,
    }


def verify_callback_payload(command, body, signature, key):
    if not isinstance(body, (str, bytes)) or not isinstance(signature, str):
        raise AccessDenied('Invalid callback signature')
    data, sep, supplied = signature.rpartition('.')
    if not sep or data.encode() != (body.encode() if isinstance(body, str) else body):
        raise AccessDenied('Invalid callback payload')
    raw = body.encode() if isinstance(body, str) else body
    expected = sign_blob(raw, key)
    if not hmac.compare_digest(expected, supplied):
        raise AccessDenied('Invalid callback signature')
    if _load(data, MAX_CONTEXT_BYTES) != command:
        raise AccessDenied('Command does not match callback proof')


def validate_context(context, claims, actor_id):
    if not isinstance(context, dict) or set(context) != CONTEXT_FIELDS:
        raise AccessDenied('Exact context-only contract required')
    if context['contractVersion'] != CONTRACT_VERSION or context['transport'] != 'context_only':
        raise AccessDenied('Context-only transport required')
    if not _uuid(context['challengeId']):
        raise AccessDenied('Invalid staff or challenge identity')
    for field in ('companyId', 'applicationId', 'customerProjectId', 'serviceKey', 'purpose'):
        if context[field] != claims[field]:
            raise AccessDenied('Workspace authority context mismatch')
    if context['nativeDatabaseRef'] != claims['nativeDatabaseRef'] or context['actorUserId'] != actor_id:
        raise AccessDenied('Native staff/database mapping mismatch')
    uid = context['odooNativeUserId']
    if type(uid) is not int or not 0 < uid <= 2147483647 or not _roles(context['roles']):
        raise AccessDenied('Invalid mapped native uid or role ceiling')
    project = claims['customerProjectId']
    revision = context['authorityRevision']
    if (project is None) != (revision is None) or project is not None and (type(revision) is not int or revision < 1):
        raise AccessDenied('Project authority revision mismatch')
    if claims['purpose'] == 'configure' and 'configure' not in context['roles']:
        raise AccessDenied('Native configure ceiling missing')
    return context
