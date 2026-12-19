# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
"""Deploy-time private broker. Browser requests cannot choose adapter/routing."""
import base64
import hashlib
import hmac
import importlib
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request

from odoo import _, api, models
from odoo.exceptions import AccessDenied
from odoo.tools import config

from .conversation import opaque_id, uuid4


VERSION = 'layi.agent.interaction.v1'
PREFIX = 'layi.agent.interaction.'
TEST_ADAPTER = 'odoo.addons.layi_agent_interaction.tests.common:fixture_broker'
MAX_BODY = 65536
TIMEOUT = 5


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

    http_error_301 = http_error_302 = http_error_303 = http_error_307 = http_error_308 = None


def config_value(env, name):
    # CLI/server config intentionally wins; no test parameter silently enables
    # production transport. Store parameters are controlled by the deployer only.
    configured = config.get(PREFIX + name)
    return configured if configured not in (None, '') else env['ir.config_parameter'].sudo().get_str(PREFIX + name, '')


INTERACTION_OPERATIONS = {'open', 'send', 'cancel', 'history', 'current'}
SERVICE_WORKER_BASE = '/layi/internal/odoo/sales-account-research/worker-service'


class LayiInteractionBroker(models.AbstractModel):
    _name = 'layi.interaction.broker'
    _description = 'Configured native_http Sales account research callback'

    @api.private
    def _dispatch(self, operation, envelope):
        if operation not in INTERACTION_OPERATIONS | {'catalog'}:
            raise AccessDenied(_('Unsupported broker interaction operation.'))
        adapter = config_value(self.env, 'adapter') or 'disabled'
        if adapter == 'native_http':
            # The native transport validates the signed wire format once. Normalized
            # catalog rows and parent tasks are not wire-format objects.
            return _invoke_native_http(operation, self._target(), envelope)
        elif adapter == 'fixture' and config.get('layi.agent.interaction.fixture_broker') is True:
            reply = _invoke_fixture_path()(operation, dict(envelope))
        else:
            raise AccessDenied(_('The private interaction broker is disabled or not configured.'))
        return decode_reply(
            _encode(reply), operation=operation,
            request_id=None if operation == 'catalog' else envelope['request_id'],
        )

    @staticmethod
    def project_or_none(value):
        """One JSON null, never a false-like company/project selector."""
        return value if isinstance(value, str) and value else None

    def _target(self):
        """The fixed private worker-service origin and shared signing secret.

        Only this existing HTTPS HMAC transport is supported. No HTTP fallback,
        browser-selected adapter, generic ORM route, or LDAP feature is added.
        """
        endpoint = config_value(self.env, 'http_endpoint')
        host = config_value(self.env, 'http_allowed_host')
        key = config_value(self.env, 'http_signature_key')
        try:
            raw_key = base64.b64decode(key, validate=True)
        except (ValueError, TypeError) as error:
            raise AccessDenied(_('Invalid private transport key.')) from error
        if len(raw_key) < 32 or not host:
            raise AccessDenied(_('Private callback host/key is not configured.'))
        parsed = urllib.parse.urlsplit(endpoint)
        try:
            port = parsed.port
        except ValueError as error:
            raise AccessDenied(_('Invalid private callback endpoint.')) from error
        netloc = f'{parsed.hostname}{f":{port}" if port else ""}'
        if (parsed.scheme != 'https' or parsed.username or parsed.password
                or parsed.fragment or parsed.query or parsed.path not in ('', '/')
                or '//' in parsed.netloc):
            raise AccessDenied(_('Private callback must be fixed HTTPS origin without credentials.'))
        if (parsed.hostname is None or netloc != host or parsed.hostname.lower() in {
            'localhost', 'metadata.google.internal', '169.254.169.254',
        } or port is not None and not 1 <= port <= 65535):
            raise AccessDenied(_('Private callback hostname/host pin is required.'))
        return endpoint.rstrip('/'), raw_key


def operation_url(target, operation):
    if operation not in INTERACTION_OPERATIONS | {'catalog'}:
        raise AccessDenied(_('Unsupported private worker-service operation.'))
    endpoint, key = target
    return f'{endpoint}{SERVICE_WORKER_BASE}/{operation}', key


def _invoke_native_http(operation, target, envelope):
    url, key = operation_url(target, operation)
    body = _encode(envelope)
    headers = {
        'Content-Type': 'application/json', 'Accept': 'application/json',
        'X-Layi-Interaction-Signature': _signature(body, key), 'Connection': 'close',
    }
    http_request = urllib.request.Request(url, data=body, headers=headers, method='POST')
    ssl_context = ssl.create_default_context()
    ssl_context.minimum_version = ssl.TLSVersion.TLSv1_2
    opener = urllib.request.build_opener(_NoRedirect(), urllib.request.HTTPSHandler(context=ssl_context))
    try:
        with opener.open(http_request, timeout=TIMEOUT) as response:
            if response.status != 200 or response.geturl() != url:
                raise AccessDenied(_('Private broker denied the interaction.'))
            if response.headers.get_content_type() != 'application/json':
                raise AccessDenied(_('Broker response is not JSON.'))
            raw = response.read(MAX_BODY + 1)
            if not hmac.compare_digest(response.headers.get('X-Layi-Interaction-Signature', ''), _signature(raw, key)):
                raise AccessDenied(_('Broker response is not authenticated.'))
    except AccessDenied:
        raise
    except (urllib.error.URLError, urllib.error.HTTPError, OSError, ValueError, TimeoutError) as error:
        raise AccessDenied(_('Private interaction broker unavailable.')) from error
    return decode_reply(raw, MAX_BODY, operation, request_id=envelope.get('request_id'))


def _invoke_fixture_path():
    module, function = TEST_ADAPTER.rsplit(':', 1)
    callback = getattr(importlib.import_module(module), function, None)
    return callback


def _encode(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False).encode()


def _signature(body, key):
    return base64.urlsafe_b64encode(hmac.new(key, body, hashlib.sha256).digest()).decode().rstrip('=')


def decode_reply(raw, limit=MAX_BODY, operation=None, request_id=None):
    """Strict server-to-server response envelope; opaque labels remain plain text."""
    try:
        if not isinstance(raw, bytes) or len(raw) > limit:
            raise ValueError('oversized')
        value = json.loads(raw.decode('utf-8'))
    except (ValueError, UnicodeError, TypeError) as error:
        raise AccessDenied(_('Broker response is malformed.')) from error
    if isinstance(value, dict) and value.get('operation') == 'catalog':
        return decode_catalog(value, operation)
    if (not isinstance(value, dict) or set(value) != {
        'contract', 'operation', 'conversation_id', 'request_id', 'state', 'next_seq', 'messages',
        'labels', 'agent_uid', 'summary', 'parent_task', 'activities', 'attempt', 'pending_input', 'execution_state',
    } or value['contract'] != VERSION or (operation is not None and value['operation'] != operation)):
        raise AccessDenied(_('Broker response does not match this interaction operation.'))
    if value['operation'] not in {'open', 'send', 'cancel', 'history', 'current'} or value['state'] not in {
        'pending', 'active', 'pending_close', 'cancelled',
    } or not opaque_id(value['conversation_id']) or not uuid4(value['request_id']):
        raise AccessDenied(_('Broker response has invalid opaque IDs or state.'))
    if request_id is not None and value['request_id'] != request_id:
        raise AccessDenied(_('Broker response request ID does not match its request.'))
    if type(value['next_seq']) is not int or not 0 <= value['next_seq'] <= 2**31 - 1:
        raise AccessDenied(_('Broker sequence is out of bounds.'))
    if (type(value['attempt']) is not int or not 1 <= value['attempt'] <= 2**31 - 1):
        raise AccessDenied(_('Broker interaction attempt is invalid.'))
    if not uuid4(value['agent_uid']):
        raise AccessDenied(_('Broker worker identity must be a lowercase UUIDv4.'))
    if not isinstance(value.get('labels'), dict) or not isinstance(value['labels'].get('needsInput'), bool):
        raise AccessDenied(_('Broker labels must explicitly distinguish needs input from availability.'))
    if value['execution_state'] is not None and value['execution_state'] not in {
        'queued', 'running', 'waiting_on_user', 'succeeded', 'failed', 'stopped', 'pending_input', 'execution_outcome_unconfirmed',
    }:
        raise AccessDenied(_('Execution observation is unknown; do not map it to a ready state.'))
    if value['pending_input'] is not None and value['execution_state'] != 'waiting_on_user':
        raise AccessDenied(_('Only actual waiting_on_user can provide an exact pending input.'))
    value['summary'] = text(value['summary'], 20000)
    if isinstance(value['labels'], dict) and set(value['labels']).issubset({
        'title', 'memberLabel', 'worker_id', 'worker_name', 'worker_user_label', 'needsInput',
    }):
        labels = {}
        for key, item in value['labels'].items():
            if key == 'needsInput':
                labels[key] = item
            else:
                labels[key] = None if key == 'worker_user_label' and item is None else text(item, 200)
        if not {'worker_id', 'worker_name', 'worker_user_label', 'needsInput'}.issubset(labels):
            raise AccessDenied(_('Authorized worker display labels are required, not execution credentials.'))
    else:
        raise AccessDenied(_('Broker labels are out of bounds.'))
    value['parent_task'] = _parent_task(value['parent_task'], value['agent_uid'], value['attempt'])
    value['activities'] = _activities(value['activities'], value['next_seq'])
    value['pending_input'] = _pending_input(value['pending_input'] if 'pending_input' in value else None)
    if value['pending_input'] is not None and value['state'] != 'pending':
        raise AccessDenied(_('Pending-input identity requires pending state, not a success label.'))
    if labels['needsInput'] and value['pending_input'] is None and value['messages']:
        raise AccessDenied(_('Needs-input display requires actual observed input identity or question lineage.'))
    labels['needsInput'] = value['pending_input'] is not None
    if labels['needsInput'] and value['pending_input'] is None:
        raise AccessDenied(_('Waiting observation requires exact pending input lineage.'))
    if value['parent_task'] is None and value['pending_input'] is not None:
        raise AccessDenied(_('Pending worker input must retain exact parent task lineage.'))
    if value['parent_task'] is not None:
        # The task's opaque route and actual parent/run/job identity are the
        # broker's authority; clients never derive a target from these fields.
        value['parent_task'] = dict(value['parent_task'])
    if not isinstance(value['messages'], list) or len(value['messages']) > 100:
        raise AccessDenied(_('Broker history exceeds its bounded response.'))
    messages = []
    for message in value['messages']:
        if not isinstance(message, dict) or set(message) != {'seq', 'role', 'content', 'request_id'}:
            raise AccessDenied(_('Broker message envelope is invalid.'))
        if (type(message['seq']) is not int or not 0 < message['seq'] <= value['next_seq']
                or message['role'] != 'assistant' or message.get('request_id') is None):
            raise AccessDenied(_('Broker message role or sequence is invalid.'))
        if message['request_id'] is not None and not uuid4(message['request_id']):
            raise AccessDenied(_('Broker message request ID is invalid.'))
        messages.append({
            'seq': message['seq'], 'role': 'assistant', 'content': assistant_content(message['content']),
            'request_id': message['request_id'],
        })
    if messages != sorted(messages, key=lambda m: m['seq']) or len({m['seq'] for m in messages}) != len(messages):
        raise AccessDenied(_('Broker events must be strictly ordered and non-repeating.'))
    value['messages'] = messages
    value['labels'] = labels
    return value


def _parent_task(value, agent_uid, attempt):
    """Only an existing task/run/job association, never a made-up route target."""
    if value is None:
        return None
    if (not isinstance(value, dict) or set(value) != {'id', 'run_id', 'job_id', 'taskLink'}
            or not uuid4(value['id']) or not uuid4(value['run_id'])
            or (value['job_id'] is not None and (type(value['job_id']) is not int or not 1000 <= value['job_id'] <= 2**31 - 1))):
        raise AccessDenied(_('Parent task requires actual task/run lineage and an opaque link reference.'))
    route = value['taskLink']
    if (not isinstance(route, dict) or set(route) != {'path'}
            or not isinstance(path := route['path'], str) or len(path) > 512
            or not path.startswith('/') or path.startswith('//')
            or any(ord(c) < 33 or c == '#' for c in path)):
        raise AccessDenied(_('Parent task link is a broker-owned opaque relative path, not a URL target.'))
    parsed = urllib.parse.urlsplit(path)
    if parsed.scheme or parsed.netloc or parsed.fragment:
        raise AccessDenied(_('Parent task path may not select an external authority.'))
    return {
        'id': value['id'], 'run_id': value['run_id'], 'job_id': value['job_id'],
        'agent_uid': agent_uid, 'attempt': attempt, 'taskLink': {'path': path},
    }


def _pending_input(pending):
    if pending is None:
        return None
    if (not isinstance(pending, dict) or set(pending) != {'id', 'generation'}
            or not uuid4(pending['id'])
            or type(pending['generation']) is not int or not 1 <= pending['generation'] <= 2**31 - 1):
        raise AccessDenied(_('Pending input must have exact broker input identity and generation.'))
    return {'id': pending['id'], 'generation': pending['generation']}



def _activities(value, next_seq):
    if not isinstance(value, list) or len(value) > 100:
        raise AccessDenied(_('Broker activities exceed their bound.'))
    result = []
    for item in value:
        if not isinstance(item, dict) or not {'seq', 'label', 'summary'}.issubset(item):
            raise AccessDenied(_('Broker activities may have only safe labels and text summaries.'))
        item = {key: item[key] for key in ('seq', 'label', 'summary')}
        if type(item['seq']) is not int or not 0 < item['seq'] <= next_seq:
            raise AccessDenied(_('Broker activity sequence is invalid.'))
        result.append({'seq': item['seq'], 'label': text(item['label'], 200), 'summary': text(item['summary'], 20000)})
    if result != sorted(result, key=lambda item: item['seq']) or len({item['seq'] for item in result}) != len(result):
        raise AccessDenied(_('Broker activities must be ordered and non-repeating.'))
    return result


def assistant_content(value):
    """Raw role-specific broker content, not trusted HTML or arbitrary activity data."""
    if isinstance(value, str):
        return text(value, 20000)
    if isinstance(value, dict) and set(value).issubset({'type', 'text', 'name', 'title', 'status', 'id'}):
        return {key: text(item, 64 if key in {'type', 'id', 'status'} else 20000)
                for key, item in value.items()}
    if isinstance(value, list) and len(value) <= 100 and all(isinstance(item, dict) for item in value):
        return [assistant_content(item) for item in value]
    raise AccessDenied(_('Unsupported raw assistant message content.'))


def decode_catalog(value, operation):
    if (operation != 'catalog' or not isinstance(value, dict) or set(value) != {'contract', 'operation', 'workers'}
            or value['contract'] != VERSION or not isinstance(value['workers'], list)
            or len(value['workers']) > 100):
        raise AccessDenied(_('Broker catalog response does not match the bounded catalog operation.'))
    workers, worker_ids = [], set()
    required = {'workerId', 'displayName', 'needsInput'}
    allowed = required | {'shortRole', 'conversationStateCount'}
    for worker in value['workers']:
        if not isinstance(worker, dict) or not required.issubset(worker) or not set(worker).issubset(allowed):
            raise AccessDenied(_('Catalog exposes only approved worker display metadata.'))
        agent_uid = worker['workerId']
        if not uuid4(agent_uid) or agent_uid in worker_ids or worker['needsInput'] not in {True, None}:
            raise AccessDenied(_('Catalog worker identity or known needs-input metadata is invalid.'))
        worker_ids.add(agent_uid)
        if any(worker.get(key) is not None and not isinstance(worker.get(key), str) for key in ('shortRole',)):
            raise AccessDenied(_('Worker current-user label is not bounded text.'))
        row = {
            'agent_uid': agent_uid, 'worker_id': agent_uid,
            'worker_name': text(worker['displayName'], 200),
            'worker_user_label': text(worker.get('shortRole'), 200) if worker.get('shortRole') is not None else None,
        }
        if worker['needsInput'] is True:
            row['needs_input'] = True
        count = worker.get('conversationStateCount')
        if count is not None and (type(count) is not int or count < 1 or count > 100):
            raise AccessDenied(_('Recent-worker history count must be actual bounded metadata.'))
        if count:
            row['has_interaction_history'] = True
        if isinstance(worker.get('summary'), str):
            row['summary'] = text(worker['summary'], 20000)
        workers.append(row)
    return {'contract': VERSION, 'operation': 'catalog', 'workers': workers}


def text(value, limit):
    if not isinstance(value, str) or len(value.encode('utf-8')) > limit or any(ord(c) < 32 and c not in '\n\t\r' for c in value):
        raise AccessDenied(_('Broker plain-text field is out of bounds.'))
    return value
