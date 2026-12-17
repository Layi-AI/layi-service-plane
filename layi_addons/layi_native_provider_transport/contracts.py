# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
"""Task46 ↔ Task45 fixed provider transport; finite commands, never generic ORM."""
import base64
import hashlib
import hmac
import json
import uuid
from odoo.exceptions import AccessDenied

CONTRACT = 'layi.workspace.delivery.v1'
SOURCE_CONTRACT = 'layi.workspace.source-event.v1'
ALLOWED_OPERATIONS = {'deliver_message', 'receipt', 'replay_delivery', 'read_file', 'history', 'publish_pending', 'activate_document', 'synchronize_document'}
EXPECTED = {
    'deliver_message': {'contract', 'operation', 'requestId', 'deliveryId', 'idempotencyKey', 'threadId', 'body', 'externalId', 'asUserId', 'context', 'files', 'replyTo'},
    'receipt': {'contract', 'operation', 'requestId', 'deliveryId'},
    'read_file': {'contract', 'operation', 'requestId', 'attachmentId'},
    'replay_delivery': {'contract', 'operation', 'requestId', 'deliveryId', 'leaseId'},
    'history': {'contract', 'operation', 'requestId', 'threadId', 'nativeUserId'},
    'publish_pending': {'contract', 'operation', 'requestId', 'threadId'},
    'activate_document': {'contract', 'operation', 'requestId', 'authorization'},
    'synchronize_document': {'contract', 'operation', 'requestId', 'authorization'},
}
DOCUMENT_V2_FIELDS = {'requestHash', 'operationId', 'callerAccess'}
PAYLOAD_FIELDS = {'deliveryId', 'idempotencyKey', 'externalId', 'threadId', 'nativeRef', 'authorUserId', 'body', 'files', 'context', 'replyTo'}


def uuid4(value):
    try:
        normalized = str(uuid.UUID(value))
    except (ValueError, AttributeError, TypeError) as error:
        raise ValueError('Exact lower UUIDv4 identity is required') from error
    if normalized != value or uuid.UUID(normalized).version != 4:
        raise ValueError('Exact lower UUIDv4 identity is required')
    return normalized


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def signature(payload, key):
    return hmac.new(key, canonical(payload).encode(), hashlib.sha256).hexdigest()


def validate_command(value):
    if not isinstance(value, dict) or value.get('contract') != CONTRACT or value.get('operation') not in EXPECTED:
        raise ValueError('Finite workspace provider contract and operation are required')
    document_v2 = value['operation'] in {'activate_document', 'synchronize_document'} and set(value) == EXPECTED[value['operation']] | {'transportV2'}
    if set(value) != EXPECTED[value['operation']] and not document_v2:
        raise ValueError('Exact task-owned native command payload is required')
    if document_v2:
        proof = value['transportV2']
        if (not isinstance(proof, dict) or set(proof) != DOCUMENT_V2_FIELDS
                or proof['callerAccess'] != 'native_host_read'
                or not isinstance(proof['requestHash'], str) or len(proof['requestHash']) != 64
                or any(character not in '0123456789abcdef' for character in proof['requestHash'])):
            raise ValueError('Signed document host transport graph and replay proof are required')
        uuid4(proof['operationId'])
    for key in ('requestId', 'deliveryId', 'idempotencyKey', 'externalId', 'leaseId', 'threadId'):
        if key in value:
            if not isinstance(value[key], str):
                raise ValueError('Exact lower UUID identities are required')
            field = str(uuid.UUID(value[key]))
            if field != value[key] or (key != 'leaseId' and uuid.UUID(field).version != 4):
                raise ValueError('Exact lower UUIDv4 identities are required')
    for key in ('asUserId', 'attachmentId', 'nativeUserId'):
        if key in value and value[key] is not None and (type(value[key]) is not int or value[key] <= 2):
            raise ValueError('Registered ordinary native worker/document identity is required')
    if value['operation'] == 'deliver_message' and value.get('replyTo') is not None:
        # Optional bounded integer parent; the current native thread membership
        # and actual parent's native read scope are checked before message_post.
        if type(value['replyTo']) is not int or value['replyTo'] <= 0:
            raise AccessDenied("Thread parent must be an actual native message ID or null")
    return value


def delivery_signature(raw, key):
    payload = {
        'deliveryId': raw['deliveryId'], 'idempotencyKey': raw['idempotencyKey'], 'externalId': raw['externalId'],
        'threadId': raw['threadId'],
        # Transport resolves binding before signature, so no arbitrary body nativeRef override.
        'nativeRef': raw['nativeRef'],
        'authorUserId': raw['asUserId'],
        'body': raw['body'], 'files': raw['files'], 'context': raw['context'],
        'replyTo': raw.get('replyTo'),
    }
    if set(payload) != PAYLOAD_FIELDS:
        raise ValueError('Exact native delivery SHA-256 binding required')
    return payload, signature(payload, key)
