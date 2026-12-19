# SPDX-License-Identifier: LGPL-3.0-or-later
"""Record notes use the native observer; no parallel conversation or dispatch."""
from odoo import _, api, models
from odoo.exceptions import AccessDenied, UserError
from odoo.tools import config
from odoo.tools.mail import html2plaintext

from odoo.addons.layi_native_workspace.models.contracts import digest


RECORDS = {'campaigns': 'utm.campaign', 'mailings': 'mailing.mailing'}
_BROWSER = object()  # not a client-supplied context flag


class MarketingWidgets(models.Model):
    _inherit = 'layi.workspace.mapping'

    def _service_widgets(self):
        if self.service_key == 'marketing':
            return {'delivery': 'Email outcomes', 'drafts': 'Pending drafts'}
        return super()._service_widgets()


class MarketingThread(models.AbstractModel):
    _inherit = 'layi.native.thread'

    @api.model
    def _extension_manifest(self):
        return {**super()._extension_manifest(), **{
            model: {'reference': model, 'nativeModel': model, 'scope': 'record',
                    'contextField': 'layi_company_id', 'operations': ['thread.read', 'message.post'],
                    'permissions': 'native-record-acl'} for model in RECORDS.values()
        }}

    @api.model
    def _thread_descriptor(self, record):
        if record._name not in RECORDS.values():
            return super()._thread_descriptor(record)
        if (self.env.su or self.env.companies != self.env.company
                or (self.env.context.get('layi_marketing_activity') is not _BROWSER
                    and self.env.uid != config.get('layi_native_workspace.delivery_author_uid'))
                or len(record) != 1 or not record.exists() or not record.has_access('read')
                or record.layi_company_id != self.env.company or not record.active):
            return None
        if record._name == 'mailing.mailing' and (
                record.mailing_type != 'mail' or record.is_template
                or record.campaign_id and record.campaign_id.layi_company_id != self.env.company):
            return None
        contract = self.env['layi.native.contract'].current()
        if contract.project_uuid or contract.database_uuid != config.get('layi_marketing_workspace.native_database_ref'):
            return None
        # The binding identifies a stable resource. Content revisions are checked separately.
        context = {'kind': 'marketing', 'companyId': contract.company_uuid, 'projectId': None,
                   'applicationId': contract.application_uuid, 'databaseRef': contract.database_uuid,
                   'operations': ['thread.read', 'message.post'],
                   'referenceId': f'odoo://{record._name}/{record.id}/v1'}
        return {'scope': 'record', 'descriptorVersion': 'v1', 'recordId': record.id,
                'modelRef': record._name, 'context': context, 'digest': digest(context)}


class MarketingActivity(models.AbstractModel):
    _inherit = 'layi.marketing.operations'

    def _activity(self, mapping, kind, record_id, form=None):
        posting = form is not None
        if (self.env.su or kind not in RECORDS or not self._exact_id(record_id)
                or mapping.native_user_id != self.env.user or mapping.customer_project_id
                or mapping.company_id != self.env.company or self.env.companies != self.env.company
                or not self.env.user.has_group('layi_marketing_workspace.group_layi_marketing_operator')):
            raise AccessDenied(_('A direct Marketing identity is required.'))
        self._validate_mapping(mapping, 'operate' if posting else 'browse')
        env = self.with_context(layi_marketing_company_id=self.env.company.id,
                                layi_marketing_activity=_BROWSER).env
        person = env['layi.native.person'].current()
        contract = env['layi.native.contract'].current()
        if (person.external_user_id != mapping.actor_user_id or contract.application_uuid != mapping.application_id
                or contract.database_uuid != mapping.native_database_ref):
            raise AccessDenied(_('The native identity or installation does not match Marketing.'))
        record = env[RECORDS[kind]].search([('id', '=', record_id)], limit=1)
        if not record:
            raise AccessDenied(_('Record unavailable.'))
        if posting:
            record.check_access('write')
            record.lock_for_update()
        threads = env['layi.native.thread']
        descriptor = threads.descriptor_for(record)
        binding = env['layi.native.binding'].with_context(active_test=False).search([
            ('record_model', '=', record._name), ('record_id', '=', record.id),
        ], limit=1).with_context(active_test=True)
        if binding:
            if (not binding.active or binding.scope != 'record' or binding.context_json != descriptor['context']
                    or binding.descriptor_digest != descriptor['digest'] or binding.descriptor_version != 'v1'):
                raise AccessDenied(_('The existing thread does not match this record.'))
            threads.access(binding)

        # Read newest visible native comments even before the first governed ask.
        messages = env['mail.message'].search([
            ('model', '=', record._name), ('res_id', '=', record.id), ('message_type', 'in', ['comment', 'email']),
        ], order='id desc', limit=50)
        content = [record.title] if kind == 'campaigns' else [
            record.subject, record.preview, record.body_arch, record.state, record.campaign_id.id,
        ]
        revision = digest([descriptor['digest'], binding.thread_id or None, str(record.write_date), content,
                           [(m.id, str(m.write_date), str(m.body)) for m in messages]])
        if posting:
            return self._post_activity(record, binding, form, revision)

        delivered = set()
        if binding and messages:
            deliveries = env['layi.native.delivery'].search([
                ('binding_id', '=', binding.id), ('native_message_id', 'in', messages.ids), ('state', '=', 'delivered'),
            ])
            for delivery in deliveries:
                message = env['mail.message'].browse(delivery.native_message_id)
                deliveries.validate_native_message(delivery, message)
                delivered.add(message.id)
        return {
            'revision': revision, 'url': f'/layi/marketing/{kind}/{record.id}/activity',
            'can_post': 'operate' in mapping.mapped_roles and record.has_access('write')
                        and env['layi.native.events'].has_signing_key(),
            'history': [{'author': m.author_id.name, 'date': m.date, 'worker': m.id in delivered,
                         'body': html2plaintext(m.body, include_references=False)[:4000]} for m in messages],
        }

    def _post_activity(self, record, binding, form, revision):
        labels = {'ask': _('Question'), 'revise': _('Revision request')}
        if (set(form) != {'intent', 'body', 'revision'} or not isinstance(form['intent'], str)
                or form['intent'] not in labels or not isinstance(form['body'], str)
                or not form['body'].strip() or len(form['body']) > 2000 or '\x00' in form['body']):
            raise UserError(_('Choose a question or revision request and enter up to 2,000 characters.'))
        if form['revision'] != revision:
            raise UserError(_('The record or conversation changed. Refresh and review before posting.'))
        env = record.env
        env['layi.native.events'].key(required=True)
        with env.cr.savepoint():
            if not binding:
                binding = env['layi.native.binding'].ensure_thread(record)
                env['layi.native.events'].register(binding, 'context.bound', payload=binding.context())
            message = binding.native_thread().with_context(
                layi_native_bound_thread_id=binding.thread_id, mail_post_autofollow_author_skip=True,
            ).message_post(body='%s: %s' % (labels[form['intent']], form['body'].strip()),
                           message_type='comment', subtype_xmlid='mail.mt_note', notify_skip_followers=True)
            event = env['layi.native.event'].search([
                ('binding_id', '=', binding.id), ('native_message_id', '=', message.id),
                ('event_type', '=', 'message.created'), ('origin', '=', 'human'), ('actor_user_id', '=', env.uid),
            ], limit=2)
            if len(event) != 1:
                raise AccessDenied(_('The native note was not recorded as a human event.'))
