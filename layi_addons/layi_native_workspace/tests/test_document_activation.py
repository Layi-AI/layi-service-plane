# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
"""Real Project-record attachment authorization, revision and withdrawal facts."""
import base64
import hashlib
import json
import uuid
from odoo.exceptions import AccessDenied, AccessError
from odoo.tools import config
from odoo.addons.layi_native_workspace.tests.test_native_workspace import NativeWorkspaceCommon, TEST_KEY


class TestNativeDocumentActivation(NativeWorkspaceCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.prior_document_key = config.get('layi_native_workspace.document_authorization_key')
        cls.prior_transport_key = config.get('layi_native_workspace.transport_signing_key')
        cls.document_key = b'46b-explicit-document-authority-secret-32'
        cls.transport_key = b'task49-native-host-read-signature-key'
        config['layi_native_workspace.document_authorization_key'] = base64.b64encode(cls.document_key).decode()
        config['layi_native_workspace.transport_signing_key'] = base64.b64encode(cls.transport_key).decode()

    @classmethod
    def tearDownClass(cls):
        config['layi_native_workspace.document_authorization_key'] = cls.prior_document_key
        config['layi_native_workspace.transport_signing_key'] = cls.prior_transport_key
        super().tearDownClass()

    def attachment_on(self, project, content=b'Project exports require hardware-key review.', name='project-policy.txt'):
        binding = self.actor().execute(self.command('open_record', recordRef=f'odoo:project.project:{project.id}'))
        posted = self.actor().execute(self.command('post_message', threadId=binding['threadId'],
            body={'format': 'text', 'text': 'Project attachment'},
            files=[{'name': name, 'dataBase64': base64.b64encode(content).decode()}]))
        message = self.env['mail.message'].browse(posted['nativeMessageId'])
        self.assertEqual((message.model, message.res_id), ('project.project', project.id))
        attachment = message.attachment_ids
        self.assertTrue(attachment.mimetype.startswith('text/') or name.endswith('.png') or name.endswith('.bin'))
        return binding, message, attachment

    def transport(self, native, command, operation_id=None):
        import hmac
        import hashlib
        from odoo.addons.layi_native_workspace.models.contracts import canonical
        command = {key: command[key] for key in ('contract', 'operation', 'requestId', 'authorization')}
        command['transportV2'] = {'operationId': operation_id or str(uuid.uuid4()),
            'callerAccess': 'native_host_read',
            'requestHash': hmac.new(self.transport_key, canonical(command).encode(), hashlib.sha256).hexdigest()}
        return native.with_context(layi_native_admit_execution=True).execute(command)

    def authorization(self, binding, message, attachment, **changes):
        registration = config['layi_native_workspace.contract_authority_registration']
        value = {'contractVersion': 'ODOO-WS-001.native-v1',
            'installationId': registration['installationId'], 'authorityReference': registration['authorityReference'],
            'authorityRevision': registration['authorityRevision'], 'companyId': registration['companyId'],
            'projectId': str(uuid.uuid4()), 'nativeProjectId': registration['projectId'],
            'databaseRef': registration['databaseRef'], 'applicationId': registration['applicationId'],
            'serviceBindingId': str(uuid.uuid4()), 'registeredSourceId': str(uuid.uuid4()),
            'threadId': binding['threadId'], 'nativeMessageId': message.id, 'attachmentId': attachment.id,
            **changes}
        value.pop('token', None)
        value['token'] = __import__('hmac').new(self.document_key, json.dumps(value, sort_keys=True, separators=(',', ':')).encode(), hashlib.sha256).hexdigest()
        return value

    def activate(self, authorization, actor=None, request=None):
        return (actor or self.actor(self.bea)).execute({
            'contract': 'layi.workspace.delivery.v1', 'operation': 'activate_document',
            'requestId': request or str(uuid.uuid4()), 'authorization': authorization,
        })

    def test_non_crm_attached_text_is_activated_retried_updated_and_withdrawn(self):
        binding, message, attachment = self.attachment_on(self.project)
        denied_project = self.env['project.project'].create({'name': 'Source inaccessible but retained', 'privacy_visibility': 'employees'})
        denied_binding, denied_message, denied_attachment = self.attachment_on(denied_project)
        denied_auth = self.authorization(denied_binding, denied_message, denied_attachment)
        denied_activation = self.activate(denied_auth)
        self.actor(self.bea).execute(denied_activation['synchronize'])
        denied_project.sudo().write({'privacy_visibility': 'invited_users'})
        self.assertDenied(lambda: self.activate(denied_auth))
        self.assertFalse(self.env['layi.native.source.authorization'].search([('registered_source_id', '=', denied_auth['registeredSourceId'])]).withdrawn)
        authorization = self.authorization(binding, message, attachment)
        activation = self.activate(authorization)
        self.assertEqual(activation['generation']['hostGeneration'], 1)
        command = activation['synchronize']
        first = self.actor(self.bea).execute(command)
        self.assertEqual(first['nativeRevision'], '1')
        self.assertEqual(first['event']['payload']['document_text'], 'Project exports require hardware-key review.')
        self.assertEqual(first['registeredSourceId'], authorization['registeredSourceId'])
        self.assertEqual(first['nativeMessageId'], message.id)
        self.assertEqual(first['nativeAttachmentId'], attachment.id)
        self.assertEqual(self.actor(self.bea).execute(command), first)
        repeated = self.activate(authorization, request=command['requestId'])
        self.assertEqual(repeated['generation'], activation['generation'])
        self.assertEqual(repeated['synchronize'], activation['synchronize'])
        self.assertEqual(repeated['authorization']['registeredSourceId'], activation['authorization']['registeredSourceId'])
        # A different registered source is independent, not an attack/replay.
        other = self.authorization(binding, message, attachment)
        other_activation = self.activate(other)
        self.assertNotEqual(other_activation['synchronize']['authorization']['registeredSourceId'], authorization['registeredSourceId'])
        # No bytes changed: no fabricated "new revision" of the original source.
        self.assertDenied(lambda: self.activate(authorization))
        attachment.write({'raw': b'Reserved revision then modified host bytes.'})
        reserved = self.activate(authorization)
        attachment.write({'raw': b'POSTED AFTER THE SOURCE GENERATION - must not be learned'})
        self.assertDenied(lambda: self.actor(self.bea).execute(reserved['synchronize']))
        attachment.write({'raw': b'Reserved revision then modified host bytes.'})
        self.assertEqual(self.actor(self.bea).execute(reserved['synchronize'])['event']['payload']['document_text'], 'Reserved revision then modified host bytes.')
        attachment.write({'raw': b'Now the ordinary project requires a hardware key.'})
        current = self.activate(authorization)
        updated = self.actor(self.bea).execute(current['synchronize'])
        self.assertEqual(updated['nativeRevision'], '3')
        self.assertEqual(updated['event']['payload']['document_text'], 'Now the ordinary project requires a hardware key.')
        # Original immutable generation retries; only that exact request can do so.
        self.assertEqual(self.actor(self.bea).execute(command), first)
        self.assertEqual(self.actor(self.bea).execute(current['synchronize']), updated)
        attachment.unlink()
        withdrawal = self.activate(authorization)
        self.assertTrue(withdrawal['generation']['withdrawn'])
        deleted = self.actor(self.bea).execute(withdrawal['synchronize'])
        self.assertEqual(deleted['nativeRevision'], '4')
        self.assertEqual(deleted['event'], {'version': 1, 'kind': 'workspace.document.delete', 'native_revision': '4', 'payload': {}})
        self.assertEqual(self.actor(self.bea).execute(withdrawal['synchronize']), deleted)
        self.assertDenied(lambda: self.activate(authorization))
        self.assertEqual(self.env['layi.native.source.authorization'].search_count([('registered_source_id', '=', authorization['registeredSourceId'])]), 1)
        self.assertEqual(self.env['layi.native.source.authorization'].search([('registered_source_id', '=', authorization['registeredSourceId'])]).attachment_revision, 'deleted')
        self.assertEqual(self.env['layi.native.source.generation'].search([('generation_id', '=', withdrawal['synchronize']['requestId'])]).result_json['event']['kind'], 'workspace.document.delete')

    def test_pending_generation_replays_original_operation_before_new_fingerprint(self):
        binding, message, attachment = self.attachment_on(self.project)
        authorization = self.authorization(binding, message, attachment)
        initial = self.activate(authorization)
        learned = self.actor(self.bea).execute(initial['synchronize'])
        self.assertEqual(initial['generation']['operationId'], learned['documentOperation']['operationId'])
        self.assertEqual(initial['generation']['requestHash'], learned['documentOperation']['requestHash'])
        attachment.write({'raw': b'Reserved source revision with immutable request facts.'})
        pending = self.transport(self.actor(self.bea), {'contract': 'layi.workspace.delivery.v1', 'operation': 'activate_document',
            'requestId': str(uuid.uuid4()), 'authorization': authorization})
        pending_row = self.env['layi.native.source.generation'].search([
            ('generation_id', '=', pending['generation']['generationId'])], limit=1)
        self.assertEqual(pending_row.request_hash, pending['generation']['requestHash'])
        with self.assertRaises(AccessDenied):
            rejected = dict(pending, requestId=str(uuid.uuid4()))
            rejected.pop('transportV2')
            self.actor(self.bea).with_context(layi_native_admit_execution=True).execute(rejected)
        import hmac
        from odoo.addons.layi_native_workspace.models.contracts import canonical
        expected = {key: pending['synchronize'][key] for key in ('contract', 'operation', 'requestId', 'authorization')}
        self.assertEqual(pending['synchronize']['transportV2']['requestHash'], hmac.new(self.transport_key, canonical(expected).encode(), 'sha256').hexdigest())
        self.transport(self.actor(self.bea), pending['synchronize'], operation_id=pending['generation']['operationId'])
        resumed = self.transport(self.actor(self.bea), {'contract': 'layi.workspace.delivery.v1', 'operation': 'activate_document',
            'requestId': str(uuid.uuid4()), 'authorization': authorization}, operation_id=pending['generation']['operationId'])
        self.assertEqual(resumed['generation']['generationId'], pending['generation']['generationId'])
        self.assertEqual(resumed['generation']['requestHash'], pending['generation']['requestHash'])
        self.assertNotEqual(resumed['generation']['operationId'], initial['generation']['operationId'])
        self.assertNotEqual(resumed['generation']['requestHash'], initial['generation']['requestHash'])
        self.assertEqual(resumed['generation']['generationId'], pending['synchronize']['requestId'])
        self.assertEqual(resumed['documentOperation'], pending['documentOperation'])
        self.assertEqual(self.env['layi.native.source.generation'].search_count([('authorization_id.registered_source_id', '=', authorization['registeredSourceId'])]), 2)
        completed = self.transport(self.actor(self.bea), resumed['synchronize'], operation_id=pending['generation']['operationId'])
        self.assertEqual(completed['documentOperation'], resumed['documentOperation'])

    def test_observation_and_foreign_record_do_not_register_permanent_knowledge(self):
        binding, message, attachment = self.attachment_on(self.project, b'merely observed')
        self.assertFalse(self.env['layi.native.source.authorization'].search([]))
        self.assertTrue(self.env['layi.native.event'].search([('native_message_id', '=', message.id)]))
        with self.assertRaises((AccessDenied, AccessError, ValueError)):
            self.actor(self.bea).execute({'contract': 'layi.workspace.delivery.v1', 'operation': 'activate_document',
                'requestId': str(uuid.uuid4()), 'attachmentId': attachment.id})
        self.assertFalse(self.env['layi.native.source.authorization'].search([]))
        # An actual ordinary worker without access to the invited-only host project never reads bytes.
        private = self.env['project.project'].create({'name': 'Private with actual business file', 'privacy_visibility': 'employees'})
        binding_private, message_private, attachment_private = self.attachment_on(private, b'private')
        private.privacy_visibility = 'invited_users'
        authorization = self.authorization(binding_private, message_private, attachment_private)
        self.assertDenied(lambda: self.activate(authorization))
        bad = self.authorization(binding, message, attachment)
        bad['token'] = '0' * 64
        self.assertDenied(lambda: self.activate(bad))
        self.assertFalse(self.env['layi.native.source.authorization'].search([]))

    def test_exact_utf8_boundary_and_unsupported_host_types(self):
        binding, message, attachment = self.attachment_on(self.project, ('é' * 16_384).encode())
        activation = self.activate(self.authorization(binding, message, attachment))
        result = self.actor(self.bea).execute(activation['synchronize'])
        self.assertEqual(len(result['event']['payload']['document_text'].encode()), 32_768)
        for name, content, read_attachment in [('oversize.txt', b'x' * 32_769, None), ('binary.png', b'png', None), ('x' * 201 + '.txt', b'text', None)]:
            binding, message, attachment = self.attachment_on(self.project, content, name)
            if name.endswith('.png'):
                attachment.mimetype = 'image/png'
            before = self.env['layi.native.source.generation'].search_count([])
            self.assertDenied(lambda: self.activate(self.authorization(binding, message, attachment)))
            self.assertEqual(self.env['layi.native.source.generation'].search_count([]), before)

class TestNativeDocumentSecurity(TestNativeDocumentActivation):
    def signed_generation(self):
        owner = self
        # NativeWorkspaceCommon already initialized this TransactionCase; use its current actor scope.
        owner.setUp = lambda: None
        owner.env = self.env
        owner.cr = self.cr
        binding, message, attachment = owner.attachment_on(self.project, b'immutable generation bytes')
        auth = owner.authorization(binding, message, attachment)
        config['layi_native_workspace.document_authorization_key'] = base64.b64encode(owner.document_key).decode()
        activation = owner.activate(auth)
        result = owner.actor(owner.bea).execute(activation['synchronize'])
        return result, auth, owner.document_key

    def test_file_type_and_size_rejection_leaves_no_registered_pending_source(self):
        native = self
        native.setUp = lambda: self.setUp()
        native.env = self.env
        native.cr = self.cr
        for name, content in [('oversize.txt', b'x' * 32769), ('invalid.bin', b'\xff\x00')]:
            binding, message, attachment = native.attachment_on(self.project, content, name)
            self.env.cr.execute('savepoint document_reject_test')
            try:
                with self.assertRaises((AccessDenied, AccessError, ValueError)):
                    native.activate(native.authorization(binding, message, attachment))
            finally:
                self.env.cr.execute('rollback to document_reject_test')
            self.assertFalse(self.env['layi.native.source.authorization'].search([]))

    def test_ordinary_uid_cannot_orm_mutate_or_rebind_history_even_with_context(self):
        result, auth, key = self.signed_generation()
        current = self.env['layi.native.source.authorization'].search([
            ('registered_source_id', '=', result['registeredSourceId']),
        ], limit=1)
        generation = self.env['layi.native.source.generation'].search([
            ('authorization_id', '=', current.id), ('native_revision', '=', 1),
        ])
        # A regular employee with the addon operator group has no CRU/D rights on source records.
        original_bytes = generation.document_bytes
        for model in (current, generation):
            for operation in ('create', 'write', 'unlink'):
                with self.cr.savepoint(), self.assertRaises((AccessDenied, AccessError, ValueError)):
                    actor_model = self.env[model._name].with_user(self.bea).sudo()
                    target = actor_model.browse(model.id)
                    if operation == 'create':
                        if model == current:
                            target.create({'registration_request_id': str(uuid.uuid4()), 'registered_source_id': str(uuid.uuid4()),
                                'attachment_revision': 'v', 'document_name': 'forged', 'company_id': auth['companyId'],
                                'project_id': auth['projectId'], 'service_binding_id': auth['serviceBindingId'],
                                'native_database_ref': auth['databaseRef'], 'native_thread_id': auth['threadId'],
                                'native_message_id': auth['nativeMessageId'], 'native_attachment_id': auth['attachmentId'],
                                'authority_revision': auth['authorityRevision'], 'authority_reference': auth['authorityReference']})
                        else:
                            target.create({'authorization_id': current.id, 'generation_id': str(uuid.uuid4()), 'host_generation': 2,
                                'reserved_native_revision': 2, 'attachment_revision': 'v', 'document_name': 'forged',
                                'withdrawn': False, 'document_bytes': 'bW9kaWZpZWQ=', 'document_mimetype': 'text/plain'})
                    elif operation == 'write':
                        target.write({'withdrawn': True})
                    else:
                        target.unlink()
                    if operation == 'create':
                        target.write({'withdrawn': True})
        self.assertEqual(current.registered_source_id, result['registeredSourceId'])
        self.assertFalse(current.withdrawn)
        self.assertEqual(generation.document_bytes, original_bytes)
        with self.cr.savepoint(), self.assertRaises((AccessDenied, AccessError, ValueError)):
            native = self.env['layi.native.document.authorization'].with_user(self.bea)
            native.synchronize(str(uuid.uuid4()), auth)
        self.assertFalse(current.withdrawn)
        self.assertEqual(generation.document_bytes, original_bytes)
        with self.cr.savepoint(), self.assertRaises((AccessDenied, AccessError, ValueError)):
            guarded = native._model('layi.native.source.generation', auth, current.registration_request_id)
            guarded.browse(generation.id).write({'native_revision': 99, 'event_json': {}, 'result_json': {}})
        with self.cr.savepoint(), self.assertRaises((AccessDenied, AccessError, ValueError)):
            history = {'native_revision': 3, 'event_json': {'kind': 'forged'}, 'result_json': {'nativeRevision': '3'}}
            forged = native._model('layi.native.source.generation', auth, current.registration_request_id)
            forged.browse(generation.id).write(history)
        self.assertEqual(generation.native_revision, 1)
        self.assertEqual(generation.document_bytes, original_bytes)

    def test_deleted_record_or_thread_uses_retained_source_fact_for_delete_event(self):
        result, auth, key = self.signed_generation()
        attachment = self.env['ir.attachment'].browse(result['nativeAttachmentId'])
        binding = self.env['layi.native.binding'].search([('thread_id', '=', result['nativeThreadId'])], limit=1)
        # Actual deletion of the already-learned native attachment retains no readable bytes.
        attachment.unlink()
        self.assertFalse(attachment.exists())
        activation = self.env['layi.native.commands'].with_user(self.bea).execute({
            'contract': 'layi.workspace.delivery.v1', 'operation': 'activate_document',
            'requestId': str(uuid.uuid4()), 'authorization': auth,
        })
        self.assertTrue(activation['generation']['withdrawn'])
        withdrawn = self.env['layi.native.commands'].with_user(self.bea).execute(activation['synchronize'])
        self.assertEqual(withdrawn['event']['kind'], 'workspace.document.delete')
        self.assertEqual(withdrawn['registeredSourceId'], result['registeredSourceId'])
        self.assertEqual(withdrawn['nativeAttachmentId'], result['nativeAttachmentId'])
        another, auth_again, unused = self.signed_generation()
        lost_binding = self.env['layi.native.binding'].search([('thread_id', '=', another['nativeThreadId'])], limit=1)
        lost_binding.sudo().write({'active': False})
        replay = self.env['layi.native.commands'].with_user(self.bea).execute({
            'contract': 'layi.workspace.delivery.v1', 'operation': 'activate_document',
            'requestId': str(uuid.uuid4()), 'authorization': auth_again,
        })
        self.assertTrue(replay['generation']['withdrawn'])
        deleted = self.env['layi.native.commands'].with_user(self.bea).execute(replay['synchronize'])
        self.assertEqual(deleted['event']['kind'], 'workspace.document.delete')
