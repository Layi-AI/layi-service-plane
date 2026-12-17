# SPDX-License-Identifier: LGPL-3.0-or-later
"""Actual project document generation linked to a direct-company human draft."""
import uuid
from unittest.mock import patch

import json
from odoo import Command
from odoo.exceptions import AccessDenied
from odoo.tests import HttpCase
from odoo.tools import config
from odoo.addons.layi_native_workspace.tests.test_document_activation import TestNativeDocumentActivation


class TestNativeMarketingDocument(TestNativeDocumentActivation):
    def setUp(self):
        super().setUp()
        self.prior_marketing_db = config.get('layi_marketing_workspace.native_database_ref')
        config['layi_marketing_workspace.native_database_ref'] = self.env['layi.native.contract'].current().database_uuid
        self.operator = self.env['res.users'].create({
            'name': 'Different company Marketing operator', 'login': 'marketing-document-operator',
            'email': 'marketing-document@example.test', 'password': 'fixture-only-not-live',
            'company_id': self.company.id, 'company_ids': [Command.link(self.company.id)],
            'group_ids': [Command.set([
                self.env.ref('base.group_user').id,
                self.env.ref('layi_workspace_auth.group_layi_workspace_browse').id,
                self.env.ref('layi_workspace_auth.group_layi_workspace_operate').id,
                self.env.ref('layi_marketing_workspace.group_layi_marketing_operator').id,
            ])],
        })
        contract = self.env['layi.native.contract'].current()
        self.mapping = self.env['layi.workspace.mapping'].create({
            'native_user_id': self.operator.id, 'actor_user_id': 'marketing-document-actor',
            'native_database_ref': contract.database_uuid, 'company_id': self.company.id,
            'application_id': contract.application_uuid, 'service_key': 'marketing',
            'mapped_roles': ['browse', 'operate'],
        })
        self.campaign = self.env['utm.campaign'].with_context(layi_marketing_company_id=self.company.id).create({
            'title': 'Human selected document campaign',
        })

    def tearDown(self):
        config['layi_marketing_workspace.native_database_ref'] = self.prior_marketing_db
        super().tearDown()

    def operations(self, actor=None):
        return self.env['layi.marketing.operations'].with_user(actor or self.operator).sudo(False).with_context(
            allowed_company_ids=[self.company.id], layi_marketing_database_ref=config['layi_marketing_workspace.native_database_ref'],
        )

    def test_actual_generation_into_idempotent_human_plain_document_draft(self):
        binding, message, attachment = self.attachment_on(self.project)
        authorization = self.authorization(binding, message, attachment)
        activated = self.activate(authorization)
        learned = self.actor(self.bea).execute(activated['synchronize'])
        generation = self.env['layi.native.source.generation'].search([
            ('generation_id', '=', activated['generation']['generationId']),
        ], limit=1)
        self.assertEqual(generation.result_json, learned)
        document = learned['documentRegistration']
        self.assertNotIn('token', document)
        self.assertEqual(document['registeredSourceId'], authorization['registeredSourceId'])
        self.assertEqual(document['nativeRevision'], '1')
        body = {
            'subject': 'Document derived draft title',
            'body_plain': learned['event']['payload']['document_text'], 'campaign_id': self.campaign.id,
            'documentRegistration': document,
            'contentRevisionDigest': learned['nativeRevisionDigest'],
            'source': {'contract': 'layi.brain.source-ingest.v1', 'documentRegistration': document},
            'requestId': str(uuid.uuid4()), 'actor': {'actorUID': self.operator.id},
        }
        with patch.object(type(self.env['mailing.mailing']), 'action_launch') as launch, patch.object(type(self.env['mailing.mailing']), 'action_schedule') as schedule:
            first = self.operations()._execute_browser('marketing.mailings.draft.prepare_from_source', body)
            repeated = self.operations()._execute_browser('marketing.mailings.draft.prepare_from_source', body)
        self.assertEqual(first, repeated)
        mailing = self.env['mailing.mailing'].browse(first['records']['id'])
        self.assertEqual((mailing.state, mailing.schedule_date, mailing.sent_date), ('draft', False, False))
        self.assertFalse(mailing.contact_list_ids or mailing.mailing_filter_ids)
        self.assertEqual((mailing.create_uid, mailing.user_id, mailing.campaign_id), (self.operator, self.operator, self.campaign))
        self.assertEqual(mailing.layi_company_id, self.company)
        self.assertEqual(first['records']['provenance']['documentRegistration'], document)
        self.assertEqual(first['records']['provenance']['contentRevisionDigest'], learned['nativeRevisionDigest'])
        self.assertNotIn('token', str(first))
        self.assertEqual(str(mailing.body_arch), '<div class="layi-document-draft">Project exports require hardware-key review.</div>')
        receipt = self.env['layi.marketing.document.receipt'].search([])
        self.assertEqual(len(receipt), 1)
        self.assertEqual(receipt.document_registration, document)
        self.assertEqual(receipt.request_hash, first['records']['provenance']['requestHash'])
        self.assertEqual(receipt.content_revision_digest, learned['nativeRevisionDigest'])
        self.assertFalse(launch.called or schedule.called)
        for transformed in (
            {**body, 'subject': 'Changed same-request title'},
            {**body, 'documentRegistration': {**document, 'nativeProjectId': str(uuid.uuid4())}},
            {**body, 'documentRegistration': {**document, 'companyId': str(uuid.uuid4())}},
            {**body, 'documentRegistration': {**document, 'registeredSourceId': str(uuid.uuid4())}},
        ):
            with self.subTest(scope='unchanged receipt'), self.assertRaises(AccessDenied):
                self.operations()._execute_browser('marketing.mailings.draft.prepare_from_source', transformed)
        second_intent = self.operations()._execute_browser('marketing.mailings.draft.prepare_from_source', {**body, 'requestId': str(uuid.uuid4())})
        self.assertNotEqual(second_intent['records']['id'], first['records']['id'])
        self.assertEqual(self.env['mailing.mailing'].search_count([('subject', '=', 'Document derived draft title')]), 2)
        self.assertEqual(self.env['layi.marketing.document.receipt'].search_count([]), 2)
        with self.assertRaises(AccessDenied):
            self.operations()._execute_browser('marketing.mailings.draft.prepare_from_source', {**body, 'actor': {'actorUID': self.bea.id}})
        with self.assertRaises(AccessDenied):
            self.env['layi.marketing.operations'].with_user(self.bea)._execute_browser('marketing.mailings.draft.prepare_from_source', body)
        with self.assertRaises(AccessDenied):
            self.env['layi.marketing.document.receipt'].with_user(self.operator).search([])
        with self.assertRaises(AccessDenied):
            self.env['layi.marketing.document.receipt'].with_user(self.operator).sudo().create({})
        self.assertFalse(self.env['mailing.trace'].search_count([('mass_mailing_id', '=', mailing.id)]))

    def test_machine_endpoint_remains_explicitly_closed(self):
        with self.assertRaises(AccessDenied):
            self.env['layi.marketing.operations']._execute_machine({}, 'not-a-service-transport')

class TestNativeMarketingDocumentHttp(TestNativeMarketingDocument, HttpCase):
    def test_registered_operation_http_is_bounded_direct_human_only(self):
        binding, message, attachment = self.attachment_on(self.project, content=b'Hardware key review <preserve>& text\nSecond line.')
        authorization = self.authorization(binding, message, attachment)
        activated = self.activate(authorization)
        learned = self.actor(self.bea).execute(activated['synchronize'])
        document = learned['documentRegistration']
        payload = {'operation': 'marketing.mailings.draft.prepare_from_source', 'body': {
            'subject': 'HTTP document draft', 'body_plain': learned['event']['payload']['document_text'],
            'campaign_id': self.campaign.id, 'documentRegistration': document,
            'contentRevisionDigest': learned['nativeRevisionDigest'],
            'source': {'contract': 'layi.brain.source-ingest.v1', 'documentRegistration': document},
            'requestId': str(uuid.uuid4()), 'actor': {'actorUID': self.operator.id},
        }}
        self.authenticate(self.operator.login, 'fixture-only-not-live')
        result = self.url_open('/layi/v1/marketing/operations', data=json.dumps(payload), headers={'Content-Type': 'application/json'})
        self.assertEqual(result.status_code, 200, result.text)
        returned = result.json()['records']
        self.assertFalse(self.env['mailing.mailing'].browse(returned['id']).contact_list_ids)
        mailing = self.env['mailing.mailing'].browse(returned['id'])
        self.assertEqual(mailing.state, 'draft')
        self.assertIn('Hardware key review &lt;preserve&gt;&amp; text<br>Second line.', mailing.body_arch)
        self.assertEqual(returned['provenance']['contentRevisionDigest'], learned['nativeRevisionDigest'])
        self.assertFalse(self.env['mailing.trace'].search_count([('mass_mailing_id', '=', returned['id'])]))
        denied = dict(payload, body=dict(payload['body'], actor={'actorUID': self.bea.id}))
        rejected = self.url_open('/layi/v1/marketing/operations', data=json.dumps(denied), headers={'Content-Type': 'application/json'})
        self.assertIn(rejected.status_code, {403, 422}, rejected.text)
        unsupported = self.url_open('/layi/v1/marketing/operations', data=json.dumps({'operation': 'layi.document.generation.create', 'body': {}}), headers={'Content-Type': 'application/json'})
        self.assertEqual(unsupported.status_code, 422)
