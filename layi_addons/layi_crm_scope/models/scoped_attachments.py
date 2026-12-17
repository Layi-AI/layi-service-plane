# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
"""Exact company/project-scoped ir.attachment DTOs; no general model reader."""
import base64
import hashlib
import uuid

from odoo import _, fields, api, models
from odoo.exceptions import AccessError, MissingError, UserError
from odoo.addons.base.models.ir_attachment import LocalBinaryFile

MAX_DOCUMENT_BYTES = 32 * 1024
PARENT_MODELS = {'res.partner', 'crm.lead'}
SCOPE_KEYS = ('layi_registry_ref', 'layi_binding_type', 'layi_customer_project_id', 'layi_company_uuid')


class LayiNativeAttachment(models.Model):
    _name = 'ir.attachment'
    _inherit = 'ir.attachment'

    # Only explicitly registered document rows participate in Layi isolation.
    # Applying the CRM record mixin to every ir.attachment also rejects avatars
    # and stock Odoo-generated files unrelated to the service operation.
    layi_registry_ref = fields.Char(index=True, copy=False, readonly=True)
    layi_customer_project_id = fields.Char(index=True, copy=False, readonly=True)
    layi_company_uuid = fields.Char(index=True, copy=False, readonly=True)
    layi_binding_type = fields.Selection([
        ('direct_company', 'Direct company service binding'),
        ('reseller_project', 'Reseller delegated Paperclip project'),
    ], copy=False, readonly=True, index=True)

    @api.constrains(*SCOPE_KEYS, 'company_id')
    def _layi_document_scope(self):
        for attachment in self:
            registry = attachment.layi_registry_ref
            binding = attachment.layi_binding_type
            project = attachment.layi_customer_project_id
            company = attachment.layi_company_uuid
            if ((registry or binding or project or company) and not (registry and binding and company)):
                raise AccessError(_('A document scope must include its whole registered identity.'))
            if binding == 'reseller_project' and not project:
                raise AccessError(_('A project document requires the exact project identifier.'))
            if binding == 'direct_company' and project:
                raise AccessError(_('A direct document cannot claim an end-customer project.'))
            if self.env.context.get('layi_scope_active'):
                for key in SCOPE_KEYS:
                    if (attachment[key] or None) != self.env.context[key]:
                        raise AccessError(_('Cross-project attachment scope is not allowed.'))
                if attachment.company_id.id != self.env.context['layi_company_numeric_id']:
                    raise AccessError(_('The attachment company does not match the registered service.'))

    layi_source_class = fields.Selection(
        [('native', 'Native file'), ('worker', 'Paperclip worker file')],
        default='native', copy=False, readonly=True,
    )
    layi_native_revision = fields.Integer(default=0, copy=False, readonly=True)
    layi_raw_digest = fields.Char(copy=False, readonly=True)
    layi_raw_write_date = fields.Char(copy=False, readonly=True)
    layi_revision_ref = fields.Char(copy=False, readonly=True)
    layi_source_receipt_ref = fields.Char(copy=False, readonly=True, index=True)

    def _layi_parent(self):
        self.ensure_one()
        if self.res_model not in PARENT_MODELS or type(self.res_id) is not int or self.res_field or self.public:
            raise AccessError(_('Only a registered scoped record attachment is accepted.'))
        parent = self.env[self.res_model].browse(self.res_id)
        if not parent.exists() or any((parent[key] or None) != self.env.context[key] for key in SCOPE_KEYS):
            raise AccessError(_('Native attachment is outside the registered record scope.'))
        if parent.company_id.id != self.env.context['layi_company_numeric_id']:
            raise AccessError(_('Native parent is outside this company.'))
        return parent

    def _layi_assert_native(self, write=False):
        self.ensure_one()
        if self.type != 'binary' or self.url or self.mimetype != 'text/plain':
            raise AccessError(_('Only bounded stored text files in this operation registry are accepted.'))
        if any((self[key] or None) != self.env.context[key] for key in SCOPE_KEYS):
            raise AccessError(_('No arbitrary ir.attachment read or unknown cross-project scope.'))
        if self.company_id.id != self.env.context['layi_company_numeric_id']:
            raise AccessError(_('Native attachment company mismatch.'))
        parent = self._layi_parent()
        parent.check_access('write' if write else 'read')
        self.check_access('read')
        return parent

    def _layi_scope_read_ref(self):
        return f'layi.ir.attachment:{uuid.uuid5(uuid.UUID(self.env.context["layi_registry_ref"]), str(self.id))}'

    def _layi_raw_bytes(self):
        self.ensure_one()
        if self.type != 'binary' or self.url:
            raise AccessError(_('Only local file bytes can enter the bounded document operation.'))
        value = self.raw
        if not isinstance(value, LocalBinaryFile):
            raise AccessError(_('Stored local binary file bytes are required.'))
        if value.size > MAX_DOCUMENT_BYTES:
            raise UserError(_('Text operation is limited to 32 KiB; no truncated native reads.'))
        try:
            with value.open() as file:
                content = file.read(MAX_DOCUMENT_BYTES + 1)
            if len(content) > MAX_DOCUMENT_BYTES:
                raise UserError(_('Text operation is limited to 32 KiB.'))
        except OSError as error:
            raise AccessError(_('Native attachment file cannot be read locally.')) from error
        return content

    def _layi_update_ref(self):
        for attachment in self:
            # Explicitly sourced native witness is not a native Odoo version UUID.
            # This is an immutable correlation ID, not a generated content hash alias.
            digest = attachment.layi_raw_digest
            ref = f'ir.attachment:{attachment.id}:rev:{attachment.layi_native_revision}:write:{attachment.layi_raw_write_date}:digest:{digest}'
            attachment.sudo().write({'layi_revision_ref': ref})

    def _layi_witness(self):
        for attachment in self:
            raw = attachment._layi_raw_bytes()
            digest = hashlib.sha256(raw).hexdigest()
            if len(raw) > MAX_DOCUMENT_BYTES:
                raise UserError(_('Text operation is limited to 32 KiB; no truncated native reads.'))
            if attachment.layi_raw_digest == digest and attachment.layi_native_revision > 0 and attachment.layi_revision_ref:
                continue
            # An existing scoped attachment is adopted once with proof of the
            # current write_date before changing only its immutable provenance.
            if attachment.layi_raw_digest and attachment.layi_raw_write_date == str(attachment.write_date):
                raise MissingError(_('Changed bytes have no current native revision witness.'))
            attachment.sudo().write({
                'layi_native_revision': max(1, attachment.layi_native_revision + 1),
                'layi_raw_digest': digest,
                'layi_raw_write_date': str(attachment.write_date),
            })
            attachment._layi_update_ref()

    def _layi_text(self):
        raw = self._layi_raw_bytes()
        if not raw:
            raise UserError(_('Only full non-empty text is imported; no file URL or truncated prefix.'))
        try:
            text = raw.decode('utf-8')
        except UnicodeDecodeError as error:
            raise UserError(_('Binary or non-UTF-8 attachment content cannot be imported as text.')) from error
        if '\x00' in text:
            raise UserError(_('NUL is not text content.'))
        return text

    @api.model
    def _native_read(self, body):
        return self._read_attachment(body)

    @api.model
    def _release_result(self, body):
        return self._native_release(body)

    def _read_attachment(self, body):
        return self._native_read(body)

    def _layi_dto(self):
        raw = self._layi_raw_bytes()
        self._layi_text()
        return {
            'native_attachment_id': self.id, 'revision': self.layi_native_revision,
            'digest': hashlib.sha256(raw).hexdigest(),
            'read_ref': self._layi_scope_read_ref(),
            'native_revision_ref': self.layi_revision_ref,
            'filename': self.name, 'content_type': 'text/plain',
            'byte_size': len(raw), 'content': base64.b64encode(raw).decode('ascii'),
            'content_kind': 'utf8_text', 'source_class': 'native',
            'record': {'model': self.res_model, 'id': self.res_id},
        }

    @api.model
    def _native_read(self, body):
        if (set(body) != {'native_attachment_id', 'record_id'}
                or any(type(body[key]) is not int or not 1 <= body[key] <= 2147483647 for key in body)):
            raise UserError(_('Only one exact attachment and contact record are accepted.'))
        attachment = self.search([('id', '=', body['native_attachment_id'])], limit=1)
        if not attachment or attachment.res_model != 'res.partner' or attachment.res_id != body['record_id']:
            raise MissingError(_('No exact native attachment on this registered contact.'))
        attachment._layi_assert_native()
        attachment._layi_witness()
        return {'attachment': attachment._layi_dto()}

    @api.model
    def _native_release(self, body):
        if (set(body) != {'artifact', 'attachment_record_id'} or
                type(body['attachment_record_id']) is not int or
                not 1 <= body['attachment_record_id'] <= 2147483647):
            raise UserError(_('Only one exact result and registered contact are accepted.'))
        artifact = body['artifact']
        if not isinstance(artifact, dict) or set(artifact) != {
            'artifact_id', 'artifact_revision_id', 'attachment_id', 'content', 'filename', 'content_type', 'source_class',
        }:
            raise UserError(_('Only the immutable worker artifact/revision/attachment DTO is admitted.'))
        if artifact['source_class'] != 'worker' or artifact['content_type'] != 'text/plain':
            raise UserError(_('Only a worker-produced UTF-8 text/plain result is accepted.'))
        for name in ('artifact_id', 'artifact_revision_id', 'attachment_id'):
            if not isinstance(artifact[name], str):
                raise UserError(_('Worker artifact identity must be UUIDs.'))
            try:
                parsed = uuid.UUID(artifact[name])
            except ValueError as error:
                raise UserError(_('Worker artifact identity must be UUIDs.')) from error
            if str(parsed) != artifact[name].lower():
                raise UserError(_('Canonical worker identity UUID is required.'))
        filename = artifact['filename']
        if (not isinstance(filename, str) or not filename or len(filename) > 255
                or filename != filename.strip() or any(ord(char) < 32 for char in filename)
                or any(char in filename for char in '/\\\0')):
            raise UserError(_('A canonical plain filename is required.'))
        try:
            raw = base64.b64decode(artifact['content'], validate=True) if isinstance(artifact['content'], str) else b''
            raw.decode('utf-8')
        except (UnicodeDecodeError, ValueError) as error:
            raise UserError(_('Released artifact must carry actual base64 UTF-8 bytes.')) from error
        if not raw or len(raw) > MAX_DOCUMENT_BYTES or '\0' in raw.decode('utf-8'):
            raise UserError(_('Only full nonempty text smaller than 32 KiB can be released in this slice.'))
        parent_record = self.env['res.partner'].browse(body['attachment_record_id']).exists()
        if not parent_record or any((parent_record[key] or None) != self.env.context[key] for key in SCOPE_KEYS) or parent_record.company_id.id != self.env.context['layi_company_numeric_id']:
            raise AccessError(_('Result parent is not currently registered to this company/project.'))
        parent_record.check_access('write')
        source = self.env['layi.attachment.release'].search([
            ('native_scope_key', '=', self.env.context['layi_registry_ref']),
            ('artifact_id', '=', artifact['artifact_id']),
        ], limit=2)
        if len(source) > 1:
            raise MissingError(_('Duplicate immutable artifact identity requires reconciliation.'))
        if source:
            released = source.attachment_id
            if (source.artifact_revision_id != artifact['artifact_revision_id']
                    or released.res_id != body['attachment_record_id']
                    or released.res_model != 'res.partner' or self._layi_raw_bytes() != raw
                    or released.layi_source_receipt_ref != artifact['attachment_id']):
                raise AccessError(_('One worker artifact revision cannot be reused for different native content.'))
            return {'result': source.layi_dto()}
        attachment = self.create({
            'name': filename, 'type': 'binary', 'mimetype': 'text/plain', 'public': False,
            'raw': raw, 'company_id': self.env.context['layi_company_numeric_id'],
            'res_model': 'res.partner', 'res_id': parent_record.id,
            **{key: self.env.context[key] for key in SCOPE_KEYS},
            'layi_source_class': 'worker', 'layi_native_revision': 1,
            'layi_raw_digest': hashlib.sha256(raw).hexdigest(),
            'layi_raw_write_date': None, 'layi_source_receipt_ref': artifact['attachment_id'],
        })
        attachment.sudo().invalidate_recordset()
        attachment.sudo().write({'layi_raw_write_date': str(attachment.write_date)})
        attachment._layi_update_ref()
        released = self.env['layi.attachment.release'].create({
            'native_scope_key': self.env.context['layi_registry_ref'],
            'artifact_id': artifact['artifact_id'],
            'artifact_revision_id': artifact['artifact_revision_id'], 'attachment_id': attachment.id,
            'native_revision_id': attachment.layi_revision_ref, 'native_digest': attachment.layi_raw_digest,
            'proof': {
                'source': 'paperclip_worker', 'artifact_id': artifact['artifact_id'],
                'artifact_revision_id': artifact['artifact_revision_id'],
                'attachment_id': artifact['attachment_id'], 'record': {'model': 'res.partner', 'id': parent_record.id},
                'bytes_sha256': attachment.layi_raw_digest,
            },
        })
        attachment._layi_assert_native(write=True)
        return {'result': released.layi_dto()}


class LayiNativeAttachmentRelease(models.Model):
    _name = 'layi.attachment.release'
    _inherit = 'layi.attachment.release'

    def layi_dto(self):
        self.ensure_one()
        attachment = self.attachment_id
        return {
            'attachment_record_id': attachment.id,
            'native_record_attachment_id': self.native_revision_id,
            'native_revision': attachment.layi_native_revision,
            'native_digest': self.native_digest,
            'read_ref': attachment._layi_scope_read_ref(),
            'native_revision_ref': attachment.layi_revision_ref,
            'content_type': attachment.mimetype, 'filename': attachment.name,
            'artifact': self.proof,
            'record': {'model': attachment.res_model, 'id': attachment.res_id},
        }
