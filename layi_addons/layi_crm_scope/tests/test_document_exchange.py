# SPDX-License-Identifier: LGPL-3.0-or-later
import base64
import hashlib
import uuid

from odoo.exceptions import AccessError, AccessDenied, MissingError, UserError

from .common import COMPANY_ID, PROJECT_A, PROJECT_B, REGISTRY_ID_B, ScopedCrmCommon


class TestDocumentExchange(ScopedCrmCommon):
    def _registry(self, operation, registry_ref):
        command = self.extended_command(
            command=operation,
            origin={'task_id': str(uuid.uuid4()), 'run_id': str(uuid.uuid4()), 'job_id': '41027'},
            requested_operation={'name': operation, 'operator_company_id': COMPANY_ID, 'project_id': PROJECT_A},
        )
        self.binding_registry.create({
            'registry_ref': registry_ref, 'db_uuid': command['database_ref'],
            'company_uuid': COMPANY_ID, 'project_uuid': PROJECT_A,
            'actor_id': command['actor']['actor_id'], 'actor_class': 'worker', 'actor_agent_id': command['actor']['agent_id'],
            'application_id': command['application_binding_id'], 'service_id': command['service_binding_id'],
            'service_key': 'sales', 'operation': operation, 'binding_type': 'reseller_project',
        })
        return command

    def _fresh(self, command, body):
        """Same current grant, a distinct operation request and its own identity."""
        return {**command, 'id': str(uuid.uuid4()), 'request_id': str(uuid.uuid4()),
                'operation_id': str(uuid.uuid4()), 'body': body,
                'origin': {'task_id': str(uuid.uuid4()), 'run_id': str(uuid.uuid4()), 'job_id': '41027'}}

    def _attachment(self, raw):
        return self.env['ir.attachment'].create({
            'name': 'native-note.txt', 'type': 'binary', 'mimetype': 'text/plain',
            'raw': raw, 'res_model': 'res.partner', 'res_id': self.contact.id,
            'company_id': self.company.id, 'layi_registry_ref': self.read_ref,
            'layi_customer_project_id': PROJECT_A, 'layi_company_uuid': COMPANY_ID,
            'layi_binding_type': 'reseller_project',
        })

    def setUp(self):
        super().setUp()
        self.read_ref = str(uuid.uuid4())
        self.release_ref = self.read_ref
        self.contact = self.env['res.partner'].create({
            'name': 'Document contact', 'company_id': self.company.id,
            'layi_registry_ref': self.read_ref,
            'layi_customer_project_id': PROJECT_A, 'layi_company_uuid': COMPANY_ID,
            'layi_binding_type': 'reseller_project',
        })
        self.read_command = self._registry('crm.attachments.read', self.read_ref)
        self.release_command = self._registry('crm.results.release', self.release_ref)

    def test_reads_bytes_and_releases_replayable_result_without_arbitrary_fields(self):
        raw = b'Report:\nExact account fact.\n'
        attachment = self._attachment(raw)
        command = dict(self.read_command, body={
            'native_attachment_id': attachment.id, 'record_id': self.contact.id,
        })
        receipt = self.execute(command, self.read_ref)
        dto = receipt['records']['attachment']
        self.assertEqual(dto['native_attachment_id'], attachment.id)
        self.assertEqual(dto['record'], {'model': 'res.partner', 'id': self.contact.id})
        self.assertEqual(base64.b64decode(dto['content']), raw)
        self.assertEqual(dto['byte_size'], len(raw))
        self.assertEqual(dto['digest'], hashlib.sha256(raw).hexdigest())
        self.assertEqual(dto['content_kind'], 'utf8_text')
        self.assertGreater(attachment.layi_native_revision, 0)

        artifact = {
            'artifact_id': str(uuid.uuid4()), 'artifact_revision_id': str(uuid.uuid4()),
            'attachment_id': str(uuid.uuid4()), 'content': base64.b64encode(raw).decode(),
            'filename': 'research.txt', 'content_type': 'text/plain', 'source_class': 'worker',
        }
        result_command = dict(self.release_command, body={'attachment_record_id': self.contact.id, 'artifact': artifact})
        result = self.execute(result_command, self.release_ref)
        release = result['records']['result']
        produced = self.env['layi.attachment.release'].search([
            ('native_revision_id', '=', release['native_record_attachment_id']),
        ], limit=1)
        self.assertEqual(produced.attachment_id._layi_text(), raw.decode('utf-8'))
        self.assertEqual(produced.proof['source'], 'paperclip_worker')
        self.assertEqual(produced.artifact_revision_id, artifact['artifact_revision_id'])
        self.assertEqual(produced.proof['artifact_id'], artifact['artifact_id'])
        self.assertEqual(release['native_digest'], hashlib.sha256(raw).hexdigest())
        self.assertEqual(self.execute(dict(result_command), self.release_ref), result)

        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.execute({**result_command, 'body': {
                'attachment_record_id': self.contact.id,
                'artifact': dict(artifact, filename='tampered.txt', content=base64.b64encode(b'tampered').decode()),
            }}, self.release_ref)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            self.execute(self._fresh(command, {
                'native_attachment_id': attachment.id, 'attachment_record_id': self.contact.id,
            }), self.read_ref)

    def test_contact_change_and_restricted_byte_content_fail_closed(self):
        attachment = self._attachment(b'\xff\xfe')
        with self.assertRaises((UserError, AccessError)), self.env.cr.savepoint():
            self.execute(dict(self.read_command, body={
                'native_attachment_id': attachment.id, 'record_id': self.contact.id,
            }), self.read_ref)
        other_contact = self.env['res.partner'].create({
            'name': 'Other project contact', 'company_id': self.company.id,
            'layi_registry_ref': REGISTRY_ID_B, 'layi_customer_project_id': PROJECT_B,
            'layi_company_uuid': COMPANY_ID, 'layi_binding_type': 'reseller_project',
        })
        with self.assertRaises(MissingError), self.env.cr.savepoint():
            self.execute(dict(self.read_command, body={
                'native_attachment_id': attachment.id, 'record_id': other_contact.id,
            }), self.read_ref)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            self.execute(dict(self.read_command, body={
                'native_attachment_id': attachment.id, 'record_id': self.contact.id,
                'attachment': None,
            }), self.read_ref)
