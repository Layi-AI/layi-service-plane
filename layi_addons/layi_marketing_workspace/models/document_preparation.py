# SPDX-License-Identifier: LGPL-3.0-or-later
"""Direct-human draft preparation from explicit registered document facts."""
import hashlib

from odoo import _, api, fields, models
from odoo.exceptions import AccessDenied, AccessError
from odoo.addons.layi_native_workspace.models.contracts import canonical, uuid4
from odoo.addons.layi_native_workspace.models.document_activation import IDENTITY_FIELDS
from markupsafe import Markup

DOCUMENT_RECEIPT_FIELDS = {
    'contract', 'contractVersion', 'installationId', 'authorityReference', 'authorityRevision',
    'companyId', 'projectId', 'applicationId', 'nativeProjectId', 'databaseRef', 'serviceBindingId',
    'registeredSourceId', 'nativeThreadId', 'nativeMessageId', 'nativeAttachmentId',
    'nativeRevision', 'nativeRevisionDigest', 'documentName',
}


class LayiMarketingDocumentReceipt(models.Model):
    _name = 'layi.marketing.document.receipt'
    _description = 'Idempotent direct-human native document draft receipt'
    _request_unique = models.Constraint('UNIQUE(request_id)', 'One request has one native draft receipt.')

    request_id = fields.Char(required=True, readonly=True)
    request_hash = fields.Char(required=True, readonly=True)
    company_id = fields.Many2one('res.company', required=True, readonly=True, ondelete='restrict')
    mapping_id = fields.Many2one('layi.workspace.mapping', required=True, readonly=True, ondelete='restrict')
    actor_user_id = fields.Char(required=True, readonly=True)
    native_actor_uid = fields.Integer(required=True, readonly=True)
    document_registration = fields.Json(required=True, readonly=True)
    content_revision_digest = fields.Char(required=True, readonly=True)
    source_contract = fields.Char(required=True, readonly=True)
    mailing_id = fields.Many2one('mailing.mailing', required=True, readonly=True, ondelete='restrict')
    result_json = fields.Json(required=True, readonly=True)

    @api.model_create_multi
    def create(self, values_list):
        if (not self.env.su or self.env.context.get('layi_marketing_receipt_registration') is not True
                or self.env.context.get('layi_marketing_company_id') is None):
            raise AccessDenied(_('Native document receipts are written only by the finite preparation operation.'))
        return super().create(values_list)

    def write(self, values):
        raise AccessDenied(_('Native document receipts are immutable.'))

    def unlink(self):
        raise AccessDenied(_('Native document receipts cannot be removed through this workspace.'))

    @api.model
    def _registration(self, mapping, raw, source):
        if not isinstance(raw, dict) or set(raw) != DOCUMENT_RECEIPT_FIELDS:
            raise AccessDenied(_('Exactly the signed document receipt identity is required, without its credential.'))
        for field in ('installationId', 'companyId', 'projectId', 'databaseRef', 'applicationId',
                      'serviceBindingId', 'registeredSourceId', 'nativeThreadId'):
            uuid4(raw[field], field)
        if raw['nativeProjectId'] is not None:
            uuid4(raw['nativeProjectId'], 'nativeProjectId')
        if (raw['contractVersion'] != 'ODOO-WS-001.native-v1'
                or not isinstance(raw['authorityReference'], str) or not 1 <= len(raw['authorityReference']) <= 512
                or type(raw['authorityRevision']) is not int or raw['authorityRevision'] < 1
                or type(raw['nativeMessageId']) is not int or raw['nativeMessageId'] < 1
                or type(raw['nativeAttachmentId']) is not int or raw['nativeAttachmentId'] < 1
                or not isinstance(raw['nativeRevision'], str) or not raw['nativeRevision'].isdigit()
                or raw['nativeRevision'].startswith('0') or len(raw['nativeRevision']) > 20
                or not isinstance(raw['nativeRevisionDigest'], str) or len(raw['nativeRevisionDigest']) != 64
                or any(character not in '0123456789abcdef' for character in raw['nativeRevisionDigest'])
                or not isinstance(raw['documentName'], str) or not 1 <= len(raw['documentName']) <= 200
                or '\x00' in raw['documentName']):
            raise AccessDenied(_('The document registration identity or learned revision is invalid.'))
        if (not isinstance(source, dict) or set(source) != {'contract', 'documentRegistration'}
                or source['contract'] != 'layi.brain.source-ingest.v1' or source['documentRegistration'] != raw):
            raise AccessDenied(_('The explicit source contract must name the identical registered document.'))
        authority = self.env['layi.native.contract'].current()
        expected = {
            'installationId': authority.installation_id, 'authorityReference': authority.authority_reference,
            'authorityRevision': authority.authority_revision, 'companyId': authority.company_uuid,
            'nativeProjectId': authority.project_uuid or None, 'databaseRef': authority.database_uuid,
            'applicationId': authority.application_uuid,
        }
        if (mapping.application_id != raw['applicationId'] or any(raw[field] != expected[field] for field in expected)
                or mapping.company_id.layi_company_uuid != raw['companyId']):
            raise AccessDenied(_('The document belongs to a different registered native source authority.'))
        stored = self.env['layi.native.source.authorization'].search([
            ('registered_source_id', '=', raw['registeredSourceId']),
            ('company_id', '=', raw['companyId']), ('project_id', '=', raw['projectId']),
            ('service_binding_id', '=', raw['serviceBindingId']), ('native_database_ref', '=', raw['databaseRef']),
            ('native_thread_id', '=', raw['nativeThreadId']), ('native_message_id', '=', raw['nativeMessageId']),
            ('native_attachment_id', '=', raw['nativeAttachmentId']),
            ('authority_reference', '=', raw['authorityReference']), ('authority_revision', '=', raw['authorityRevision']),
        ], limit=1)
        generation = self.env['layi.native.source.generation'].search([
            ('authorization_id', '=', stored.id), ('native_revision', '=', int(raw['nativeRevision'])),
        ], limit=1)
        if (len(stored) != 1 or len(generation) != 1 or stored.withdrawn or stored.native_revision != int(raw['nativeRevision'])
                or not stored.active or not generation.result_json or generation.document_name != raw['documentName']
                or generation.result_json.get('nativeRevisionDigest') != raw['nativeRevisionDigest']
                or generation.result_json.get('documentRegistration') != raw):
            raise AccessDenied(_('The selected document is not a current learned generation of the installed native source.'))
        return raw

    def read(self, fields=None, load='_classic_read'):
        expected = self.env.context.get('layi_marketing_company_id')
        if (expected is not None and any(row.company_id.id != expected for row in self)
                or self.env.user.has_group('layi_marketing_workspace.group_layi_marketing_operator')
                and not self.env.context.get('layi_marketing_native_user')):
            raise AccessDenied(_('Receipts are returned only by the admitted native document preparation facade.'))
        return super().read(fields, load)

    @api.model
    def search(self, domain, *args, **kwargs):
        if (not self.env.context.get('layi_marketing_company_id')
                and self.env.user.has_group('layi_marketing_workspace.group_layi_marketing_operator')):
            raise AccessDenied(_('Receipts have no generic native search entry point.'))
        return super().search(domain, *args, **kwargs)

    def _prepare(self, mapping, body):
        if (set(body) != {'subject', 'body_plain', 'campaign_id', 'documentRegistration', 'contentRevisionDigest', 'source',
                         'requestId', 'actor'} or not isinstance(body['actor'], dict)
                or set(body['actor']) != {'actorUID'} or body['actor']['actorUID'] != self.env.uid):
            raise AccessDenied(_('Only one current direct-company native actor and a complete document draft are accepted.'))
        uuid4(body['requestId'], 'requestId')
        subject = self.env['layi.marketing.operations']._canonical_text(body['subject'], 'Subject')
        plain = self.env['layi.marketing.operations']._optional_text(body['body_plain'])
        if not plain:
            raise AccessDenied(_('A nonempty plain document body is required.'))
        registration = self._registration(mapping, body['documentRegistration'], body['source'])
        digest = hashlib.sha256(canonical({
            'version': 1, 'kind': 'workspace.document.upsert',
            'native_revision': registration['nativeRevision'], 'payload': {'document_text': plain},
        }).encode('utf-8')).hexdigest()
        if (body['contentRevisionDigest'] != registration['nativeRevisionDigest'] or digest != registration['nativeRevisionDigest']):
            raise AccessDenied(_('Content revision does not match the signed document and actual plain document bytes.'))
        campaign_id = self.env['layi.marketing.operations']._exact_id(body['campaign_id'], 'campaign_id')
        campaign = self.env['utm.campaign'].browse(campaign_id).exists()
        if not campaign or campaign.layi_company_id.id != mapping.company_id.id:
            raise AccessDenied(_('The human-selected campaign must belong to this direct company.'))
        document_digest = body['contentRevisionDigest']
        expected_source = {'contract': 'layi.brain.source-ingest.v1', 'documentRegistration': registration}
        if body['source'] != expected_source:
            raise AccessDenied(_('The source receipt must bind the company-selected native document facts.'))
        request_hash = hashlib.sha256(canonical({
            'operation': 'marketing.mailings.draft.prepare_from_source', 'companyId': mapping.company_id.id,
            'actorUID': self.env.uid, 'requestId': body['requestId'], 'campaignId': campaign.id, 'subject': subject,
            'bodyPlain': plain, 'documentRegistration': registration,
            'contentRevisionDigest': document_digest, 'source': body['source'],
        }).encode('utf-8')).hexdigest()
        self.env.cr.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))',
                            (f'native-marketing-document-draft:{mapping.id}:{body["requestId"]}',))
        self.env.cr.execute('SELECT id, request_hash FROM layi_marketing_document_receipt WHERE request_id = %s FOR UPDATE', (body['requestId'],))
        existing = self.env.cr.dictfetchall()
        if len(existing) > 1 or existing and existing[0]['request_hash'] != request_hash:
            raise AccessDenied(_('A request cannot be rebound to different content, actor or company.'))
        if existing:
            receipt = self.browse(existing[0]['id'])
            if (not receipt.result_json or receipt.mapping_id != mapping
                    or receipt.native_actor_uid != self.env.uid or receipt.company_id != mapping.company_id):
                raise AccessDenied(_('Receipt replay must preserve the admitted native actor and company.'))
            return receipt.result_json
        rendered = Markup('<div class="layi-document-draft">{}</div>').format(Markup('<br/>').join(plain.splitlines()))
        mailing = self.env['mailing.mailing'].create({
            'subject': subject, 'preview': False, 'body_arch': rendered,
            'mailing_model_id': self.env.ref('mass_mailing.model_mailing_list').id,
            'state': 'draft', 'schedule_type': 'now', 'schedule_date': False, 'sent_date': False,
            'is_template': False, 'active': True,
            'email_from': self.env.user.email_formatted,
            'campaign_id': campaign.id,
            'ab_testing_enabled': False, 'ab_testing_schedule_datetime': False,
            'contact_list_ids': [], 'mailing_filter_ids': [], 'mailing_domain': '[("id", "=", 0)]',
        })
        if (mailing.state != 'draft' or mailing.schedule_date or mailing.sent_date
                or mailing.contact_list_ids or mailing.mailing_filter_ids):
            raise AccessError(_('Source preparation did not preserve an unscheduled empty-recipient draft.'))
        result = {
            'id': mailing.id, 'subject': mailing.subject, 'source_state': mailing.state,
            'schedule': {'type': mailing.schedule_type, 'date': None, 'sent_at': None},
            'recipients': {'contactLists': 0, 'filters': 0, 'domain': mailing.mailing_domain},
            'provenance': {
                'contract': 'layi.odoo.marketing.document-draft.v1',
                'documentRegistration': registration,
                'contentRevisionDigest': document_digest,
                'source': body['source'],
                'requestId': body['requestId'], 'requestHash': request_hash,
                'actor': {'actorUID': self.env.uid},
            },
        }
        self.with_context(layi_marketing_receipt_registration=True).create({
            'request_id': body['requestId'], 'request_hash': request_hash,
            'company_id': mapping.company_id.id, 'mapping_id': mapping.id,
            'actor_user_id': mapping.actor_user_id, 'native_actor_uid': self.env.uid,
            'document_registration': registration, 'content_revision_digest': document_digest,
            'source_contract': body['source']['contract'], 'mailing_id': mailing.id,
            'result_json': result,
        })
        return result
