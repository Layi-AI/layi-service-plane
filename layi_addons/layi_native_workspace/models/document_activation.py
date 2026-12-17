# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
"""Explicit authorized native document registration, immutable generations, withdrawal."""
import base64
import hashlib
import hmac
import uuid
from odoo import _, api, fields, models
from odoo.exceptions import AccessDenied
from odoo.tools import config
from .contracts import canonical, digest, uuid4

IDENTITY_FIELDS = {
    'contractVersion', 'installationId', 'authorityReference', 'authorityRevision',
    'companyId', 'projectId', 'nativeProjectId', 'databaseRef', 'applicationId',
    'serviceBindingId', 'registeredSourceId', 'threadId', 'nativeMessageId',
    'attachmentId', 'token',
}
SOURCE_FIELDS = ('company_id', 'project_id', 'service_binding_id', 'native_database_ref',
                 'native_thread_id', 'native_message_id', 'native_attachment_id',
                 'authority_revision', 'authority_reference')


class DocumentWithdrawal(AccessDenied):
    """An immutable registered source is genuinely lost, not merely unreadable."""


class LayiNativeSourceAuthorization(models.Model):
    _name = 'layi.native.source.authorization'
    _inherit = 'layi.native.source.mutation.guard'
    _description = 'Explicit document registration; ordinary API access is read-only'
    _source_unique = models.Constraint('UNIQUE(registered_source_id)', 'Source identity is immutable.')
    _request_unique = models.Constraint('UNIQUE(registration_request_id)', 'Registration request is unique.')

    registration_request_id = fields.Char(required=True, readonly=True)
    registered_source_id = fields.Char(required=True, readonly=True)
    company_id = fields.Char(required=True, readonly=True)
    project_id = fields.Char(required=True, readonly=True)
    service_binding_id = fields.Char(required=True, readonly=True)
    native_database_ref = fields.Char(required=True, readonly=True)
    native_thread_id = fields.Char(required=True, readonly=True)
    native_message_id = fields.Integer(required=True, readonly=True)
    native_attachment_id = fields.Integer(required=True, readonly=True)
    authority_revision = fields.Integer(required=True, readonly=True)
    authority_reference = fields.Char(required=True, readonly=True)
    attachment_revision = fields.Char(readonly=True)
    document_name = fields.Char(required=True, readonly=True)
    native_revision = fields.Integer(default=0, required=True, readonly=True)
    host_generation = fields.Integer(default=0, required=True, readonly=True)
    withdrawn = fields.Boolean(default=False, required=True, readonly=True)
    active = fields.Boolean(default=True, required=True, readonly=True)
    activation_intent_id = fields.Char(readonly=True)
    activation_intent_hash = fields.Char(readonly=True)


class LayiNativeSourceGeneration(models.Model):
    _name = 'layi.native.source.generation'
    _inherit = 'layi.native.source.mutation.guard'
    _description = 'Immutable source generation, preserved bytes and eventual receipt'
    _request_unique = models.Constraint('UNIQUE(generation_id)', 'Generation request is immutable.')
    _host_unique = models.Constraint('UNIQUE(authorization_id, host_generation)', 'Host generation is immutable.')
    _learning_unique = models.Index('(authorization_id, native_revision) WHERE native_revision > 0')
    _reserved_unique = models.Constraint('UNIQUE(authorization_id, reserved_native_revision)', 'One request owns one revision.')
    _operation_unique = models.Constraint('UNIQUE(operation_id)', 'Brain correlation belongs to one immutable generation.')

    authorization_id = fields.Many2one('layi.native.source.authorization', required=True, ondelete='restrict', readonly=True)
    generation_id = fields.Char(required=True, readonly=True)
    operation_id = fields.Char(required=True, readonly=True)
    request_hash = fields.Char(required=True, readonly=True)
    host_generation = fields.Integer(required=True, readonly=True)
    native_revision = fields.Integer(default=0, required=True, readonly=True)
    reserved_native_revision = fields.Integer(default=0, required=True, readonly=True)
    attachment_revision = fields.Char(required=True, readonly=True)
    document_name = fields.Char(required=True, readonly=True)
    withdrawn = fields.Boolean(default=False, required=True, readonly=True)
    document_bytes = fields.Text(readonly=True)
    document_mimetype = fields.Char(readonly=True)
    event_json = fields.Json()
    result_json = fields.Json()


class LayiNativeDocumentAuthorization(models.AbstractModel):
    _name = 'layi.native.document.authorization'
    _description = 'Signed finite host document facade; not an ORM proxy'

    def _key(self):
        try:
            key = base64.b64decode(config.get('layi_native_workspace.document_authorization_key', ''), validate=True)
        except (ValueError, TypeError):
            key = b''
        if len(key) < 32:
            raise AccessDenied(_('Document activation requires its distinct registered signing secret.'))
        return key

    def validate(self, raw):
        if not isinstance(raw, dict) or set(raw) != IDENTITY_FIELDS:
            raise AccessDenied(_('Exact document authority graph is required.'))
        for field in ('installationId', 'companyId', 'projectId', 'databaseRef', 'applicationId',
                      'serviceBindingId', 'registeredSourceId', 'threadId'):
            uuid4(raw[field], field)
        if raw['nativeProjectId'] is not None:
            uuid4(raw['nativeProjectId'], 'nativeProjectId')
        if (raw['contractVersion'] != 'ODOO-WS-001.native-v1'
                or not isinstance(raw['authorityReference'], str) or not 1 <= len(raw['authorityReference']) <= 512
                or type(raw['authorityRevision']) is not int or raw['authorityRevision'] < 1
                or type(raw['nativeMessageId']) is not int or raw['nativeMessageId'] < 1
                or type(raw['attachmentId']) is not int or raw['attachmentId'] < 1):
            raise AccessDenied(_('Native authority/attachment identity is invalid.'))
        contract = self.env['layi.native.contract'].current()
        expected = {
            'contractVersion': 'ODOO-WS-001.native-v1', 'installationId': contract.installation_id,
            'authorityReference': contract.authority_reference, 'authorityRevision': contract.authority_revision,
            'companyId': contract.company_uuid, 'projectId': raw['projectId'],
            'nativeProjectId': contract.project_uuid or None, 'databaseRef': contract.database_uuid,
            'applicationId': contract.application_uuid, 'serviceBindingId': raw['serviceBindingId'],
            'registeredSourceId': raw['registeredSourceId'], 'threadId': raw['threadId'],
            'nativeMessageId': raw['nativeMessageId'], 'attachmentId': raw['attachmentId'],
        }
        authority = config.get('layi_native_workspace.contract_authority_registration')
        if not isinstance(authority, dict) or any(raw[field] != expected[field] for field in expected):
            raise AccessDenied(_('Document graph is not the current registered native/customer authority.'))
        if raw['nativeProjectId'] != authority.get('projectId'):
            raise AccessDenied(_('Native installation project differs from its registered source authority.'))
        if not isinstance(raw['token'], str) or not hmac.compare_digest(
                raw['token'], hmac.new(self._key(), canonical(expected).encode(), 'sha256').hexdigest()):
            raise AccessDenied(_('Document source authorization is not the signed registered graph.'))
        return expected

    def _model(self, name, values, request):
        verified = self.validate(values)
        proof = hmac.new(self._key(), canonical(verified).encode(), 'sha256').hexdigest()
        return self.env[name].sudo().with_context(
            layi_native_source_command=values,
            layi_native_source_guard=proof, layi_native_source_request_id=request,
        )

    def _source(self, values):
        rows = self.env['layi.native.source.authorization'].search([
            ('registered_source_id', '=', values['registeredSourceId']),
        ], limit=2)
        if len(rows) != 1:
            return rows
        # Intentionally no sudo: ordinary current native worker can read only its authorized sources.
        for stored, external in zip(SOURCE_FIELDS, ('companyId', 'projectId', 'serviceBindingId', 'databaseRef',
                                                    'threadId', 'nativeMessageId', 'attachmentId',
                                                    'authorityRevision', 'authorityReference')):
            if rows[stored] != values[external]:
                raise AccessDenied(_('Registered source graph may not be rebound.'))
        return rows

    def _lock(self, values):
        self.env.cr.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))',
                            (f'native-document:{values["registeredSourceId"]}',))

    def _attachment(self, values):
        binding = self.env['layi.native.binding'].search([
            ('thread_id', '=', values['threadId']),
        ], limit=1)
        if len(binding) != 1 or not binding.active:
            raise DocumentWithdrawal(_('The registered native thread is lost.'))
        # Existence of the formerly authorized host records is deliberately distinct
        # from ACL denial. The same DB and thread identity are never rebound.
        native = self.env[binding.record_model].sudo().browse(binding.record_id)
        attachment = self.env['ir.attachment'].sudo().browse(values['attachmentId'])
        message = self.env['mail.message'].sudo().browse(values['nativeMessageId'])
        if not native.exists() or not attachment.exists() or not message.exists():
            raise DocumentWithdrawal(_('The registered host record or attachment is lost.'))
        self.env['layi.native.thread'].binding_by_id(values['threadId'])
        messages = self.env['mail.message'].search([
            ('id', '=', values['nativeMessageId']), ('model', '=', binding.record_model),
            ('res_id', '=', binding.record_id), ('message_type', 'in', ['comment', 'email']),
        ], limit=1)
        if len(messages) != 1:
            raise AccessDenied(_('The host message is inaccessible to the current ordinary worker.'))
        self.env['layi.native.binding'].for_message(messages)
        if attachment not in messages.attachment_ids:
            raise DocumentWithdrawal(_('The registered attachment no longer belongs to its immutable message.'))
        attachment.check_access('read')
        return attachment, self.env['layi.native.events'].attachment_manifest(attachment, binding=binding)

    def _document_text(self, attachment):
        if not attachment or attachment.mimetype not in {'text/plain', 'text/markdown', 'text/csv'}:
            raise AccessDenied(_('Only nonempty bounded text, Markdown and CSV can be learned.'))
        raw = bytes(attachment.raw)
        if len(raw) > 32_768:
            raise AccessDenied(_('Document learning is limited to 32 KiB UTF-8.'))
        try:
            text = raw.decode('utf-8')
        except UnicodeDecodeError as error:
            raise AccessDenied(_('Document learning requires valid UTF-8 text.')) from error
        if '\x00' in text:
            raise AccessDenied(_('NUL bytes are not supported document content.'))
        if not text:
            raise AccessDenied(_('Empty documents cannot be learned.'))
        if not attachment.name or '/' in attachment.name or '\\' in attachment.name or len(attachment.name) > 200:
            raise AccessDenied(_('A canonical document name of at most 200 characters is required.'))
        return text

    def _snapshot(self, source, generation):
        return self._identity(source, revision=generation.reserved_native_revision,
                              attachment_revision=generation.attachment_revision,
                              name=generation.document_name) | {
            'generationId': generation.generation_id, 'hostGeneration': generation.host_generation,
            'operationId': generation.operation_id, 'requestHash': generation.request_hash,
            'withdrawn': generation.withdrawn,
        }

    @staticmethod
    def _request_hash(request_id, raw):
        signature = raw.get('transportV2', {})
        return hashlib.sha256(canonical({'contract': 'layi.workspace.delivery.v1', 'operation': 'activate_document',
                                         'requestId': request_id, 'authorization': raw.get('authorization', raw)}).encode('utf-8')).hexdigest()

    def _source_activation(self, raw):
        """Independent outer transport authentication, separate from document registration."""
        if self.env.context.get('layi_marketing_native_user'):
            raise AccessDenied(_('Direct human Marketing authority is not delegated document registration.'))
        if not self.env.context.get('layi_native_admit_execution'):
            raise AccessDenied(_('Document activation requires the registered native service invocation.'))
        if self.env.user.has_group('layi_marketing_workspace.group_layi_marketing_operator'):
            raise AccessDenied(_('The direct-company Marketing human cannot activate delegated Brain sources.'))
        if not self.env.user.has_group('layi_native_workspace.group_layi_native_operator'):
            raise AccessDenied(_('Document activation requires the registered ordinary native worker.'))
        try:
            encoded = base64.b64decode(config.get('layi_native_workspace.transport_signing_key', ''), validate=True)
        except (ValueError, TypeError):
            encoded = b''
        if len(encoded) < 32:
            raise AccessDenied(_('The installed native service transport credential is unavailable.'))
        return encoded

    def _transport(self, request_id, raw):
        if not isinstance(raw, dict) or set(raw) != {'contract', 'operation', 'requestId', 'authorization', 'transportV2'}:
            raise AccessDenied(_('The versioned document command must carry its outer signed replay facts.'))
        if request_id != raw['requestId'] or raw['operation'] not in {'activate_document', 'synchronize_document'}:
            raise AccessDenied(_('Document invocation identity is inconsistent.'))
        proof = raw['transportV2']
        if not isinstance(proof, dict) or set(proof) != {'requestHash', 'operationId', 'callerAccess'}:
            raise AccessDenied(_('Invalid signed document transport replay facts.'))
        if (proof['callerAccess'] != 'native_host_read' or len(proof['requestHash']) != 64
                or any(character not in '0123456789abcdef' for character in proof['requestHash'])):
            raise AccessDenied(_('Invalid signed document transport caller access or request fingerprint.'))
        uuid4(proof['operationId'], 'operationId')
        body = dict(raw)
        body.pop('transportV2')
        expected = hmac.new(self._source_activation(None), canonical(body).encode('utf-8'), 'sha256').hexdigest()
        if not hmac.compare_digest(proof['requestHash'], expected):
            raise AccessDenied(_('The signed document transport invocation is not authentic.'))
        return proof

    def _registration_facts(self, source):
        contract = self.env['layi.native.contract'].current()
        return dict(self._identity(source), installationId=contract.installation_id,
                    authorityReference=source.authority_reference,
                    authorityRevision=source.authority_revision)

    def _document_operation(self, generation):
        # A brain operation corresponds to one immutable host generation, never caller retry.

        return {'requestId': generation.generation_id, 'operationId': generation.operation_id,
                'requestHash': generation.request_hash}

    def _identity(self, source, revision=None, attachment_revision=None, name=None):
        return {
            'contract': 'layi.odoo.workspace-document.v1', 'contractVersion': 'ODOO-WS-001.native-v1',
            'companyId': source.company_id, 'projectId': source.project_id,
            'applicationId': self.env['layi.native.contract'].current().application_uuid,
            'nativeProjectId': self.env['layi.native.contract'].current().project_uuid or None,
            'databaseRef': source.native_database_ref, 'serviceBindingId': source.service_binding_id,
            'registeredSourceId': source.registered_source_id, 'nativeThreadId': source.native_thread_id,
            'nativeMessageId': source.native_message_id, 'nativeAttachmentId': source.native_attachment_id,
            'nativeRevision': str(source.native_revision if revision is None else revision),
            'nativeRevisionDigest': attachment_revision if attachment_revision is not None else source.attachment_revision or digest({}),
            'documentName': name or source.document_name,
        }

    def _signed_command(self, operation, request_id, raw, operation_id):
        if isinstance(raw, dict) and set(raw) == {'contract', 'operation', 'requestId', 'authorization', 'transportV2'}:
            command = {key: raw[key] for key in ('contract', 'operation', 'requestId', 'authorization')}
        else:
            command = {'contract': 'layi.workspace.delivery.v1', 'operation': operation,
                       'requestId': request_id, 'authorization': raw}
        if command['operation'] != operation or command['requestId'] != request_id:
            raise AccessDenied(_('Signed command operation must stay bound to its original invocation.'))
        request_hash = hmac.new(self._source_activation(None), canonical(command).encode('utf-8'), 'sha256').hexdigest()
        return command | {'transportV2': {'requestHash': request_hash, 'operationId': operation_id,
                                         'callerAccess': 'native_host_read'}}

    def _activation_result(self, source, generation, raw, signed=False):
        # Reserved (zero) and learned (positive) native revisions stay distinct.

        identity = self._identity(source)
        if generation.native_revision and generation.result_json:
            identity.update(nativeRevision=str(generation.native_revision),
                            nativeRevisionDigest=generation.result_json['nativeRevisionDigest'])
        command = (self._signed_command('synchronize_document', generation.generation_id,
                                       raw, generation.operation_id) if signed
                   else self.synchronize_command(generation.generation_id, raw))
        facts = self._registration_facts(source)
        outer = {'transportV2': {'operationId': generation.operation_id, 'callerAccess': 'native_host_read',
                                'requestHash': self._request_hash(generation.generation_id, raw)}} if signed else None
        return {'authorization': identity, 'documentRegistration': facts, 'authorityFacts': facts,
                'completedNativeRevision': str(generation.native_revision),
                'generation': self._snapshot(source, generation),
                'documentOperation': self._document_operation(generation), 'synchronize': command,
                **({'transportV2': outer['transportV2']} if outer else {})}

    @api.model
    def pending_activation(self, registered_source_id):
        self._source_activation(None)
        uuid4(registered_source_id)
        source = self.env['layi.native.source.authorization'].search([
            ('registered_source_id', '=', registered_source_id),
        ], limit=1)
        generation = self.env['layi.native.source.generation'].search([
            ('authorization_id', '=', source.id), ('result_json', '=', False),
        ], limit=1)
        if len(source) != 1 or len(generation) != 1 or source.withdrawn:
            return None
        self._lock({'registeredSourceId': registered_source_id})
        return self._activation_result(source, generation, {
            'contractVersion': 'ODOO-WS-001.native-v1', 'installationId': source.env['layi.native.contract'].current().installation_id,
            'authorityReference': source.authority_reference, 'authorityRevision': source.authority_revision,
            'companyId': source.company_id, 'projectId': source.project_id,
            'nativeProjectId': source.env['layi.native.contract'].current().project_uuid or None,
            'nativeRevision': str(source.native_revision), 'nativeRevisionDigest': source.attachment_revision,
            'documentName': source.document_name,
            'databaseRef': source.native_database_ref, 'serviceBindingId': source.service_binding_id,
            'registeredSourceId': source.registered_source_id, 'threadId': source.native_thread_id,
            'nativeMessageId': source.native_message_id, 'attachmentId': source.native_attachment_id,
        }, signed=True)


    @api.model
    def activate(self, request_id, raw):
        invocation = raw if isinstance(raw, dict) and 'authorization' in raw else {'contract': 'layi.workspace.delivery.v1', 'operation': 'activate_document', 'requestId': request_id, 'authorization': raw}
        raw = invocation.get('authorization')
        values = self.validate(raw)
        uuid4(request_id)
        proof = self._transport(request_id, invocation) if 'transportV2' in invocation else None
        self._lock(values)
        source = self._source(values)
        existing = self.env['layi.native.source.generation'].search([('generation_id', '=', request_id)], limit=1)
        if not existing and proof:
            existing = self.env['layi.native.source.generation'].search([('operation_id', '=', proof['operationId'])], limit=1)
        if existing and proof and existing.operation_id != proof['operationId']:
            raise AccessDenied(_('Transport operation cannot be rebound to another generation.'))
        if existing:
            if len(source) != 1 or existing.authorization_id != source:
                raise AccessDenied(_('Request identity cannot be rebound to another source.'))
            # Replay reads the retained generation, not unavailable host bytes.
            return self._activation_result(source, existing, raw, signed=proof is not None)
        if source and source.withdrawn:
            raise AccessDenied(_('Withdrawn source cannot be reactivated, only its exact command can replay.'))
        pending = source and self.env['layi.native.source.generation'].search([
            ('authorization_id', '=', source.id), ('result_json', '=', False),
        ], limit=1)
        if pending:
            if proof and pending.operation_id != proof['operationId']:
                raise AccessDenied(_('Reserved operation identity must be reused for exact generation retry, never freshly randomized.'))
            # A caller request may change; the reserved generation and its stable
            # Brain operation do not. Persist the desired activation request before
            # deriving fresh outbound operation correlation.
            if request_id != pending.generation_id:
                self._model('layi.native.source.authorization', raw, request_id).browse(source.id).write({
                    'activation_intent_id': request_id,
                    'activation_intent_hash': digest({'requestId': request_id, 'documentOperationId': pending.operation_id}),
                })
            return self._activation_result(source, pending, raw, signed=proof is not None)
        withdrawn = False
        attachment = None
        manifest = None
        document_bytes = None
        if source:
            historical = self.env['layi.native.source.generation'].search([
                ('authorization_id', '=', source.id), ('native_revision', '=', source.native_revision),
            ], limit=1)
            try:
                attachment, manifest = self._attachment(values)
                if source.attachment_revision == manifest['revisionDigest']:
                    raise AccessDenied(_('Unchanged bytes cannot claim a new source revision.'))
                document_bytes = self._document_text(attachment).encode('utf-8')
                revision = manifest['revisionDigest']
                document_name = attachment.name
            except DocumentWithdrawal:
                if not historical:
                    raise
                withdrawn = True
        else:
            attachment, manifest = self._attachment(values)
            document_bytes = self._document_text(attachment).encode('utf-8')
            revision = manifest['revisionDigest']
            document_name = attachment.name
            source = self._model('layi.native.source.authorization', raw, request_id).create({
                'registration_request_id': request_id,
                'registered_source_id': values['registeredSourceId'],
                'company_id': values['companyId'], 'project_id': values['projectId'],
                'service_binding_id': values['serviceBindingId'], 'native_database_ref': values['databaseRef'],
                'native_thread_id': values['threadId'], 'native_message_id': values['nativeMessageId'],
                'native_attachment_id': values['attachmentId'],
                'authority_revision': values['authorityRevision'], 'authority_reference': values['authorityReference'],
                'attachment_revision': revision, 'document_name': document_name,
            })
        if withdrawn:
            revision = 'deleted'
            document_name = source.document_name
            document_bytes = b''
        elif source:
            revision = manifest['revisionDigest']
            document_name = attachment.name
        generation = self._model('layi.native.source.generation', raw, request_id).create({
            'authorization_id': source.id, 'generation_id': request_id,
            'operation_id': proof['operationId'] if proof else str(uuid.uuid4()),
            'request_hash': self._request_hash(request_id, invocation) if proof else digest({'requestId': request_id, 'registeredSourceId': values['registeredSourceId']}),
            'host_generation': source.host_generation + 1,
            'reserved_native_revision': source.native_revision + 1,
            'attachment_revision': revision,
            'document_name': document_name, 'withdrawn': withdrawn,
            'document_bytes': base64.b64encode(document_bytes).decode('ascii'),
            'document_mimetype': attachment.mimetype if attachment and not withdrawn else '',
        })
        return self._activation_result(source, generation, raw, signed=proof is not None)

    @staticmethod
    def synchronize_command(request_id, raw):
        return {'contract': 'layi.workspace.delivery.v1', 'operation': 'synchronize_document',
                'requestId': request_id, 'authorization': raw}

    @api.model
    def synchronize(self, request_id, raw, operation_id=None):
        values = self.validate(raw)
        uuid4(request_id)
        self._lock(values)
        source = self._source(values)
        generation = self.env['layi.native.source.generation'].search([
            ('generation_id', '=', request_id), ('authorization_id', '=', source.id),
        ], limit=1)
        if len(source) != 1 or len(generation) != 1:
            raise AccessDenied(_('Exact registered source generation is required.'))
        if operation_id is not None and operation_id != generation.operation_id:
            raise AccessDenied(_('The signed operation cannot be rebound to another generation.'))
        if generation.result_json:
            return generation.result_json
        if generation.native_revision or generation.host_generation != source.host_generation + 1 or source.withdrawn:
            raise AccessDenied(_('Stale or withdrawn source generation may not be consumed twice.'))
        revision = source.native_revision + 1
        if generation.native_revision == revision:
            return generation.result_json
        if generation.withdrawn:
            # Retained facts are sufficient for deletion. Do not read lost attachment bytes here.
            text = None
        else:
            stored = generation.document_bytes or ''
            try:
                saved_bytes = base64.b64decode(stored, validate=True)
                saved_text = saved_bytes.decode('utf-8')
            except (ValueError, UnicodeDecodeError) as error:
                raise AccessDenied(_('Stored generation text is invalid; this source cannot be learned.')) from error
            if not saved_text or base64.b64encode(saved_bytes).decode('ascii') != stored:
                raise AccessDenied(_('Stored generation text must remain exact UTF-8 bytes.'))
            attachment = self._attachment(values)[0]
            text = self._document_text(attachment)
            if text != saved_text:
                raise AccessDenied(_('Live attachment changed after the immutable generation reservation.'))
        event = {'version': 1, 'kind': 'workspace.document.delete' if generation.withdrawn else 'workspace.document.upsert',
                 'native_revision': str(revision), 'payload': {} if generation.withdrawn else {'document_text': text}}
        result = self._identity(source, revision=revision, attachment_revision=digest(event),
                                name=generation.document_name) | {'event': event,
                                                                  'documentOperation': self._document_operation(generation)}
        result['documentRegistration'] = self._registration_facts(source) | {
            key: result[key] for key in ('nativeRevision', 'nativeRevisionDigest', 'documentName')}
        self._model('layi.native.source.generation', raw, request_id).browse(generation.id).write({
            'native_revision': revision, 'event_json': event, 'result_json': result,
        })
        self._model('layi.native.source.authorization', raw, request_id).browse(source.id).write({
            'native_revision': revision, 'host_generation': generation.host_generation,
            'attachment_revision': generation.attachment_revision,
            'document_name': generation.document_name, 'withdrawn': generation.withdrawn,
        })
        return result
