# SPDX-License-Identifier: LGPL-3.0-or-later
"""Ordinary real-commit harness for a small isolated odoo-bin shell database."""
import hashlib
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from odoo import Command, api
from odoo.modules.registry import Registry
from odoo.tools import config

from .common import AGENT_ID, COMPANY_ID, DB_ID, PROJECT_A, REGISTRY_ID, ScopedCrmState


class OrdinaryCommittedContactNoteHarness:
    key = 'layi-committed-contact-note-test-only-hs256-32-bytes'

    def __init__(self, env):
        if os.environ.get('LAYI_COMMITTED_CONTACT_NOTE_TEST_DATABASE') != env.cr.dbname or not env.cr.dbname.startswith('contact_note_proof_'):
            raise RuntimeError('Run only in an explicitly selected small isolated contact-note proof database')
        if env['layi.scope.registry'].search([]) or env['layi.crm.note.outbox'].search_count([]):
            raise RuntimeError('The committed harness requires a freshly initialized synthetic database')
        self.fixture = ScopedCrmState()
        self.fixture.env = env
        company = env.ref('base.main_company')
        company.layi_company_uuid = COMPANY_ID
        user = env['res.users'].create({
            'name': 'Committed fixture scoped service', 'login': 'committed-fixture-scoped-service',
            'company_id': company.id, 'company_ids': [Command.link(company.id)],
            'group_ids': [Command.link(env.ref('base.group_user').id), Command.unlink(env.ref('base.group_public').id), Command.link(env.ref('layi_crm_scope.group_layi_crm_service').id)],
            'active': True,
        })
        registration_record = env['layi.scope.registry'].create({
            'registry_ref': REGISTRY_ID, 'db_uuid': DB_ID, 'company_uuid': COMPANY_ID,
            'project_uuid': PROJECT_A, 'actor_id': AGENT_ID,
            'application_id': 'a006b27f-ef31-473f-854f-d051e8cd4f01',
            'service_id': '7f358ae7-4d1a-43b2-a911-77ea65d55c63',
            'authority_revision': 1, 'revoked': False, 'operation': 'crm.opportunities.create',
            'actor_class': 'worker', 'binding_type': 'reseller_project',
        })
        self.registry = Registry(env.cr.dbname)
        read_record = registration_record.copy({'operation': 'crm.contacts.read'})
        self.registry = Registry(env.cr.dbname)
        self.fixture.company = company
        self.fixture.user = user
        self.fixture.facade = env['layi.crm.operations'].with_user(user)
        self.fixture.binding_registry = env['layi.scope.registry']
        self.fixture.read_registry = read_record
        config['layi_crm_scope_fixture_registry'] = True
        self.received = []
        self.failures = []
        self.fail_next = False
        self.lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                if outer.fail_next:
                    outer.fail_next = False
                    self.send_error(503, 'Synthetic receiver unavailable')
                    self.wfile.flush()
                    return
                raw = self.rfile.read(int(self.headers['Content-Length']))
                try:
                    with outer.registry.cursor() as cr:
                        receiver_env = api.Environment(cr, api.SUPERUSER_ID, {})
                        event_id = self.headers['X-Layi-Event-Id']
                        cr.execute('SELECT event_id FROM layi_crm_note_outbox WHERE event_id=%s', (event_id,))
                        if cr.fetchone() is None:
                            raise AssertionError('Event was not previously committed')
                        admission = receiver_env['layi.crm.note.admission'].admit(dict(self.headers), raw)
                        assert admission['status'] == 'accepted'
                        assert admission['delivery_id'] == self.headers['X-Layi-Delivery-Id']
                    outer.received.append({
                        'headers': dict(self.headers), 'payload': json.loads(raw),
                        'admission': admission,
                    })
                except Exception as error:
                    outer.failures.append(str(error))
                    self.send_error(400, str(error))
                    return
                payload = json.dumps(admission).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        self.server = HTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        config['layi_crm_scope.event_publisher.key'] = self.key
        config['layi_crm_scope.event_publisher.enabled'] = True
        config['layi_crm_scope.event_publisher.native_database_ref'] = DB_ID
        config['layi_crm_scope.event_publisher.base_url'] = f'http://127.0.0.1:{self.server.server_port}'
        config['layi_crm_scope.allow_local_guarded_transport'] = True
        config['layi_crm_scope.event_receiver.key'] = self.key
        config['layi_crm_scope.event_receiver.service_binding_id'] = '7f358ae7-4d1a-43b2-a911-77ea65d55c63'
        config['layi_crm_scope.event_receiver.native_database_ref'] = DB_ID
        config['layi_crm_scope.event_receiver.registry_ref'] = REGISTRY_ID
        self.registration = env['layi_crm_scope.operation_registration'].create({
            'registry_ref': self.fixture.read_registry.registry_ref, 'database_ref': DB_ID,
            'application_binding_id': 'a006b27f-ef31-473f-854f-d051e8cd4f01',
            'service_binding_id': '7f358ae7-4d1a-43b2-a911-77ea65d55c63',
            'company_uuid': COMPANY_ID, 'project_uuid': PROJECT_A,
            'native_user_id': self.fixture.user.id,
        })
        self.partner = env['res.partner'].create({
            'name': 'Committed scoped operator contact', 'company_id': self.fixture.company.id,
            'layi_registry_ref': REGISTRY_ID, 'layi_company_uuid': COMPANY_ID,
            'layi_customer_project_id': PROJECT_A, 'layi_binding_type': 'reseller_project',
        })
        env.cr.commit()
        self.partner_id = self.partner.id
        self.company_id = self.fixture.company.id
        self.uid = self.fixture.user.id
        self.user_ref = id(self.fixture.user)
        self.binding_ref = self.fixture.read_registry.registry_ref
        self.application_binding_id = self.registration.application_binding_id
        self.service_binding_id = self.registration.service_binding_id

    def actor(self, env):
        command = self.fixture.extended_command(
            command='crm.contacts.read',
            application_binding_id=self.application_binding_id,
            service_binding_id=self.service_binding_id,
            company_id=COMPANY_ID, project_id=PROJECT_A, body={'id': self.partner_id},
            requested_operation={'name': 'crm.contacts.read', 'operator_company_id': COMPANY_ID, 'project_id': PROJECT_A},
        )
        self.fixture.prepare_http_registry(command)
        registry = env['layi.scope.registry'].sudo().search([
            ('registry_ref', '=', self.binding_ref), ('operation', '=', 'crm.contacts.read'),
        ])
        registry.application_id = self.application_binding_id
        registry.service_id = self.service_binding_id
        normalized = env['layi.crm.operations']._normalize_envelope(command, 'crm.contacts.read')
        digest = hashlib.sha256(json.dumps(command, separators=(',', ':')).encode()).hexdigest()
        scoped, _ = registry.with_user(self.uid)._authorize(normalized, None, 'crm.contacts.read', digest, registry.registry_ref)
        partner = env['res.partner'].browse(self.partner_id).with_env(env)
        return partner.with_env(scoped.env)

    def rows(self):
        with self.registry.cursor() as cr:
            cr.execute('SELECT * FROM layi_crm_note_outbox ORDER BY id')
            return cr.dictfetchall()

    def snapshots(self):
        with self.registry.cursor() as cr:
            cr.execute('SELECT * FROM layi_crm_note_snapshot')
            return cr.dictfetchall()

    def commit(self, env):
        env.cr.commit()
        assert not self.failures, self.failures

    def check_matching(self):
        snapshots = {(s['partner_id'], s['note_kind']): s for s in self.snapshots()}
        for row in self.rows():
            snap = snapshots[(row['partner_id'], row['note_kind'])]
            assert row['registry_ref'] == snap['registry_ref']
            delivery_snapshot = row['delivery_snapshot']
            assert delivery_snapshot
            for key in ('registry_ref', 'company_uuid', 'project_uuid', 'binding_type'):
                assert delivery_snapshot[key] == snap[key]
            assert delivery_snapshot['native_revision'] == str(row['native_revision'])
            assert row['envelope']['source_revision'] == 'layi-scope-v1:1'
            assert (row['envelope']['event']['company_id'], row['envelope']['event']['project_id']) == (snap['company_uuid'], snap['project_uuid'])
            assert delivery_snapshot['note_text'] == row['envelope']['event']['payload']['crm_note']
            assert delivery_snapshot['note_digest'] == row['payload_digest'] or delivery_snapshot['note_digest'] == hashlib.sha256(row['envelope']['event']['payload']['crm_note'].encode()).hexdigest()
            assert str(row['native_revision']) == row['envelope']['event']['native_revision']


def run(env, retry=False):
    harness = OrdinaryCommittedContactNoteHarness(env)
    try:
        actor = harness.actor(env)
        actor.write({'comment': 'Committed comment'})
        assert len(harness.received) == 0
        harness.commit(env)
        assert len(harness.received) == 1
        assert harness.thread.is_alive()
        assert len(harness.rows()) == 1
        assert harness.rows()[0]['delivery_state'] == 'accepted'
        assert not harness.rows()[0]['delivery_attempt_id']
        assert harness.rows()[0]['delivery_attempts'] == 1
        original_delivery_id = harness.received[0]['headers']['X-Layi-Delivery-Id']
        if retry:
            actor = harness.actor(env)
            harness.fail_next = True
            actor.write({'comment': 'Second generation to fail delivery'})
            harness.commit(env)
            row = next(row for row in harness.rows() if row['envelope']['event']['payload']['crm_note'] == 'Second generation to fail delivery')
            failed = dict(row)
            assert row['native_revision'] == 2
            assert row['delivery_state'] == 'pending'
            assert row['delivery_attempts'] == 1
            assert row['last_error'] == 'delivery_unavailable'
            assert not row['delivery_attempt_id']
            assert not row['accepted_at']
            matching_snapshot = next(s for s in harness.snapshots() if s['note_kind'] == 'comment')
            assert row['delivery_snapshot']['note_text'] == matching_snapshot['note_text']
            assert row['delivery_snapshot']['note_digest'] == matching_snapshot['note_digest']
            assert row['delivery_snapshot']['native_revision'] == '2'
            assert not harness.failures
            before_receivers = len(harness.received)
            harness.actor(env).message_post(body='Next generation log note', message_type='comment', subtype_xmlid='mail.mt_note')
            assert dict(next(row for row in harness.rows() if row['id'] == failed['id'])) == failed
            harness.commit(env)
            assert len(harness.received) == before_receivers + 2
            retries = [item for item in harness.received if item['headers']['X-Layi-Event-Id'] == failed['event_id']]
            assert len(retries) == 1
            retry = retries[0]
            assert retry['payload']['source_revision'] == 'layi-scope-v1:1'
            assert retry['headers']['X-Layi-Delivery-Id'] != original_delivery_id
            assert retry['admission']['delivery_id'] == retry['headers']['X-Layi-Delivery-Id']
            rows = harness.rows()
            retried = next(row for row in rows if row['id'] == failed['id'])
            assert retried['event_id'] == failed['event_id']
            assert retried['delivery_state'] == 'accepted' and retried['delivery_attempts'] == 2
            assert rows[-1]['note_kind'] == 'message' and rows[-1]['delivery_attempts'] == 1
        else:
            harness.actor(env).message_post(body='Committed log note', message_type='comment', subtype_xmlid='mail.mt_note')
            harness.commit(env)
            assert len(harness.received) == 2
        harness.check_matching()
    finally:
        harness.server.shutdown()
        harness.server.server_close()
        harness.thread.join(timeout=1)
    print('REAL_COMMITTED_PROOF PASSED', 'retry' if retry else 'both_channels')
    return {
        'retry': retry,
        'events': [(row['id'], row['event_id'], row['note_kind'], row['delivery_state'], row['delivery_attempts'], row['native_revision']) for row in harness.rows()],
        'delivery_ids': [r['headers']['X-Layi-Delivery-Id'] for r in harness.received],
        'db': harness.registry.db_name,
    }
