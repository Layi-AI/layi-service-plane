# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later

import base64
import hashlib
import hmac
import importlib
import json
import uuid
from types import SimpleNamespace
from collections.abc import Mapping

from odoo import _, api, fields, models
from odoo.exceptions import AccessDenied, ValidationError
from odoo.http import request
from odoo.tools import config


BINDING_VERSION = 'layi.odoo.trusted-binding.v1'
RECEIPT_BINDING_VERSION = 'layi.odoo.trusted-binding.v2'
KEY_PARAMETER = 'layi_crm_scope.binding_verification_key'
DIRECT_PROJECT = '00000000-0000-0000-0000-000000000000'


def application_secret(scope):
    # Private binary secret setter/read is deliberately not user supplied.
    return scope.env['ir.config_parameter'].sudo().get_str(KEY_PARAMETER, default='')


def uuid_string(value, field):
    if not isinstance(value, str):
        raise ValidationError(_('Invalid command: %(field)s must be a UUID.', field=field))
    try:
        parsed = uuid.UUID(value)
    except ValueError as error:
        raise ValidationError(_('Invalid command: %(field)s must be a UUID.', field=field)) from error
    if str(parsed) != value.lower() or parsed.version != 4:
        raise ValidationError(_('Invalid command: %(field)s must be a UUID.', field=field))
    return str(parsed)


def optional_project(value):
    return value if value is None else uuid_string(value, 'project_id')


def operation_envelope(envelope, operation):
    required = {
        'contract_version': 'layi.odoo.command.v1', 'contract_revision': 1,
        'command': operation,
    }
    if not isinstance(envelope, Mapping):
        raise ValidationError(_('Invalid command: exact v1 command schema required.'))
    allowed = set(required) | {
        'id', 'operation_id', 'request_id', 'database_ref', 'company_id', 'project_id',
        'agent_id', 'task_id', 'expected_authority_revision', 'body',
    }
    if not isinstance(envelope, Mapping) or set(envelope) != allowed:
        return normalize_operation_envelope(envelope, operation)
    if any(envelope[field] != value for field, value in required.items()):
        raise ValidationError(_('Invalid command version or operation.'))
    ids = dict(envelope, _external_command=dict(envelope))
    for field in (
        'id', 'operation_id', 'request_id', 'database_ref',
        'company_id', 'agent_id', 'task_id',
    ):
        ids[field] = uuid_string(envelope[field], field)
    revision = envelope['expected_authority_revision']
    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
        raise ValidationError(_('Invalid command: positive authority revision required.'))
    ids['project_id'] = optional_project(envelope['project_id'])
    ids['body'] = envelope['body']
    if not isinstance(ids['body'], dict):
        raise ValidationError(_('Invalid command: bounded JSON object body required.'))
    ids.update({
        'legacy_v1': True, 'application_binding_id': None, 'service_binding_id': None,
        'actor': {'actor_class': 'human', 'actor_id': ids['agent_id']},
        'origin': None,
        'requested_operation': {
            'name': ids['command'], 'operator_company_id': ids['company_id'],
            'project_id': ids['project_id'],
        },
    })
    return ids


def normalize_actor(value):
    if not isinstance(value, Mapping) or set(value) - {'actor_class', 'actor_id', 'agent_id'} or not {'actor_class', 'actor_id'} <= set(value):
        raise ValidationError(_('Invalid command: exact actor schema required.'))
    if value['actor_class'] not in {'human', 'worker'} or not isinstance(value['actor_id'], str) or not value['actor_id'].strip() or len(value['actor_id']) > 500 or value['actor_id'] != value['actor_id'].strip():
        raise ValidationError(_('Invalid command: trustworthy actor identity required.'))
    actor = {'actor_class': value['actor_class'], 'actor_id': value['actor_id']}
    if 'agent_id' in value:
        actor['agent_id'] = uuid_string(value['agent_id'], 'agent_id')
    if (value['actor_class'] == 'human') == ('agent_id' in actor):
        raise ValidationError(_('Invalid command: worker actor and agent identity must agree.'))
    return actor


def normalize_origin(value):
    if value is None:
        return None
    if not isinstance(value, Mapping) or set(value) != {'task_id', 'run_id', 'job_id'}:
        raise ValidationError(_('Invalid command: exact origin schema required.'))
    values = {field: uuid_string(value[field], field) for field in ('task_id', 'run_id')}
    if isinstance(value['job_id'], str) and value['job_id'].isdigit() and int(value['job_id']) > 0:
        values['job_id'] = value['job_id']
    else:
        values['job_id'] = uuid_string(value['job_id'], 'job_id')
    return values


def external_operation_envelope(command):
    return command['_external_command']


def normalize_operation_envelope(envelope, operation):
    fields = {
        'contract_version', 'contract_revision', 'id', 'request_id', 'operation_id',
        'application_binding_id', 'service_binding_id', 'database_ref',
        'expected_authority_revision', 'command', 'company_id', 'project_id',
        'requested_operation', 'actor', 'origin', 'body',
    }
    if not isinstance(envelope, Mapping) or set(envelope) != fields or any(
        envelope[field] != value for field, value in (
            ('contract_version', 'layi.odoo.command.v1'), ('contract_revision', 1), ('command', operation),
        )
    ):
        raise ValidationError(_('Invalid command: exact extended v1 command schema required.'))
    command = {field: uuid_string(envelope[field], field) for field in (
        'id', 'request_id', 'operation_id', 'application_binding_id', 'service_binding_id',
        'database_ref', 'company_id',
    )}
    # Invocation command, approved customer request and native operation have
    # distinct lineage. The signed operation authority binds all three.
    command.update({
        '_external_command': dict(envelope),
        'contract_version': envelope['contract_version'], 'contract_revision': 1,
        'command': operation, 'project_id': optional_project(envelope['project_id']),
        'actor': normalize_actor(envelope['actor']), 'origin': normalize_origin(envelope['origin']),
        'body': envelope['body'], 'legacy_v1': False,
    })
    if (command['actor']['actor_class'] == 'worker') != (command['origin'] is not None):
        raise ValidationError(_('Invalid command: worker origin must be explicit; humans cannot claim runs.'))
    revision = envelope['expected_authority_revision']
    if isinstance(revision, bool) or not isinstance(revision, int) or not 1 <= revision <= 2147483647:
        raise ValidationError(_('Invalid command: positive authority revision required.'))
    command['expected_authority_revision'] = revision
    requested = envelope['requested_operation']
    if not isinstance(requested, Mapping) or set(requested) != {'name', 'operator_company_id', 'project_id'}:
        raise ValidationError(_('Invalid command: exact requested operation required.'))
    expected = {'name': operation, 'operator_company_id': command['company_id'], 'project_id': command['project_id']}
    normalized = {
        'name': requested['name'], 'operator_company_id': uuid_string(requested['operator_company_id'], 'operator_company_id'),
        'project_id': optional_project(requested['project_id']),
    }
    if normalized != expected or not isinstance(command['body'], dict):
        raise ValidationError(_('Invalid command: operation or bounded JSON body mismatch.'))
    command['requested_operation'] = normalized
    return command


def trusted_claim(command, registry_ref):
    """Coordinate canonical compact bytes for the entire v1 envelope plus ref.

    Middleware obtains no scope from the payload. It resolves that exact command
    against its current registry grant and then emits:
      {"v": "layi.odoo.trusted-binding.v1", "registry_ref": "<uuid4>",
       "sha256": "<hex SHA-256(compact command bytes)>"}.sig
    sig = base64url(unsigned HMAC-SHA256-of-that-JSON compact bytes).
    Trusted server config supplies a >=32 byte base64 verifier key at
    `ir.config_parameter layi_crm_scope.binding_verification_key` (fixture only).
    Then this module emits its context solely from its server-resolved registry.
    """
    blob = json.dumps({
        'v': BINDING_VERSION, 'registry_ref': registry_ref,
        'sha256': hashlib.sha256(json.dumps(command, separators=(',', ':')).encode()).hexdigest(),
    }, separators=(',', ':')).encode()
    return blob


class LayiScopeRegistry(models.Model):
    """Boundary for coordinator's authoritative registry, not a live service.

    ``resolve_binding(envelope, registry_ref) -> dict | None`` in addon
    ``layi_crm_scope_registry`` must return exactly this current mirror tuple:
    registry_ref, db_uuid, company_uuid, project_uuid (null only direct), actor_id,
    authority_revision. Match opaque registry_ref + current DB, exact project /
    company / operation-scoped actor, named operation and CURRENT epoch revision;
    return deny for missing/mismatch/revoked/stale. No project or user-derived
    project-only fallback. The optional normalized project is null in v1;
    preserve null (not a synthetic project UUID) in registry result. All receipt
    arbitration consults resolver again, so server's replay is validated current.
    """

    _name = 'layi.scope.registry'
    _description = 'Exact scoped-binding mirror/resolved fixtures only'
    _rec_name = 'registry_ref'
    _registry_ref_uniq = models.Constraint(
        'UNIQUE(registry_ref, operation)', 'Registry reference and named operation must be unique.',
    )

    registry_ref = fields.Char(required=True, index=True, readonly=True)
    db_uuid = fields.Char(required=True, index=True, readonly=True)
    company_uuid = fields.Char(required=True, index=True, readonly=True)
    project_uuid = fields.Char(index=True)
    actor_id = fields.Char(required=True, index=True, readonly=True)
    application_id = fields.Char(index=True)
    service_id = fields.Char(index=True)
    service_key = fields.Selection([('sales', 'Sales'), ('marketing', 'Marketing')], default='sales')
    actor_class = fields.Selection([('human', 'Human'), ('worker', 'Worker')], default='human')
    actor_agent_id = fields.Char()
    origin = fields.Json()
    raw_command = fields.Json()
    authority_revision = fields.Integer(required=True, readonly=True, default=1)
    binding_type = fields.Selection([
        ('direct_company', 'Direct company, no Paperclip delegated project'),
        ('reseller_project', 'Reseller service with delegated Paperclip project'),
    ], required=True, readonly=True)
    revoked = fields.Boolean(default=False, readonly=True)
    operation = fields.Selection(selection=[
        ('crm.contacts.read', 'Read contacts'),
        ('crm.opportunities.create', 'Create opportunity'),
        ('crm.attachments.read', 'Read exact scoped document attachment'),
        ('crm.results.release', 'Release exact worker artifact revision'),
    ], required=True)

    def _decode_receipt_binding(self, payload):
        if not isinstance(payload, str) or len(payload) > 65536 or '.' not in payload:
            raise AccessDenied(_('Missing receipt binding.'))
        data, signature = payload.rsplit('.', 1)
        try:
            key = base64.b64decode(application_secret(self), validate=True)
            claims = json.loads(data)
            if len(key) < 32 or not isinstance(claims, dict) or set(claims) != {'v', 'registry_ref', 'command'}:
                raise ValueError('bad claim keys')
            expected = base64.urlsafe_b64encode(hmac.new(key, data.encode(), hashlib.sha256).digest()).decode().rstrip('=')
            if not hmac.compare_digest(signature, expected) or claims['v'] != RECEIPT_BINDING_VERSION:
                raise ValueError('bad binding signature')
            raw = claims['command']
            registry_ref = uuid_string(claims['registry_ref'], 'registry_ref')
            command = operation_envelope(raw, raw['command'])
            return command, registry_ref, hashlib.sha256(json.dumps(raw, separators=(',', ':')).encode()).hexdigest()
        except (ValueError, TypeError, KeyError, ValidationError, json.JSONDecodeError) as error:
            raise AccessDenied(_('Invalid receipt binding signature/admission.')) from error

    def _decode_binding(self, command, payload, body_digest):
        if not isinstance(payload, str) or len(payload) > 4096 or '.' not in payload:
            raise AccessDenied(_('Missing trusted binding.'))
        if payload.count('.') == 2 and not command.get('legacy_v1'):
            raise AccessDenied(_('Use the authenticated service-operation gateway.'))
        data, signature = payload.rsplit('.', 1)
        try:
            # Local test registry is the narrow server-side trust-injection point.
            # A production resolver replaces this with its own trusted signature
            # verification, never user-supplied config/project power.
            key = application_secret(self)
        except Exception as error:
            raise AccessDenied(_('Trusted binding verifier unavailable.')) from error
        try:
            key = base64.b64decode(key, validate=True)
            claims = json.loads(data)
            if not isinstance(claims, dict) or set(claims) != {'v', 'registry_ref', 'sha256'}:
                raise ValueError('bad binding claim keys')
            signature = payload.rsplit('.', 1)[1]
            expected = base64.urlsafe_b64encode(hmac.new(key, data.encode(), hashlib.sha256).digest()).decode().rstrip('=')
            if len(key) < 32 or not hmac.compare_digest(signature, expected):
                raise ValueError('bad binding signature')
            digest = hashlib.sha256(
                json.dumps(external_operation_envelope(command), separators=(',', ':')).encode()
            ).hexdigest()
            if not hmac.compare_digest(str(claims['sha256']), digest) or (
                claims['v'] != BINDING_VERSION or claims['sha256'] != body_digest
            ):
                raise ValueError('bad binding payload digest')
            return uuid_string(claims['registry_ref'], 'registry_ref')
        except (ValueError, TypeError, KeyError, ValidationError, json.JSONDecodeError) as error:
            raise AccessDenied(_('Invalid trusted binding signature/admission.')) from error

    def _resolve_admission(self, command, payload, body_digest, registry_ref=None):
        from odoo.addons.layi_service_operation_registry.registry import supported
        if not supported(command.get('command')):
            raise AccessDenied(_('Unknown service operation.'))
        if registry_ref is None:
            registry_ref = self._decode_binding(command, payload, body_digest)
        adapter = config.get('layi_crm_scope_registry_adapter')
        if adapter:
            if adapter != 'odoo.addons.layi_crm_scope_registry.registry:resolve_binding':
                raise AccessDenied(_('Unauthorized registry adapter.'))
            try:
                resolver = getattr(importlib.import_module(adapter.split(':')[0]), 'resolve_binding')
            except (ImportError, AttributeError) as error:
                raise AccessDenied(_('Authoritative registry adapter unavailable.')) from error
            result = resolver(dict(command), registry_ref)
            if not isinstance(result, dict):
                raise AccessDenied(_('Authoritative registry denied binding.'))
            base_fields = {'registry_ref', 'db_uuid', 'company_uuid', 'project_uuid', 'actor_id', 'authority_revision', 'binding_type'}
            extension = {key: result.get(key) for key in ('application_id', 'service_id', 'service_key', 'actor_class', 'actor_agent_id', 'origin', 'raw_command')}
            binding_type = result.get('binding_type')
            command_project = command.get('project_id')
            if binding_type not in {'direct_company', 'reseller_project'} or any((
                binding_type == 'direct_company' and (result.get('project_uuid') is not None or command_project is not None),
                binding_type == 'reseller_project' and (result.get('project_uuid') != command_project or command_project is None),
            )):
                raise AccessDenied(_('Registry binding type/delegated project mismatch.'))
            expected = {
                'registry_ref': registry_ref, 'db_uuid': command['database_ref'],
                'company_uuid': command['company_id'], 'project_uuid': command_project,
                'actor_id': command.get('agent_id', command['actor']['actor_id']),
                'authority_revision': command['expected_authority_revision'], 'binding_type': binding_type,
            }
            if set(result) - base_fields - set(extension) or any(result.get(key) != value for key, value in expected.items()):
                raise AccessDenied(_('Missing/mismatch/revoked/stale registry authority.'))
            trust = self._trusted_metadata(command, result if command['legacy_v1'] else extension)
            return result | trust
        if not config.get('layi_crm_scope_fixture_registry'):
            raise AccessDenied(_('Authoritative Paperclip registry is not configured.'))
        registry = self.search([('registry_ref', '=', registry_ref), ('operation', '=', command['command'])])
        if len(registry) != 1:
            raise AccessDenied(_('Registry binding missing.'))
        if registry.revoked or registry.operation != command['command'] or any((
            registry.db_uuid != command['database_ref'], registry.company_uuid != command['company_id'],
            (registry.project_uuid or None) != command['project_id'],
            registry.actor_id != (command['agent_id'] if command['legacy_v1'] else command['actor']['actor_id']),
            registry.authority_revision != command['expected_authority_revision'],
            registry.binding_type == 'reseller_project' and not registry.project_uuid,
            registry.binding_type == 'direct_company' and bool(registry.project_uuid),
        )):
            raise AccessDenied(_('Missing/mismatch/revoked/stale registry authority.'))
        return {
            'registry_ref': registry.registry_ref, 'db_uuid': registry.db_uuid,
            'company_uuid': registry.company_uuid, 'project_uuid': registry.project_uuid or None,
            'actor_id': registry.actor_id, 'authority_revision': registry.authority_revision,
            'binding_type': registry.binding_type, **self._trusted_metadata(command, registry),
        }

    def _trusted_metadata(self, command, registry):
        keys = {'application_id', 'service_id', 'service_key', 'actor_class', 'actor_agent_id', 'origin', 'raw_command'}
        try:
            if isinstance(registry, Mapping):
                if set(registry) - keys or registry.get('service_key', 'sales') not in {'sales', 'marketing', 'communication'} or registry.get('actor_class', 'human') not in {'human', 'worker'}:
                    raise ValueError('invalid trusted projection')
                values = {
                    'application_id': registry.get('application_id'), 'service_id': registry.get('service_id'),
                    'service_key': registry.get('service_key', 'sales'), 'actor_class': registry.get('actor_class', 'human'),
                    'actor_agent_id': registry.get('actor_agent_id') or None,
                    'origin': registry.get('origin') or None, 'raw_command': registry.get('raw_command'),
                    'actor_id': command.get('agent_id', command['actor']['actor_id']),
                }
            else:
                values = {key: registry[key] for key in keys}
                values.update(
                    actor_id=registry.actor_id,
                    actor_agent_id=registry.actor_agent_id or None,
                    origin=registry.origin or None,
                )
        except (AttributeError, TypeError, ValueError) as error:
            raise AccessDenied(_('Invalid registry trust projection.')) from error
        registry = SimpleNamespace(**values)
        if command['legacy_v1']:
            if registry.application_id or registry.service_id or registry.service_key not in (False, 'sales'):
                raise AccessDenied(_('Legacy binding cannot assert an application/service identity.'))
            return {
                'application_binding_id': None, 'service_binding_id': None,
                'service_key': 'sales', 'actor': {'actor_class': 'human', 'actor_id': registry.actor_id}, 'origin': None,
            }
        try:
            actor = normalize_actor(registry.raw_command['actor'])
            origin = normalize_origin(registry.raw_command['origin'])
        except (KeyError, TypeError, ValidationError) as error:
            raise AccessDenied(_('Registry did not validate actor and operation origin.')) from error
        from odoo.addons.layi_service_operation_registry.registry import service_for_operation
        if registry.service_key != service_for_operation(command['command'], legacy=command['legacy_v1']) or any((
            registry.application_id != command['application_binding_id'],
            registry.service_id != command['service_binding_id'], registry.actor_class != actor['actor_class'],
            registry.actor_agent_id != actor.get('agent_id'), (registry.origin or None) != origin,
            registry.raw_command != command['_external_command'],
        )):
            raise AccessDenied(_('Binding actor, origin or service lineage does not match.'))
        return {
            'application_binding_id': registry.application_id, 'service_binding_id': registry.service_id,
            'service_key': registry.service_key, 'actor': actor, 'origin': origin,
            'raw_command': registry.raw_command,
        }

    def _authorize(self, envelope, payload, operation, body_digest, registry_ref=None):
        if self.env.su or not self.env.user.active or self.env.user.share:
            raise AccessDenied(_('A dedicated active internal service user is required.'))
        registry = self._resolve_admission(envelope, payload, body_digest, registry_ref=registry_ref)
        raw_command = registry.get('raw_command')
        if not envelope['legacy_v1'] and (
            not isinstance(raw_command, Mapping)
            or raw_command.get('expected_authority_revision') != registry['authority_revision']
        ):
            raise AccessDenied(_('Invalid registry authority epoch.'))
        if not self.env.uid or self.env.su or not self.env.user.active or self.env.user.share:
            raise AccessDenied(_('A dedicated active internal service user is required.'))
        if not self.env.user.has_group('layi_crm_scope.group_layi_crm_service'):
            raise AccessDenied(_('Service operation role is missing.'))
        service_uid = getattr(request, 'layi_controller_service_uid', None) if request else None
        if service_uid is None and config.get('layi_crm_scope_fixture_registry'):
            service_uid = self.env.uid  # internal admin test fixture bootstrap only
        if self.env.uid != service_uid:
            raise AccessDenied(_('Service authentication identity mismatch or no bound transport.'))
        company = self.env['res.company'].search([('layi_company_uuid', '=', envelope['company_id'])])
        if len(company) != 1 or company != self.env.user.company_id or company != self.env.company:
            raise AccessDenied(_('Service user company does not match registry.'))
        context = {
            'lang': self.env.user.lang or 'en_US', 'allowed_company_ids': company.ids,
            'layi_scope_active': True, 'layi_registry_ref': registry['registry_ref'],
            'layi_binding_type': registry['binding_type'],
            'layi_customer_project_id': registry['project_uuid'],
            'layi_company_uuid': registry['company_uuid'], 'layi_company_numeric_id': company.id,
            'layi_actor_id': registry['actor_id'], 'layi_application_binding_id': registry.get('application_binding_id'),
            'layi_service_binding_id': registry.get('service_binding_id'), 'layi_service_key': registry.get('service_key', 'sales'),
            'layi_operation_registration_id': getattr(request, 'layi_native_operation_registration_id', None) if request else None,
            'layi_raw_command': registry.get('raw_command'),
            'layi_actor': registry.get('actor', {'actor_class': 'human', 'actor_id': registry['actor_id']}),
            'layi_origin': registry.get('origin'), 'layi_operation_revision': envelope['expected_authority_revision'],
            'layi_authority_revision': registry['authority_revision'],
        }
        scoped = self.with_context(context, prefetch_fields=False).with_company(company)
        return scoped, registry
