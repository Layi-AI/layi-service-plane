# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
"""Versioned native transport contracts and immutable reference helpers.

This addon owns the versioned ODOO-WS-001 host binding and ThreadDescriptor
schema anchors. The external std.contractual authority must supply a registration
token and binding through the server-provisioned adapter below; these rows are
not evidence of an external authority call, worker execution or tenant isolation.
"""
import base64
import hashlib
import hmac
import json
import re
import uuid

from odoo import _, fields, models
from odoo.tools import config
from odoo.exceptions import AccessDenied

PROVIDER = 'odoo-community'
SOURCE_CONTRACT = 'layi.workspace.source-event.v1'
DELIVERY_CONTRACT = 'layi.workspace.delivery.v1'
CONTRACT_VERSION = 'ODOO-WS-001.native-v1'
DIGEST_NAMESPACE = uuid.UUID('a87d93d8-422b-43bf-80ef-e750347665b0')
SCOPES = {'direct', 'group', 'private', 'record'}
SCOPE_TYPES = {'channel', 'chat', 'group', 'record'}
UUID_RE = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}')
REFERENCE_RE = re.compile(r'[a-z][a-z0-9_.]+,[1-9][0-9]*')
MAX_BODY = 20000
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_BODIES = 50


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def digest(value):
    raw = value if isinstance(value, bytes) else canonical(value).encode('utf-8')
    return hashlib.sha256(raw).hexdigest()


def uuid4(value, field='id'):
    if not isinstance(value, str) or not UUID_RE.fullmatch(value):
        raise AccessDenied(_('%(field)s must be a lowercase UUIDv4.', field=field))
    return value


def ref(model, record_id):
    return f'{model},{record_id}'


def immutable_ref(model, record_id, revision, extra=None):
    return 'odoo://' + f'{model}/{record_id}/{revision}/{digest(extra or {})}'


def text(value, limit=MAX_BODY, required=False):
    if not isinstance(value, str) or len(value.encode('utf-8')) > limit or '\x00' in value:
        raise AccessDenied(_('Text is not valid bounded UTF-8.'))
    if required and not value.strip():
        raise AccessDenied(_('Content is required.'))
    return value


def signature(value, key):
    return hmac.new(key, canonical(value).encode('utf-8'), hashlib.sha256).hexdigest()


def validate_reference(reference, binding):
    required = {'envelope', 'referenceKey', 'paperclip', 'provider', 'providerIdentity', 'ankole', 'authorityRevision', 'causationId', 'operationId', 'observedAt'}
    if (not isinstance(reference, dict) or set(reference) != required or reference['envelope'] != 'layi.workspace.reference.v1'
            or not text(reference['referenceKey'], 512, True)
            or not isinstance(reference['paperclip'], dict) or set(reference['paperclip']) != {'companyId', 'projectId', 'issueId', 'runId', 'userId'}
            or not isinstance(reference['providerIdentity'], dict) or set(reference['providerIdentity']) != {'hostReference', 'conversationId', 'threadId', 'messageId', 'attachmentId'}
            or reference['provider'].get('system') != 'odoo'
            or reference['provider'].get('kind') != ('discuss.channel' if binding.is_channel else 'mail.thread')
            or set(reference['provider']) != {'system', 'kind', 'id'}
            or not isinstance(reference['provider'].get('id'), str)
            or reference['provider']['id'] != str(binding.record_id)
            or reference['providerIdentity']['threadId'] != binding.thread_id
            or not text(reference['providerIdentity']['conversationId'], 256, True)
            or reference['providerIdentity']['hostReference'] != (
                None if binding.is_channel else {'system': 'odoo', 'kind': binding.record_model, 'id': str(binding.record_id)})
            or any(reference['providerIdentity'][field] is not None for field in ('messageId', 'attachmentId'))
            or not isinstance(reference['paperclip']['issueId'], str)
            or type(reference['authorityRevision']) is not int or reference['authorityRevision'] < 1
            or reference['paperclip']['userId'] is not None and not isinstance(reference['paperclip']['userId'], str)):
        raise AccessDenied(_('Task44/46 must supply the exact current layi.workspace.reference.v1 thread binding.'))
    contract = binding.env['layi.native.contract'].current()
    if type(reference['paperclip']['companyId']) is not str or reference['paperclip']['companyId'] != contract.company_uuid:
        raise AccessDenied(_('The reference belongs to a different native company installation.'))
    project = reference['paperclip']['projectId']
    if project is not None and project != contract.project_uuid:
        raise AccessDenied(_('Reference project differs from the exact host installation context.'))
    if reference['paperclip']['projectId'] is not None:
        uuid4(reference['paperclip']['projectId'])
    if reference['paperclip']['runId'] is not None:
        uuid4(reference['paperclip']['runId'])
    for field in ('causationId', 'operationId', 'observedAt'):
        text(reference[field], 256, True)
    if not isinstance(reference['ankole'], dict) or set(reference['ankole']) != {'conversationId', 'jobId', 'version'}:
        raise AccessDenied(_('A distinct Ankole execution family is required for this delivery.'))
    for field in ('conversationId', 'jobId', 'version'):
        value = reference['ankole'][field]
        if value is not None and not text(value, 256, True):
            raise AccessDenied(_('Ankole references must be bounded distinct strings.'))
    return reference


class LayiNativeContract(models.Model):
    _name = 'layi.native.contract'
    _description = 'Versioned native host binding supplied by the standard contract authority'
    _install_unique = models.Constraint('UNIQUE(installation_id)', 'One binding per native installation.')
    _native_identity_unique = models.Constraint('UNIQUE(binding_id)', 'One immutable provider identity.')
    _native_contract_check = models.Constraint('CHECK(native_revision > 0)', 'A positive native revision is required.')
    binding_id = fields.Char(required=True, readonly=True)
    installation_id = fields.Char(required=True, readonly=True)
    workspace_uuid = fields.Char(required=True, readonly=True)
    database_uuid = fields.Char(required=True, readonly=True)
    application_uuid = fields.Char(required=True, readonly=True)
    company_uuid = fields.Char(required=True, readonly=True)
    project_uuid = fields.Char(readonly=True)
    company_id = fields.Many2one('res.company', required=True, readonly=True, ondelete='restrict')
    contract_version = fields.Char(required=True, readonly=True)
    authority_reference = fields.Char(required=True, readonly=True)
    authority_revision = fields.Integer(required=True, readonly=True)
    native_revision = fields.Integer(required=True, default=1, readonly=True)
    active = fields.Boolean(required=True, default=True, readonly=True)

    def std_contractual(self, authority_values):
        """Validate this addon's host-binding schema, not evidence of a remote authority."""
        required = {'installationId', 'workspaceId', 'databaseRef', 'applicationId',
                    'companyId', 'projectId', 'companyRowId', 'authorityReference',
                    'authorityRevision', 'contractVersion', 'bindingId'}
        if (not isinstance(authority_values, dict) or set(authority_values) != required
                or authority_values['contractVersion'] != CONTRACT_VERSION
                or any(not uuid4(authority_values.get(field)) for field in (
                    'installationId', 'workspaceId', 'databaseRef', 'applicationId', 'companyId', 'bindingId'))
                or (authority_values['projectId'] is not None and not uuid4(authority_values['projectId']))
                or type(authority_values['authorityRevision']) is not int
                or authority_values['authorityRevision'] < 1
                or not text(authority_values['authorityReference'], 512, True)):
            raise AccessDenied(_('The std.contractual native binding is incomplete or has an incompatible version.'))
        registration = config.get('layi_native_workspace.contract_authority_registration')
        if (self.env['ir.config_parameter'].sudo().get_str('layi_native_workspace.contract_registration_version') != CONTRACT_VERSION
                or not isinstance(registration, dict) or registration.get('contractVersion') != CONTRACT_VERSION
                or not isinstance(registration.get('authorityReference'), str)):
            raise AccessDenied(_('The versioned std.contractual authority adapter is not registered by the server provisioner.'))
        if any(authority_values[field] != registration.get(field) for field in (
                'installationId', 'workspaceId', 'databaseRef', 'applicationId', 'companyId',
                'projectId', 'companyRowId', 'authorityReference', 'authorityRevision', 'contractVersion')):
            raise AccessDenied(_('The supplied host binding differs from the registered std.contractual authority.'))
        return authority_values

    def bind(self, authority_values):
        values = self.std_contractual(authority_values)
        if not self.env.context.get('layi_native_contract_provisioned'):
            raise AccessDenied(_('Only the configured operator provisioner can bind a native provider installation.'))
        if type(values['companyRowId']) is not int or values['companyRowId'] < 1:
            raise AccessDenied(_('A concrete native company row in the registered scope is required.'))
        company = self.env['res.company'].browse(values['companyRowId']).exists()
        if len(company) != 1 or not company.layi_company_uuid or company.layi_company_uuid != values['companyId']:
            raise AccessDenied(_('The native company and approved workspace reference differ.'))
        current = self.search([('binding_id', '=', values['bindingId'])], limit=1)
        stored = {
            'installation_id': values['installationId'], 'workspace_uuid': values['workspaceId'],
            'database_uuid': values['databaseRef'], 'application_uuid': values['applicationId'],
            'company_uuid': values['companyId'], 'project_uuid': values['projectId'] or False,
            'company_id': company.id, 'contract_version': values['contractVersion'],
            'authority_reference': values['authorityReference'],
            'authority_revision': values['authorityRevision'], 'active': True,
        }
        if current and any(current[field] != value for field, value in stored.items()):
            raise AccessDenied(_('An immutable std.contractual native binding cannot be silently rebound.'))
        if type(values['authorityRevision']) is not int or values['authorityRevision'] < 1:
            raise AccessDenied(_('Native binding requires the configured operator-issued authority revision.'))
        row = current or self.create({'binding_id': values['bindingId'], **stored,
                                     'native_revision': values['authorityRevision']})
        if current and current.native_revision != values['authorityRevision']:
            raise AccessDenied(_('The native binding authority revision is stale or has changed unexpectedly.'))
        return row

    def current(self):
        company_uuid = self.env.company.sudo().layi_company_uuid
        if not company_uuid:
            raise AccessDenied(_('The active native company has no registered installation identity.'))
        rows = self.search([('active', '=', True), ('company_uuid', '=', company_uuid),
                            ('company_id', '=', self.env.company.id)], limit=2)
        if len(rows) != 1:
            raise AccessDenied(_('Exactly one active native installation binding for the current company is required.'))
        return rows

    def manifest(self):
        binding = self.current()
        return {
            'contract': CONTRACT_VERSION, 'provider': PROVIDER,
            'installationId': binding.installation_id, 'databaseRef': binding.database_uuid,
            'workspaceId': binding.workspace_uuid, 'applicationId': binding.application_uuid,
            'schema': 'installed', 'status': 'native-discussions-available',
            'features': {
                'discussions': ['direct', 'group', 'private', 'record'],
                'nativeModels': ['discuss.channel', 'mail.thread', 'mail.message', 'res.users', 'res.groups', 'ir.attachment'],
                'attachments': ['manifest', 'sha256', 'revision', 'bounded-read'],
                'events': ['message.created', 'message.updated', 'message.deleted', 'attachment.added', 'attachment.removed', 'member.joined', 'member.left', 'context.bound', 'record.changed'],
                'delivery': ['idempotent', 'committed', 'lease', 'receipt', 'replay', 'unknown'],
                'recordExtensions': list(self.env['layi.native.thread']._extension_manifest().values()),
                'signing': {'source': self.env['layi.native.events'].has_signing_key(), 'delivery': self.env['layi.native.delivery'].has_signing_key(),
                            'payloadDigest': 'sha256', 'bodyDigest': True},
                'encryption': {'enabled': False, 'atRest': 'not-established'},
            },
            'readiness': {
                'databaseSchema': True, 'nativeDiscussions': bool(self.env['ir.module.module'].search_count([('name', '=', 'mail'), ('state', '=', 'installed')])),
                'brandPresentation': 'layi_workspace_brand' in self.env.registry and bool(self.env['ir.module.module'].search_count([('name', '=', 'layi_workspace_brand'), ('state', '=', 'installed')])),
                'paperclipIntegration': False, 'workerExecution': False,
                'productionSSO': False, 'messageEncryption': False,
            },
            'unsupported': ['generic-orm', 'raw-database', 'remote-content-fetch', 'second-worker-scheduler'],
        }
