# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
"""Task46 delivery ingress: a bounded service-to-provider adapter, not human/RCP auth."""
import base64
import hmac
import json
import uuid
from odoo import http, SUPERUSER_ID
from odoo.exceptions import AccessDenied
from odoo.http import request
from odoo.tools import config
from ..contracts import (
    EXPECTED, SOURCE_CONTRACT, canonical, delivery_signature,
    digest, signature, uuid4, validate_command,
)

MAX_BODY = 4 * 1024 * 1024


def _key():
    try:
        result = base64.b64decode(config.get('layi_native_workspace.delivery_signing_key', ''), validate=True)
    except (ValueError, TypeError):
        result = b''
    if len(result) < 32:
        raise AccessDenied('Task46 provider transport has no configured distinct secret')
    return result


def auth_context(command, key):
    if request.session.uid is not None:
        raise AccessDenied('Browser sessions cannot authorize Task46 worker deliveries')
    if request.env.su or request.env.uid is not None:
        raise AccessDenied('Provider transport must use its fixed authenticated ordinary delivery identity')
    if config.get('layi_native_workspace.transport_registration', {}).get('nativeUserId') != config.get('layi_native_workspace.delivery_author_uid'):
        raise AccessDenied('Task46 registration must bind its exact configured ordinary native actor')
    if command['operation'] == 'deliver_message' and command.get('asUserId') != config.get('layi_native_workspace.delivery_author_uid'):
        raise AccessDenied('Delivery author cannot be selected by request')
    uid = config['layi_native_workspace.delivery_author_uid']
    if not isinstance(uid, int) or uid <= SUPERUSER_ID:
        raise AccessDenied('A registered non-admin native delivery author is required')
    person = request.env(user=uid, su=False)['layi.native.person'].search([
        ('native_user_id', '=', uid), ('active', '=', True),
    ], limit=1)
    if not person:
        raise AccessDenied('Delivery author must be an active exact registered native person')
    return uid


def _verify(configured, key, raw):
    if not hmac.compare_digest(configured, hmac.new(key, raw, 'sha256').hexdigest()):
        raise AccessDenied('Signed wrapper request body validation failed')


def _json_body(raw):
    try:
        value = json.loads(raw)
    except (TypeError, ValueError, UnicodeDecodeError) as error:
        raise AccessDenied('Signed native body is not finite UTF-8 JSON') from error
    if canonical(value).encode('utf-8') != raw:
        raise AccessDenied('Signed native body must be the canonical command representation')
    return value


def _valid_registration(registration):
    return (isinstance(registration, dict) and set(registration) == {'registrationId', 'nativeUserId', 'contractVersion'}
            and isinstance(registration['registrationId'], str)
            and uuid4(registration['registrationId'])
            and type(registration['nativeUserId']) is int and registration['nativeUserId'] > SUPERUSER_ID
            and registration['contractVersion'] == 'ODOO-WS-001.native-v1')


def validate_source_commit(data):
    native = data['native']
    if not isinstance(native, dict) or not isinstance(native.get('digest'), str):
        raise AccessDenied('A committed native source envelope is required')
    required_identity = {'contract', 'eventId', 'eventType', 'provider', 'nativeRevision', 'databaseRef',
                         'threadRef', 'threadId', 'payload', 'actor', 'origin', 'deliveryId', 'digest', 'envelopeDigest', 'observedAt'}
    if set(native) != required_identity:
        raise AccessDenied('Unknown or missing native source identity fields')
    if native.get('contract') != SOURCE_CONTRACT or native.get('provider') != 'odoo-community':
        raise AccessDenied('Payload identity not committed to native scope')
    if native.get('eventType') not in {'message.created', 'message.updated', 'message.deleted', 'attachment.added', 'attachment.removed'}:
        raise AccessDenied('Only committed native message and file change facts are admitted')
    if native['digest'] != digest(native.get('payload')) == data['digest']:
        raise AccessDenied('Native message payload digest does not match current contract')
    unsigned = {key: value for key, value in native.items() if key != 'envelopeDigest'}
    payload_digest = digest(native.get('payload'))
    if native['digest'] == data['digest'] and (
            data['digest'] == digest(native) or data['digest'] == data['eventDigest']):
        raise AccessDenied('Conflicting body and payload digest aliases cannot attest native event identity')
    expected_digest = digest(unsigned)
    if data['eventDigest'] != expected_digest or ('envelopeDigest' in native and native['envelopeDigest'] != data['eventDigest']):
        raise AccessDenied('Persisted full-event identity must match its canonical self digest')
    key = _source_key()
    event_signature = data['signature']
    if (not isinstance(event_signature, dict) or event_signature.get('algorithm') != 'HS256'
            or not isinstance(event_signature.get('value'), str)
            or not hmac.compare_digest(event_signature['value'], signature(native, key))):
        raise AccessDenied('Original native producer signature is required')
    if data['eventId'] != native.get('eventId') or native.get('origin') != 'human' or not isinstance(native.get('actor'), dict):
        raise AccessDenied('Only human-originated committed source facts enter ordinary worker observation')
    if data['eventId'] != native.get('eventId'):
        raise AccessDenied('Source event identity must remain immutable')
    if data['installRef'] != config.get('layi_native_workspace.installation_id', ''):
        raise AccessDenied('Source does not belong to this registered installation')


def _validate_current_source_actor(native):
    # After signature/digest validation, the server may make a narrow read-only lookup
    # of the actual native event. It is never an arbitrary ORM/method/browser session grant.
    actor_id = native.get('actor', {}).get('nativeUserId')
    if type(actor_id) is not int or actor_id <= SUPERUSER_ID:
        raise AccessDenied('A real ordinary native author is required')
    native_env = request.env(user=SUPERUSER_ID, su=True)
    row = native_env['layi.native.event'].search([('source_event_id', '=', native['eventId'])], limit=1)
    if len(row) != 1 or row.source_event_id != native['eventId'] or row.event_type != native['eventType']:
        raise AccessDenied('Source event is not a current persisted native committed fact')
    current_contract = native_env['layi.native.contract'].current()
    if (native.get('databaseRef') != current_contract.database_uuid or native.get('threadId') != row.binding_id.thread_id
            or native.get('threadRef') != native_env['layi.native.thread'].native_ref(row.binding_id)
            or actor_id != row.actor_user_id or type(row.native_revision) is not int
            or row.payload != native or row.origin != 'human'
            or row.actor_user_id <= SUPERUSER_ID
            or row.external_actor_key or native.get('actor', {}).get('deliveryKey') is not None
            or row.source_delivery_id or native.get('deliveryId') is not None
            or row.native_revision < 1 or row.delivery_id):
        raise AccessDenied('Native event identity does not match current registered installation/thread/source')
    person = native_env['layi.native.person'].search([('native_user_id', '=', actor_id), ('active', '=', True)], limit=1)
    if not person:
        raise AccessDenied('Only a currently mapped ordinary person may originate provider observations')
    user_env = native_env(user=actor_id, su=False)
    binding = user_env['layi.native.thread'].binding_by_id(row.binding_id.thread_id)
    if binding.is_channel and actor_id not in binding.members():
        raise AccessDenied('Source author is no longer a registered participant on this exact native channel')


def _source_key():
    try:
        key = base64.b64decode(config.get('layi_native_workspace.event_signing_key', ''), validate=True)
    except (ValueError, TypeError) as error:
        raise AccessDenied('Source authority is not provisioned correctly') from error
    if len(key) < 32:
        raise AccessDenied('Source authority requires a distinct event signing key')
    return key


class LayiNativeProviderTransport(http.Controller):
    @http.route('/layi/internal/native/provider/command', type='http', auth='none', methods=['POST'], csrf=False, save_session=False, readonly=False, max_content_length=MAX_BODY)
    def command(self):
        if not config.get('layi_native_workspace.transport_registered', False):
            raise AccessDenied('Task46 integration transport is not registered')
        registration = config.get('layi_native_workspace.transport_registration')
        if not _valid_registration(registration) or not hmac.compare_digest(
                request.httprequest.headers.get('X-Layi-Native-Transport-Registration', ''), registration['registrationId']):
            raise AccessDenied('Exact registered Task46 transport identity required')
        raw = request.httprequest.get_data(cache=True)
        if len(raw) > MAX_BODY or request.httprequest.mimetype != 'application/json':
            raise AccessDenied('Only bounded exact provider JSON commands are accepted')
        raw_signature = request.httprequest.headers.get('X-Layi-Native-Transport-Signature', '')
        _verify(raw_signature, _key(), raw)
        try:
            command = validate_command(_json_body(raw))
        except ValueError as error:
            raise AccessDenied('Signed provider command does not satisfy the exact finite native command schema') from error
        # auth='none' supplies a read-only technical lookup environment here;
        # resolve that exact person without elevating the delivery environment.
        # Every provider operation below runs as that ordinary native author.
        uid = auth_context(command, _key())
        env = request.env(user=uid, su=False)
        if env['layi.native.person'].current().native_user_id.id != uid:
            raise AccessDenied('Native actuator registration does not match provider worker')
        context = {'layi_native_transport_registration': registration['registrationId']}
        if command['operation'] in {'activate_document', 'synchronize_document'}:
            # The provider's outer HMAC has already verified this bounded invocation.
            # The document host separately verifies its ordinary worker and outer proof.
            context['layi_native_admit_execution'] = True
        uid = config.get('layi_native_workspace.delivery_author_uid')
        native = env['layi.native.thread'].with_user(uid)
        if command['operation'] == 'deliver_message':
            binding = native.binding_by_id(command['threadId'], 'write')
            signed_command = dict(command, nativeRef=native.native_ref(binding))
            _, expected = delivery_signature(signed_command, _key())
            context.update(layi_native_delivery_signature=expected, layi_native_delivery_admitted=True,
                layi_native_delivery_payload=command)
        if command['operation'] in ('receipt', 'replay_delivery'):
            row = env['layi.native.delivery'].by_delivery_id(command['deliveryId'])
            binding = native.access(row.binding_id, 'write')
            payload = row.payload
            if command['operation'] == 'receipt' and (dict(payload, threadId=row.binding_id.thread_id, authorUserId=uid) != row.payload):
                raise AccessDenied('Immutable native delivery command readback does not match the registered author')
            context.update(layi_native_delivery_signature=signature(payload, _key()), layi_native_delivery_admitted=True)
        result = env['layi.native.commands'].with_context(**context).execute(command)
        return request.make_json_response(result, headers={'Cache-Control': 'no-store'})

    @http.route('/layi/internal/native/provider/source-event-auth', type='http', auth='none', methods=['POST'], csrf=False, save_session=False, readonly=True, max_content_length=4 * 1024 * 1024)
    def source_event_auth(self):
        """Read-only authentication of an exact committed source, not an authority grant."""
        if request.session.uid is not None or request.env.uid is not None:
            raise AccessDenied('Browser or superuser sessions do not authorize provider sources')
        registration = config.get('layi_native_workspace.transport_registration')
        if (not config.get('layi_native_workspace.transport_registered', False)
                or not _valid_registration(registration)
                or not hmac.compare_digest(request.httprequest.headers.get('X-Layi-Native-Transport-Registration', ''), registration['registrationId'])):
            raise AccessDenied('Only the exact configured provider registration may admit source events')
        raw = request.httprequest.get_data(cache=True)
        if len(raw) > 4 * 1024 * 1024 or request.httprequest.mimetype != 'application/json':
            raise AccessDenied('Only bounded committed native event envelopes are accepted')
        _verify(request.httprequest.headers.get('X-Layi-Native-Transport-Signature', ''), _source_key(), raw)
        try:
            data = _json_body(raw)
            if not isinstance(data, dict) or set(data) != {'contract', 'eventId', 'native', 'digest', 'eventDigest', 'signature', 'encryption', 'attemptId', 'installRef'} or data['contract'] != SOURCE_CONTRACT:
                raise AccessDenied('Only an exact committed source envelope is accepted')
            if not isinstance(data['attemptId'], str):
                raise AccessDenied('Every physical event requires a distinct canonical attempt UUID')
            data_uuid = str(uuid.UUID(data['attemptId']))
            if data_uuid != data['attemptId'] or uuid.UUID(data_uuid).version != 4:
                raise AccessDenied('Event attempt must be canonical UUIDv4')
            validate_source_commit(data)
            _validate_current_source_actor(data['native'])
        except (ValueError, TypeError) as error:
            raise AccessDenied('Malformed or mismatched native source authentication packet') from error
        return request.make_json_response({'accepted': True, 'deliveryId': data['attemptId']})
