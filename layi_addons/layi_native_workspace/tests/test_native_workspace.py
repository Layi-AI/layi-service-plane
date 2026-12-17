# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
import base64
import hashlib
import json
import uuid

from odoo import Command
from odoo.exceptions import AccessDenied, AccessError
from odoo.tests import TransactionCase
from odoo.tools import config

from odoo.addons.layi_native_workspace.models.contracts import DELIVERY_CONTRACT, digest


COMPANY = '0a250b72-c877-4d5f-a5d6-f8e4ae464423'
INSTALLATION = 'dedadb0a-78e2-43f9-a2e8-45b5bfe58441'
WORKSPACE = 'a28cb492-d53d-4558-95d6-d8146add80ce'
DATABASE = '44b0106a-4ad9-4def-a9b0-8ac66d5d64ed'
APPLICATION = 'a6d5f3ed-997c-4473-81b7-0fa8e59e5618'
CONTRACT_BINDING = '4a2d2b2f-ad32-468b-a9d1-1df666f1111c'
TEST_KEY = b'2cab7eed-test-only-key-not-live-wh-item-pc'

class NativeWorkspaceCommon(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.prior_config = {key: config.get(key) for key in (
            'layi_native_workspace.event_signing_key', 'layi_native_workspace.delivery_signing_key',
            'layi_native_workspace.contract_authority_registration',
            'layi_native_workspace.transport_registered', 'layi_native_workspace.transport_registration',
            'layi_native_workspace.delivery_author_uid', 'layi_native_workspace.event_callback',
        )}
        config['layi_native_workspace.event_signing_key'] = base64.b64encode(b'e' * 32).decode()
        config['layi_native_workspace.delivery_signing_key'] = base64.b64encode(b'd' * 32).decode()
        cls.company = cls.env.ref('base.main_company')
        cls.company.layi_company_uuid = COMPANY
        cls.env['ir.config_parameter'].set_str('layi_native_workspace.contract_registration_version', 'ODOO-WS-001.native-v1')
        config['layi_native_workspace.contract_authority_registration'] = {
            'installationId': INSTALLATION, 'workspaceId': WORKSPACE, 'databaseRef': DATABASE,
            'applicationId': APPLICATION, 'companyId': COMPANY, 'projectId': None,
            'companyRowId': cls.company.id, 'authorityReference': 'module45-contract-registration',
            'authorityRevision': 1, 'contractVersion': 'ODOO-WS-001.native-v1',
        }
        cls.contract = cls.env['layi.native.contract'].with_context(layi_native_contract_provisioned=True).bind({
            'installationId': INSTALLATION, 'workspaceId': WORKSPACE, 'databaseRef': DATABASE,
            'applicationId': APPLICATION, 'companyId': COMPANY, 'projectId': None,
            'companyRowId': cls.company.id, 'authorityReference': 'module45-contract-registration',
            'authorityRevision': 1, 'contractVersion': 'ODOO-WS-001.native-v1',
            'bindingId': CONTRACT_BINDING,
        })
        group = cls.env.ref('layi_native_workspace.group_layi_native_operator')
        cls.users = []
        for i, name in enumerate(['Ada Native', 'Bea Worker', 'Cid Member', 'Outsider']):
            user = cls.env['res.users'].create({
                'name': name, 'login': 'native-user-' + str(uuid.uuid4())[:16],
                'company_id': cls.company.id, 'company_ids': [Command.link(cls.company.id)],
                # The fixture grants only operator; Read not Project admin.
                'share': False,
                'group_ids': [Command.set([cls.env.ref('base.group_user').id, group.id])],
            })
            cls.users.append(user)
            cls.env['layi.native.person'].bind(user,
                subject_uri=f'urn:layi:person:person-{i}', external_user_id=str(uuid.uuid4()),
                issuer='https://login.example.test/member', membership_evidence='fixture-provisioned-member-' + str(i),
            )
        cls.ada, cls.bea, cls.cid, cls.outsider = cls.users
        cls.private_group = cls.env['res.groups'].create({'name': 'Native only fixture group'})
        cls.private_group.write({'user_ids': [Command.set((cls.ada | cls.bea | cls.cid).ids)]})
        cls.project = cls.env['project.project'].create({
            'name': 'Non CRM native host record', 'privacy_visibility': 'employees',
        })
        cls.denied_project = cls.env['project.project'].create({
            'name': 'Not assigned native record', 'privacy_visibility': 'invited_users',
        })
        cls.project_key = f'odoo:project.project:{cls.project.id}'
        config['layi_native_workspace.transport_registered'] = True
        config['layi_native_workspace.transport_registration'] = {'registrationId': '1d58c93f-e3cd-4619-a2d2-a161e6dcf258', 'nativeUserId': cls.bea.id, 'contractVersion': 'ODOO-WS-001.native-v1'}
        config['layi_native_workspace.delivery_author_uid'] = cls.bea.id

    @classmethod
    def tearDownClass(cls):
        for key, value in cls.prior_config.items():
            config[key] = value
        super().tearDownClass()

    def actor(self, user=None):
        return self.env['layi.native.commands'].with_user(user or self.ada)

    def key(self, seed):
        return str(uuid.uuid4())

    def workspace_reference(self, binding):
        native = self.env['layi.native.binding'].search([('thread_id', '=', binding['threadId'])])
        from odoo.fields import Datetime
        return {
            'envelope': 'layi.workspace.reference.v1', 'referenceKey': str(uuid.uuid4()),
            'paperclip': {'companyId': COMPANY, 'projectId': None, 'issueId': str(uuid.uuid4()),
                          'runId': str(uuid.uuid4()), 'userId': None},
            'provider': {'system': 'odoo', 'kind': 'discuss.channel' if native.is_channel else 'mail.thread', 'id': str(native.record_id)},
            'providerIdentity': {'hostReference': None, 'conversationId': str(uuid.uuid4()),
                                 'threadId': native.thread_id, 'messageId': None, 'attachmentId': None},
            'ankole': {'conversationId': str(uuid.uuid4()), 'jobId': str(uuid.uuid4()), 'version': 'synthetic-proof-v1'},
            'authorityRevision': 1, 'causationId': str(uuid.uuid4()), 'operationId': str(uuid.uuid4()),
            'observedAt': Datetime.now().isoformat(),
        }

    def command(self, operation, **values):
        base = {'contract': DELIVERY_CONTRACT, 'operation': operation, 'requestId': self.key(uuid.uuid4())}
        base.update(values)
        return base

    def open_channel(self, kind, participants=None, group_id=None):
        return self.actor().execute(self.command('open_channel', channelType=kind, name='Fixture ' + kind,
            participants=[(user or self.ada).id for user in (participants or ([self.ada, self.bea, self.cid] if kind != 'direct' else [self.ada, self.bea]))], groupId=group_id))

    def assertDenied(self, callable):
        with self.cr.savepoint(), self.assertRaises((AccessDenied, AccessError, ValueError)):
            callable()


class TestNativeWorkspace(NativeWorkspaceCommon):
    def thread(self, kind):
        return self.open_channel(kind, group_id=self.private_group.id if kind == 'private' else None)

    def test_dm_group_and_private_discussions_are_actual_native_mail_threads(self):
        dm = self.thread('direct')
        native_dm = self.env['discuss.channel'].search([('id', '=', dm['resources']['resourceId'])])
        self.assertEqual(native_dm.channel_type, 'chat')
        self.assertEqual(native_dm.channel_member_ids.partner_id.user_ids.ids, [self.ada.id, self.bea.id])
        message = self.actor().execute(self.command('post_message', threadId=dm['threadId'], body={'format': 'text', 'text': 'DM <b>message</b>'}, files=[]))
        native_message = self.env['mail.message'].search([('id', '=', message['nativeMessageId'])])
        self.assertEqual(native_message.model, 'discuss.channel')
        self.assertEqual(native_message.res_id, native_dm.id)
        self.assertEqual(str(native_message.body), '<p>DM &lt;b&gt;message&lt;/b&gt;</p>')
        group = self.thread('group')
        self.assertEqual(group['scope'], 'group')
        self.assertEqual(len(group['participants']), 3)
        private = self.thread('private')
        native_private = self.env['discuss.channel'].browse(private['resources']['resourceId'])
        self.assertEqual(native_private.group_public_id, self.private_group)
        self.assertDenied(lambda: self.actor(self.outsider).execute(self.command('history', threadId=private['threadId'])))
        self.private_group.write({'user_ids': [Command.unlink(self.cid.id)]})
        self.assertDenied(lambda: self.actor(self.cid).execute(self.command('history', threadId=private['threadId'])))


    def test_revoked_membership_and_actor_edit_ceiling(self):
        group = self.thread('group')
        posted = self.actor(self.bea).execute(self.command('post_message', threadId=group['threadId'], body={'format': 'text', 'text': 'A genuine group message'}, files=[]))
        self.assertDenied(lambda: self.actor(self.cid).execute(self.command('update_message', messageId=posted['nativeMessageId'], body={'format': 'text', 'text': 'changing-author'})))
        channel = self.env['discuss.channel'].browse(group['resources']['resourceId'])
        self.env['discuss.channel.member'].search([('channel_id', '=', channel.id), ('partner_id', '=', self.bea.partner_id.id)]).unlink()
        self.assertDenied(lambda: self.actor(self.bea).execute(self.command('post_message', threadId=group['threadId'], body={'format': 'text', 'text': 'must-deny'}, files=[])))
        self.assertTrue(self.env['layi.native.event'].search_count([('event_type', '=', 'member.left')]))
        self.assertDenied(lambda: self.actor(self.bea).execute(self.command('update_message', messageId=posted['nativeMessageId'], body={'format': 'text', 'text': 'must-deny'})))

    def test_non_crm_project_record_requires_installed_descriptor(self):
        binding = self.actor().execute(self.command('open_record', recordRef=self.project_key))
        self.assertEqual(binding['scope'], 'record')
        self.assertEqual(binding['context']['projectConfinement'], 'not-established')
        row = self.actor().execute(self.command('post_message', threadId=binding['threadId'], body={'format': 'text', 'text': 'Project record thread'}, files=[]))
        native = self.env['mail.message'].browse(row['nativeMessageId'])
        self.assertEqual((native.model, native.res_id), ('project.project', self.project.id))
        self.assertTrue(self.env['layi.native.event'].search([('native_message_id', '=', native.id)]))
        self.assertDenied(lambda: self.actor().execute(self.command('open_record', recordRef='odoo:crm.lead:1')))
        self.assertDenied(lambda: self.actor().execute(self.command('open_record', recordRef=f'odoo:project.project:{self.denied_project.id}')))

    def test_attachment_manifest_readback_and_digest(self):
        group = self.thread('group')
        data = b'native file fixture'
        result = self.actor().execute(self.command('post_message', threadId=group['threadId'], body={'format': 'text', 'text': 'Attached fixture'}, files=[{'name': 'fixture.txt', 'dataBase64': base64.b64encode(data).decode()}]))
        native_message = self.env['mail.message'].browse(result['nativeMessageId'])
        raw_attachment = native_message.attachment_ids
        self.assertEqual(len(raw_attachment), 1)
        manifest = self.actor().execute(self.command('attachments', messageId=native_message.id))
        self.assertEqual(manifest['attachments'][0]['sha256'], hashlib.sha256(data).hexdigest())
        self.assertEqual(manifest['attachments'][0]['size'], len(data))
        self.assertIn('revisionDigest', manifest['attachments'][0])
        readback = self.actor().execute(self.command('read_file', attachmentId=raw_attachment.id))
        self.assertEqual(base64.b64decode(readback['dataBase64']), data)
        self.assertDenied(lambda: self.actor(self.bea).execute(self.command('update_message', messageId=native_message.id, body={'format': 'text', 'text': 'author-bypass'})))
        self.actor().execute(self.command('update_message', messageId=native_message.id, body={'format': 'text', 'text': 'Native edited'}))
        self.assertTrue(self.env['layi.native.event'].search_count([('event_type', '=', 'message.updated')]))
        self.actor().execute(self.command('delete_message', messageId=native_message.id))
        self.assertFalse(self.env['mail.message'].browse(native_message.id).exists())
        self.assertTrue(self.env['layi.native.event'].search([('event_type', '=', 'message.deleted')]))

    def test_direct_member_attribution_and_participants_mapping(self):
        dm = self.open_channel('direct', participants=[self.bea, self.ada])
        self.assertEqual(self.env['layi.native.person'].search_count([('native_user_id', '=', self.ada.id)]), 1)
        roster = self.actor().execute(self.command('directory'))
        self.assertIn('groupIds', roster['people'][0])
        with self.assertNoLogs():
            self.assertDenied(lambda: self.actor().execute(self.command('open_channel', channelType='direct', name='invalid', participants=[self.ada.id, self.bea.id, self.outsider.id], groupId=None)))

    def test_attachment_budget_and_participant_revoke_use_fixed_native_facades(self):
        group = self.thread('group')
        posted = self.actor(self.bea).execute(self.command('post_message', threadId=group['threadId'],
            body={'format': 'text', 'text': 'native metadata facts'}, files=[{
                'name': 'fixture.txt', 'dataBase64': base64.b64encode(b'abc').decode(),
            }]))
        attachment = self.env['mail.message'].browse(posted['nativeMessageId']).attachment_ids
        self.assertDenied(lambda: self.actor(self.bea).with_context(layi_native_read_budget=0, layi_native_read_count=0).execute(self.command('read_file', attachmentId=attachment.id)))
        payload = self.actor(self.bea).with_context(layi_native_read_budget=3, layi_native_read_count=0).execute(self.command('read_file', attachmentId=attachment.id))
        self.assertNotIn('data', payload)
        self.assertEqual(base64.b64decode(payload['dataBase64']), b'abc')
        self.assertDenied(lambda: self.actor(self.outsider).execute(self.command('leave_thread', threadId=group['threadId'], nativeUserId=self.cid.id)))
        removed = self.actor().execute(self.command('leave_thread', threadId=group['threadId'], nativeUserId=self.cid.id))
        self.assertTrue(removed['left'])
        self.assertDenied(lambda: self.actor(self.cid).execute(self.command('post_message', threadId=group['threadId'], body={'format': 'text', 'text': 'revoked'}, files=[])))
        self.assertDenied(lambda: self.actor().execute(self.command('acknowledge_events', threadId=group['threadId'], receiptIds=[str(uuid.uuid4())])))

    def test_delivery_reference_and_replay_admission_mismatch_is_denied(self):
        dm = self.open_channel('direct', participants=[self.bea, self.ada])
        reference = self.workspace_reference(dm)
        with self.cr.savepoint():
            wrong = dict(reference, paperclip=dict(reference['paperclip'], companyId=str(uuid.uuid4())))
            self.assertDenied(lambda: self.deliver(dm, reference=wrong))
        self.assertDenied(lambda: self.actor(self.ada).execute(self.command('deliver_message',
            deliveryId=str(uuid.uuid4()), idempotencyKey=str(uuid.uuid4()), externalId=str(uuid.uuid4()),
            threadId=dm['threadId'], body={'format': 'text', 'text': 'unregistered author'},
            context={'workerReference': reference['referenceKey'], 'projectConfinement': 'not-established', 'workspaceReference': reference},
            asUserId=self.ada.id, files=[], replyTo=None)))
        receipt = self.deliver(dm, text='scoped admitted native response')
        second = self.deliver(dm, text='scoped admitted native response', reference=reference)
        assert len(self.env['layi.native.delivery'].search([])) == 2
        self.assertNotEqual(second['deliveryId'], receipt['deliveryId'])
        self.assertDenied(lambda: self.actor(self.bea).execute(self.command('replay_delivery', deliveryId=receipt['deliveryId'], leaseId=str(uuid.uuid4()))))

    def test_delivery_bindings(self):
        dm = self.open_channel('direct', participants=[self.bea, self.ada])
        receipt = self.deliver(dm, text='Native delivered message')
        self.assertTrue(receipt['nativeDelivery'])
        self.assertEqual(len(self.env['mail.message'].search([('model', '=', 'discuss.channel'), ('res_id', '=', dm['resources']['resourceId'])])), 1)
        repeated = self.actor().execute(self.command('receipt', deliveryId=receipt['deliveryId']))
        self.assertEqual(repeated['nativeMessageId'], receipt['nativeMessageId'])
        replay = self.actor(self.bea).with_context(layi_native_transport_registration='1d58c93f-e3cd-4619-a2d2-a161e6dcf258').execute(self.command('replay_delivery', deliveryId=receipt['deliveryId'], leaseId=self.key('second-lease')))
        self.assertEqual(replay['nativeMessageId'], receipt['nativeMessageId'])
        self.assertFalse(replay['workerCompleted'])

    def deliver(self, thread, text='Delivered', unknown=False, reference=None):
        raw = self.command('deliver_message', deliveryId=self.key('delivery-' + str(uuid.uuid4())),
            idempotencyKey=self.key('idem-' + str(uuid.uuid4())), threadId=thread['threadId'],
            body={'format': 'text', 'text': text}, externalId=self.key('external-' + str(uuid.uuid4())),
            asUserId=self.bea.id, context={'workerReference': 'worker-45/' + str(uuid.uuid4()), 'projectConfinement': 'not-established'}, files=[])
        reference = reference or self.workspace_reference(thread)
        raw['context'] = {**raw['context'], 'workerReference': reference['referenceKey'], 'workspaceReference': reference}
        payload = {'deliveryId': raw['deliveryId'], 'idempotencyKey': raw['idempotencyKey'], 'externalId': raw['externalId'],
            'threadId': raw['threadId'], 'nativeRef': 'odoo:discuss.channel:' + str(thread['resources']['resourceId']),
            'authorUserId': self.bea.id, 'body': raw['body'], 'files': [], 'context': raw['context'], 'replyTo': None}
        signature = self.env['layi.native.delivery'].signature(payload)
        context = {'layi_native_delivery_admitted': True, 'layi_native_delivery_signature': signature,
                   'layi_native_transport_registration': '1d58c93f-e3cd-4619-a2d2-a161e6dcf258',
                   'layi_native_delivery_payload': payload}
        if unknown:
            # Real committed HTTP acceptance drives this branch; unit tests
            # never simulate an unknown outcome with a fabricated recipient.
            raise AssertionError('Unknown delivery requires the committed HTTP shell harness.')
        raw['replyTo'] = None
        return self.actor(self.bea).with_context(**context).execute(raw)

