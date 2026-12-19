# SPDX-License-Identifier: LGPL-3.0-or-later
import base64
import uuid

from odoo import Command
from odoo.exceptions import AccessDenied, AccessError, UserError
from lxml import html
from odoo.tests import HttpCase
from odoo.tools import config

from .common import APPLICATION, COMPANY, DATABASE, MarketingFixture


class TestMarketingActivity(MarketingFixture, HttpCase):
    def setUp(self):
        super().setUp()
        registration = {
            'installationId': str(uuid.uuid4()), 'workspaceId': str(uuid.uuid4()),
            'databaseRef': DATABASE, 'applicationId': APPLICATION, 'companyId': COMPANY,
            'projectId': None, 'companyRowId': self.company.id, 'authorityRevision': 1,
            'authorityReference': 'marketing-test', 'contractVersion': 'ODOO-WS-001.native-v1',
        }
        for key, value in [('contract_authority_registration', registration), ('event_callback', None),
                           ('event_signing_key', base64.b64encode(b't' * 32).decode())]:
            name = 'layi_native_workspace.' + key
            self.addCleanup(config.__setitem__, name, config.get(name))
            config[name] = value
        self.env['ir.config_parameter'].set_str('layi_native_workspace.contract_registration_version', registration['contractVersion'])
        self.env['layi.native.contract'].with_context(layi_native_contract_provisioned=True).bind({
            **registration, 'bindingId': str(uuid.uuid4()),
        })
        self.user.write({'group_ids': [Command.link(self.env.ref('layi_native_workspace.group_layi_native_operator').id)]})
        self.env['layi.native.person'].bind(
            self.user, subject_uri='urn:layi:person:marketing', external_user_id=self.mapping.actor_user_id,
            issuer='https://example.test', membership_evidence='test-member',
        )
        self.campaign = self.env['utm.campaign'].create({'title': 'Spring', 'layi_company_id': self.company.id})
        self.mailing = self.env['mailing.mailing'].create({
            'subject': 'First draft', 'campaign_id': self.campaign.id, 'layi_company_id': self.company.id,
        })

    def activity(self, kind, record, form=None):
        return self.scoped()._activity(self.mapping, kind, record.id, form)

    def test_governed_notes_and_exact_history(self):
        self.user.write({'group_ids': [Command.link(self.env.ref('mass_mailing.group_mass_mailing_user').id)]})
        for kind, record, intent in [('campaigns', self.campaign, 'ask'), ('mailings', self.mailing, 'revise')]:
            before = self.activity(kind, record)
            self.assertFalse(before['history'])
            self.assertFalse(self.env['layi.native.binding'].search_count([('record_model', '=', record._name), ('record_id', '=', record.id)]))
            form = {'revision': before['revision'], 'intent': intent, 'body': 'Review <this> ' + kind}
            self.activity(kind, record, form)
            binding = self.env['layi.native.binding'].search([('record_model', '=', record._name), ('record_id', '=', record.id)])
            message = binding.messages()
            self.assertEqual(message.author_id, self.user.partner_id)
            self.assertEqual(message.subtype_id, self.env.ref('mail.mt_note'))
            self.assertFalse(self.env['mail.mail'].search_count([('mail_message_id', '=', message.id)]))
            event = self.env['layi.native.event'].search([('binding_id', '=', binding.id), ('event_type', '=', 'message.created')])
            self.assertEqual((event.native_message_id, event.origin, event.actor_user_id), (message.id, 'human', self.user.id))
            history = self.activity(kind, record)['history']
            self.assertEqual(len(history), 1)
            self.assertIn(form['body'], history[0]['body'])
            self.assertFalse(history[0]['worker'])
            with self.assertRaises(UserError):
                self.activity(kind, record, form)
        self.assertEqual((self.mailing.state, self.mailing.schedule_date), ('draft', False))

    def test_unbound_history_and_changed_conversation(self):
        before = self.activity('campaigns', self.campaign)
        self.campaign.message_post(body='Existing native note', message_type='comment',
                                   subtype_xmlid='mail.mt_note', notify_skip_followers=True)
        current = self.activity('campaigns', self.campaign)
        self.assertIn('Existing native note', current['history'][0]['body'])
        self.assertFalse(current['history'][0]['worker'])
        with self.assertRaises(UserError):
            self.activity('campaigns', self.campaign, {'revision': before['revision'], 'intent': 'ask', 'body': 'Review'})

    def test_stale_wrong_record_and_invalid_requests_do_not_bind(self):
        revision = self.activity('campaigns', self.campaign)['revision']
        other = self.env['utm.campaign'].create({'title': 'Summer', 'layi_company_id': self.company.id})
        form = {'revision': revision, 'intent': 'ask', 'body': 'Check copy'}
        with self.assertRaises(UserError):
            self.activity('campaigns', other, form)
        for invalid in ({'intent': 'send'}, {'body': ' '}, {'body': 'x' * 2001}, {'worker': 'any'}):
            with self.assertRaises(UserError):
                self.activity('campaigns', self.campaign, {**form, **invalid})
        self.campaign.title = 'Changed'
        with self.assertRaises(UserError):
            self.activity('campaigns', self.campaign, form)
        self.assertFalse(self.env['layi.native.binding'].search_count([('record_model', '=', 'utm.campaign'), ('record_id', 'in', [other.id, self.campaign.id])]))

    def test_exact_browser_record_post_and_replay(self):
        self.user.write({'group_ids': [Command.link(self.env.ref('mass_mailing.group_mass_mailing_user').id)]})
        actor = self.mapping.actor_user_id
        binding = str(uuid.uuid4())
        self.mapping.write({'proof_issuer': 'local:credential', 'proof_subject': actor,
                            'proof_claim_type': 'configured_local_credential',
                            'provisioned_by_user_id': 'fixture', 'registration_evidence': 'fixture-member'})
        member = {'accepted': True, 'roles': ['browse', 'operate'], 'issuer': 'local:credential', 'subject': actor,
                  'identityClaimType': 'configured_local_credential', 'provisionedByUserId': 'fixture',
                  'mappingEvidenceRef': 'fixture-member'}
        for key, value in {'native_database_ref': DATABASE, 'service_binding_id': binding,
                           'fixture_authority': True, 'provisioning_actor_user_id': 'fixture',
                           'human_oidc_issuers': 'local:credential', 'allow_local_human_provisioning': True,
                           'local_human_member_provider': lambda selection: member}.items():
            name = 'layi_workspace_auth.' + key
            self.addCleanup(config.__setitem__, name, config.get(name))
            config[name] = value
        self.authenticate(self.user.login, self.user.password)
        self.update_session_context(layi_native_mapping_id=self.mapping.id, layi_actor_user_id=actor,
                                    layi_application_id=APPLICATION, layi_native_database_ref=DATABASE,
                                    layi_service_key='marketing', layi_binding_id=binding,
                                    layi_issuer='local:credential', layi_subject=actor,
                                    allowed_company_ids=[self.company.id])
        for kind, record in [('campaigns', self.campaign), ('mailings', self.mailing)]:
            url = f'/layi/marketing/{kind}/{record.id}'
            page = self.url_open(url)
            self.assertEqual(page.status_code, 200, page.text[:400])
            form, = html.fromstring(page.content).xpath('//section[@id="activity"]/form')
            self.assertEqual(form.get('action'), url + '/activity')
            data = {field.get('name'): field.get('value') for field in form.xpath('./input')}
            data.update(intent='ask', body='Review <this> ' + kind)
            self.assertEqual(self.url_open(form.get('action'), data=data, allow_redirects=False).status_code, 303)
            self.assertIn('Review &lt;this&gt; ' + kind, self.url_open(url).text)
            self.assertEqual(self.url_open(form.get('action'), data=data).status_code, 422)
        member['accepted'] = False
        self.assertEqual(self.url_open(form.get('action'), data=data).status_code, 403)

    def test_native_acl_and_company_required(self):
        foreign = self.env['utm.campaign'].create({'title': 'Foreign', 'layi_company_id': self.other_company.id})
        for kind, record in [('campaigns', foreign), ('mailings', self.mailing)]:
            with self.assertRaises((AccessDenied, AccessError)):
                self.activity(kind, record)
