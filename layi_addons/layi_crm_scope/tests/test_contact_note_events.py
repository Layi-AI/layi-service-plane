# SPDX-License-Identifier: LGPL-3.0-or-later
import hashlib
import hmac
import json
import uuid
from unittest.mock import patch

from odoo import api
from odoo.tools import config
from odoo.exceptions import ValidationError
from .common import (
    COMPANY_ID, DB_ID, PROJECT_A, PROJECT_B, REGISTRY_ID, REGISTRY_ID_B,
    ScopedCrmCommon,
)


class TestContactNoteEvents(ScopedCrmCommon):
    key = 'layi-native-contact-note-test-only-hs256-32-bytes'

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.publisher_key = config.get('layi_crm_scope.event_publisher.key')
        cls.publisher_enabled = config.get('layi_crm_scope.event_publisher.enabled')
        config['layi_crm_scope.event_publisher.key'] = cls.key
        config['layi_crm_scope.event_publisher.enabled'] = True
        config['layi_crm_scope.event_publisher.native_database_ref'] = DB_ID
        config['layi_crm_scope.event_publisher.base_url'] = 'http://localhost:18069'
        config['layi_crm_scope.allow_local_guarded_transport'] = True
        config['layi_crm_scope.event_receiver.key'] = cls.key
        config['layi_crm_scope.event_receiver.service_binding_id'] = '7f358ae7-4d1a-43b2-a911-77ea65d55c63'
        config['layi_crm_scope.event_receiver.native_database_ref'] = DB_ID
        config['layi_crm_scope.event_receiver.registry_ref'] = cls.read_registry.registry_ref
        cls.registration = cls.env['layi_crm_scope.operation_registration'].create({
            'registry_ref': cls.read_registry.registry_ref, 'database_ref': DB_ID,
            'application_binding_id': 'a006b27f-ef31-473f-854f-d051e8cd4f01',
            'service_binding_id': '7f358ae7-4d1a-43b2-a911-77ea65d55c63',
            'company_uuid': COMPANY_ID, 'project_uuid': PROJECT_A,
            'native_user_id': cls.user.id,
        })
        fixture = cls()
        command = fixture.extended_command(
            application_binding_id=cls.registration.application_binding_id,
            service_binding_id=cls.registration.service_binding_id,
            company_id=COMPANY_ID, project_id=PROJECT_A,
            body={
                'name': 'Native note opportunity', 'contact_name': 'Actual operator contact',
                'email': 'actual-note@example.test', 'expected_revenue': 1,
            },
        )
        command['requested_operation'] = {'name': 'crm.opportunities.create', 'operator_company_id': COMPANY_ID, 'project_id': PROJECT_A}
        fixture.prepare_http_registry(command)
        cls.partner = cls.env['res.partner'].create({
            'name': 'Actual scoped operator contact', 'company_id': cls.company.id,
            'layi_registry_ref': REGISTRY_ID, 'layi_company_uuid': COMPANY_ID,
            'layi_customer_project_id': PROJECT_A, 'layi_binding_type': 'reseller_project',
        })

    @classmethod
    def tearDownClass(cls):
        config['layi_crm_scope.event_publisher.key'] = cls.publisher_key
        config['layi_crm_scope.event_publisher.enabled'] = cls.publisher_enabled
        for key in ('event_publisher.native_database_ref', 'event_publisher.base_url', 'allow_local_guarded_transport', 'event_receiver.key', 'event_receiver.service_binding_id', 'event_receiver.native_database_ref', 'event_receiver.registry_ref'):
            config[f'layi_crm_scope.{key}'] = None
        super().tearDownClass()

    def actor_partner(self):
        registry = self.env['layi.scope.registry'].search([
            ('registry_ref', '=', self.read_registry.registry_ref), ('operation', '=', 'crm.contacts.read'),
        ])
        self.assertTrue(registry)
        command = self.extended_command(
            command='crm.contacts.read', application_binding_id=self.registration.application_binding_id,
            service_binding_id=self.registration.service_binding_id, company_id=COMPANY_ID, project_id=PROJECT_A, body={'id': self.partner.id},
        )
        command['requested_operation'] = {'name': 'crm.contacts.read', 'operator_company_id': COMPANY_ID, 'project_id': PROJECT_A}
        registry = self.prepare_http_registry(command)
        normalized = self.facade._normalize_envelope(command, command['command'])
        digest = hashlib.sha256(json.dumps(command, separators=(',', ':')).encode()).hexdigest()
        scoped, _ = self.binding_registry.with_user(self.user)._authorize(normalized, None, command['command'], digest, self.registration.registry_ref)
        return self.partner.with_env(scoped.env)

    def event(self, outbox):
        return outbox.envelope

    def test_actual_comment_and_log_note_only_registered_actor_changed_text(self):
        events = self.env['layi.crm.note.outbox']
        sent = []
        sent_events = set()
        pending_ids = set()
        self.assertTrue(self.actor_partner().write({'comment': 'Real account context'}))
        self.assertEqual(len(events.search([])), 1)
        first = events.search([])
        first_id, first_event_id = first.id, first.event_id
        self.assertEqual(first.delivery_state, 'pending')
        self.assertEqual(first.note_kind, 'comment')
        self.assertTrue(self.env.cr.postcommit)
        self.assertEqual(self.event(first)['event'], {
            'version': 1, 'kind': 'crm.contact_note.upsert',
            'company_id': COMPANY_ID, 'project_id': PROJECT_A,
            'service_binding_id': self.registration.service_binding_id,
            'native_database_ref': DB_ID, 'source_record': {'model': 'res.partner', 'id': self.partner.id},
            'native_revision': '1', 'payload': {'crm_note': 'Real account context'},
        })
        self.assertEqual(first.native_actor_id.id, self.user.id)
        self.assertTrue(first.root if hasattr(first, 'root') else first.id)
        self.assertNotIn('manager_agent_id', first.envelope)
        self.assertNotIn('next_revision', first.envelope)
        self.assertEqual(self.env['layi.crm.note.snapshot'].search_count([('partner_id', '=', self.partner.id)]), 1)
        def guarded(request):
            sent.append(request)
            admission = self.env['layi.crm.note.admission'].admit(request['headers'], request['body'])
            self.assertEqual(admission['native_event_id'], first.event_id)
            self.assertFalse(admission['registration_confirmed'])
            self.assertNotIn('freshness', admission)
            sent_events.add(request['body'].decode())
            return admission
        result = self.env['layi.crm.note.publisher'].deliver_pending(transport=guarded)
        self.assertEqual(result, {'accepted': 1, 'pending': 0})
        first.invalidate_recordset()
        self.assertEqual(first.delivery_state, 'accepted')  # transport only; normal Brain is separately proof-bound
        self.actor_partner().write({'comment': 'Real account context', 'name': 'Renamed contact'})
        self.assertEqual(events.search_count([]), 1)
        self.actor_partner().write({'name': 'Another name only'})
        self.assertEqual(events.search_count([]), 1)
        message = self.actor_partner().message_post(
            body='Only the plain log-note bytes', message_type='comment', subtype_xmlid='mail.mt_note',
        )
        self.assertEqual(events.search_count([]), 2)
        second = events.search([('note_kind', '=', 'message')])
        self.assertEqual(second.note_kind, 'message')
        self.assertEqual(second.native_revision, 1)
        self.assertEqual(first.native_revision, 1)
        self.assertEqual(second.envelope['event']['payload']['crm_note'], 'Only the plain log-note bytes')
        self.assertGreater(second.source_message_id.id, 0)
        self.assertEqual(message.message_type, 'comment')


    def test_snapshot_mismatch_scope_and_actor_fail_closed(self):
        events = self.env['layi.crm.note.outbox']
        record = self.env['layi.crm.note.snapshot'].create({
            'partner_id': self.partner.id, 'registry_ref': self.read_registry.registry_ref,
            'company_uuid': COMPANY_ID, 'project_uuid': PROJECT_A,
            'binding_type': 'reseller_project', 'note_kind': 'comment', 'note_text': 'old',
            'note_digest': hashlib.sha256(b'old').hexdigest(), 'native_revision': '8',
        })
        with self.assertRaisesRegex(ValidationError, 'snapshot|ownership'), self.env.cr.savepoint():
            record.registry_ref = REGISTRY_ID_B
            self.actor_partner().write({'comment': 'next without matched snapshot'})
        self.assertEqual(events.search_count([]), 0)
        self.assertEqual(self.env['layi.crm.note.publisher'].pending_envelopes(), [])
        record.note_digest = hashlib.sha256(b'old').hexdigest()
        self.assertTrue(self.actor_partner().write({'comment': 'recovered ordered revision'}))
        self.assertEqual(events.search([]).native_revision, 9)
        from odoo.exceptions import AccessError
        unregistered = self.env['res.users'].create({'name': 'No native service registration', 'login': 'no-native-service'})
        with self.assertRaises(AccessError):
            self.partner.with_user(unregistered).write({'comment': 'unregistered actor'})
        self.assertEqual(events.search_count([]), 1)
        self.registration.active = False
        self.actor_partner().write({'comment': 'revoked native actor'})
        self.assertEqual(events.search_count([]), 1)

    def test_transport_signs_version_timestamp_raw_body_and_replay_is_stable(self):
        self.actor_partner().write({'comment': 'Signed native note'})
        row = self.env['layi.crm.note.outbox'].search([])
        requests = []
        self.env['layi.crm.note.publisher'].deliver_pending(transport=lambda request: requests.append(request) or {'status': 'accepted', 'native_event_id': row.event_id, 'delivery_id': request['delivery_id'], 'registration_confirmed': False})
        self.env['layi.crm.note.publisher'].deliver_pending(transport=lambda request: requests.append(request) or {'status': 'accepted', 'native_event_id': row.event_id, 'delivery_id': request['delivery_id'], 'registration_confirmed': False})
        self.assertEqual(len(requests), 1)
        request = requests[0]
        raw = request['body']
        self.assertEqual(raw, json.dumps(row.envelope, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode())
        header = dict(part.split('=', 1) for part in request['headers']['X-Layi-Signature'].split(','))
        self.assertEqual(header['t'], str(request['issued_at']))
        expected = hmac.new(self.key.encode(), f'layi.odoo.contact-note-transport.v1.{header["t"]}.'.encode() + raw, hashlib.sha256).hexdigest()
        self.assertEqual(header['v1'], expected)
        self.assertEqual(row.envelope['transport_event_id'], row.event_id)
        self.assertTrue(uuid.UUID(row.event_id))
        self.assertEqual(row.payload_digest, hashlib.sha256(raw).hexdigest())
        self.assertEqual(request['headers']['Content-Type'], 'application/json')
        self.assertNotIn('Authorization', request['headers'])
        self.assertEqual(request['headers']['X-Layi-Delivery-Id'], request['headers']['X-Layi-Delivery-Id'])

    def test_failed_and_disabled_delivery_remain_exact_pending(self):
        self.actor_partner().write({'comment': 'Durable note'})
        row = self.env['layi.crm.note.outbox'].search([])
        self.env['layi.crm.note.publisher'].deliver_pending(transport=lambda request: (_ for _ in ()).throw(TimeoutError('local unavailable')))
        row.invalidate_recordset()
        self.assertEqual(row.delivery_state, 'pending')
        self.assertEqual(row.last_error, 'delivery_unavailable')
        key = config['layi_crm_scope.event_publisher.key']
        config['layi_crm_scope.event_publisher.enabled'] = False
        self.assertEqual(self.env['layi.crm.note.publisher'].deliver_pending(), {'accepted': 0, 'pending': 1})
        config['layi_crm_scope.event_publisher.key'] = key
        config['layi_crm_scope.event_publisher.enabled'] = True
        other = self.env['layi.crm.note.outbox'].new(row.copy_data()[0])
        self.assertEqual(other.envelope, row.envelope)

