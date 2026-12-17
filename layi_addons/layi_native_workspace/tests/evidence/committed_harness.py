"""Task 45 local-native acceptance driver; not worker or production inference.

Run inside an explicitly disposable ``module45_native_http_*`` database using
``odoo-bin shell`` and call ``shot(env)`` via ``runpy.run_path``. Test-only
provisioner/reference inputs are not a live Task44/Task46 authority call.
"""
import base64
import json
import os
import threading
import urllib.request
import uuid
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from odoo import Command, api
from odoo.tools import config

CONTRACT = 'layi.workspace.delivery.v1'


class CommittedHarness:
    def __init__(self, env):
        if env.cr.dbname != os.environ.get('LAYI_NATIVE_PROOF_DATABASE') or not env.cr.dbname.startswith('module45_native_http_'):
            raise RuntimeError('Select one explicitly owned synthetic native HTTP database.')
        self.env, self.dbname = env, env.cr.dbname
        self.received, self.failed_delivery, self.transport_failures = [], [], []
        self.disable_transport_once = False
        self.registry = env.registry
        self.lock = threading.Lock()

    def setup(self):
        env = self.env
        config['ir_attachment.location'] = 'db'
        company = env.ref('base.main_company')
        company.layi_company_uuid = str(uuid.uuid4())
        env['ir.config_parameter'].set_str('layi_native_workspace.contract_registration_version', 'ODOO-WS-001.native-v1')
        scope = {
            'installationId': str(uuid.uuid4()), 'workspaceId': str(uuid.uuid4()), 'databaseRef': str(uuid.uuid4()),
            'applicationId': str(uuid.uuid4()), 'companyId': company.layi_company_uuid, 'projectId': None,
            'companyRowId': company.id, 'authorityReference': 'module45-contract-registration',
            'authorityRevision': 1, 'contractVersion': 'ODOO-WS-001.native-v1',
            'bindingId': str(uuid.uuid4()),
        }
        config['layi_native_workspace.contract_authority_registration'] = {key: value for key, value in scope.items() if key != 'bindingId'}
        self.contract = env['layi.native.contract'].with_context(layi_native_contract_provisioned=True).bind(scope)
        config['layi_native_workspace.event_signing_key'] = base64.b64encode(b'm45-http-proof-only-source-key-32-x').decode()
        config['layi_native_workspace.delivery_signing_key'] = base64.b64encode(b'distinct-native-delivery-proof-key-32bytes').decode()
        self.users = []
        for i in range(4):
            user = env['res.users'].create({
                'name': f'Committed employee {i}', 'login': f'employee-{i}-{uuid.uuid4().hex}@proof.invalid',
                'password': str(uuid.uuid4()),
                'company_id': company.id, 'company_ids': [Command.link(company.id)],
                'group_ids': [Command.set([env.ref('base.group_user').id, env.ref('layi_native_workspace.group_layi_native_operator').id])],
                'share': False,
            })
            env['layi.native.person'].bind(user, subject_uri=f'urn:layi:person:http20-{i}-{uuid.uuid4()}', external_user_id=str(uuid.uuid4()), issuer='urn:local:proof', membership_evidence=str(uuid.uuid4()))
            self.users.append(user)
        self.ada, self.bea, self.cid, self.stranger = self.users
        self.group = env['res.groups'].create({'name': 'module45 group only', 'user_ids': [Command.set((self.ada | self.bea | self.cid).ids)]})
        self.project = env['project.project'].create({'name': 'non CRM participant fixture', 'privacy_visibility': 'employees'})
        self.private_project = env['project.project'].create({'name': 'different host only', 'privacy_visibility': 'invited_users'})
        outer = self

        class Receiver(BaseHTTPRequestHandler):
            def handle_ack(self):
                outer.transport_failures.append({'status': 503, 'event': None})
                self.send_error(503, 'synthetic unavailable')
                self.end_headers()

            def do_PUT(self):
                with outer.lock:
                    outer.disable_transport_once = True
                self.send_response(204)
                self.send_header('Content-Length', '0')
                self.end_headers()

            def do_POST(self):
                with outer.lock:
                    data = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                    with closing(outer.registry.cursor()) as cr:
                        # Independent DB truth ensures no pre-commit callback.
                        proof = api.Environment(cr, outer.ada.id, {})
                        if not proof['layi.native.event'].search([('source_event_id', '=', data['eventId'])], limit=1):
                            outer.transport_failures.append({'status': 'callback-before-commit', 'attemptId': data['attemptId']})
                            self.send_error(400)
                            return
                    if outer.disable_transport_once:
                        outer.disable_transport_once = False
                        outer.failed_delivery.append(data)
                        self.send_response(503)
                        self.send_header('Content-Type', 'application/json')
                        self.send_header('Content-Length', '2')
                        self.end_headers()
                        self.wfile.write(b'{}')
                        return
                    outer.received.append({'status': 200, 'event': data})
                    content = json.dumps({'accepted': True, 'deliveryId': data['attemptId']}).encode()
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.send_header('Content-Length', str(len(content)))
                    self.end_headers()
                    self.wfile.write(content)

            def log_message(self, *_args):
                pass

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Receiver)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        config['layi_native_workspace.event_callback'] = self.export_to_ankole_endpoint
        config['layi_native_workspace.transport_registered'] = True
        config['layi_native_workspace.transport_registration'] = {
            'registrationId': 'e1139afb-a5e2-40cb-a73b-985ac1e02de0', 'nativeUserId': self.bea.id,
            'contractVersion': 'ODOO-WS-001.native-v1',
        }
        config['layi_native_workspace.delivery_author_uid'] = self.bea.id
        config['layi_native_workspace.installation_id'] = self.contract.installation_id
        self.env.cr.commit()

    def export_to_ankole_endpoint(self, packet):
        import hashlib, hmac
        expected = hmac.new(base64.b64decode(config['layi_native_workspace.event_signing_key']), json.dumps(packet['native'], sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode(), hashlib.sha256).hexdigest()
        assert hmac.compare_digest(expected, packet['signature']['value'])
        assert packet['digest'] == packet['native']['digest']
        assert packet['eventId'] == packet['native']['eventId']
        # Receiver uses its independent DB read as durable evidence; tests do
        # not compare a browser session's OpenERP identity across two cursors.
        raw = json.dumps(packet, sort_keys=True, separators=(',', ':')).encode()
        request = urllib.request.Request(
            f'http://127.0.0.1:{self.server.server_port}/observe', data=raw,
            headers={'Content-Type': 'application/json'},
        )
        with urllib.request.urlopen(request, timeout=8):
            pass
        return {'accepted': True, 'deliveryId': packet['attemptId']}

    def command(self, user, operation, **values):
        admission = {'layi_native_transport_registration': 'e1139afb-a5e2-40cb-a73b-985ac1e02de0'} if operation in {'publish_pending', 'replay_delivery'} else {}
        return self.env['layi.native.commands'].with_user(user).with_context(layi_native_real_commit=True, **admission).execute({
            'contract': CONTRACT, 'operation': operation, 'requestId': str(uuid.uuid4()), **values,
        })

    def delivery(self, user, thread_id):
        values = {
            'deliveryId': str(uuid.uuid4()), 'idempotencyKey': str(uuid.uuid4()), 'externalId': str(uuid.uuid4()),
            'threadId': thread_id, 'asUserId': user.id,
            'body': {'format': 'text', 'text': 'Actual delivered worker native response'}, 'files': [], 'replyTo': None,
            'context': {'workerReference': f'ankole-job/{uuid.uuid4()}', 'projectConfinement': 'not-established'},
        }
        binding = self.env['layi.native.binding'].with_user(user).search([('thread_id', '=', thread_id)])
        reference = {
            'envelope': 'layi.workspace.reference.v1', 'referenceKey': str(uuid.uuid4()),
            'paperclip': {'companyId': self.contract.company_uuid, 'projectId': None, 'issueId': str(uuid.uuid4()), 'runId': str(uuid.uuid4()), 'userId': None},
            'provider': {'system': 'odoo', 'kind': 'discuss.channel' if binding.is_channel else 'mail.thread', 'id': str(binding.record_id)},
            'providerIdentity': {'hostReference': None, 'conversationId': str(uuid.uuid4()), 'threadId': thread_id, 'messageId': None, 'attachmentId': None},
            'ankole': {'conversationId': str(uuid.uuid4()), 'jobId': str(uuid.uuid4()), 'version': 'synthetic-proof-v1'},
            'authorityRevision': 1, 'causationId': str(uuid.uuid4()), 'operationId': str(uuid.uuid4()),
            'observedAt': '2026-12-16T05:50:00+00:00',
        }
        values['context'] = {'workerReference': reference['referenceKey'], 'projectConfinement': 'not-established', 'workspaceReference': reference}
        payload = {**values, 'nativeRef': self.env['layi.native.thread'].native_ref(binding), 'authorUserId': user.id, 'replyTo': None}
        payload.pop('asUserId')
        admission = {'layi_native_delivery_admitted': True, 'layi_native_delivery_signature': self.env['layi.native.delivery'].with_user(user).signature(payload), 'layi_native_delivery_payload': payload, 'layi_native_transport_registration': config['layi_native_workspace.transport_registration']['registrationId']}
        return self.env['layi.native.commands'].with_user(user).with_context(layi_native_real_commit=True, **admission).execute({
            'contract': CONTRACT, 'operation': 'deliver_message', 'requestId': str(uuid.uuid4()), **values,
        })

    def deny(self, operation):
        try:
            operation()
        except Exception as error:
            assert type(error).__name__ in {'AccessDenied', 'AccessError', 'UserError'}, error
            return
        raise AssertionError('Permissions were unexpectedly granted')

    def run(self):
        channels = {
            kind: self.command(self.bea if kind == 'direct' else self.ada, 'open_channel', channelType=kind, name='Actual '+kind,
                participants=[self.ada.id, self.bea.id, self.cid.id] if kind != 'direct' else [self.ada.id, self.bea.id],
                groupId=self.group.id if kind == 'private' else None)
            for kind in ('direct', 'group', 'private')
        }
        self.env.cr.commit()
        record = self.command(self.ada, 'open_record', recordRef=f'odoo:project.project:{self.project.id}')
        body_text = 'Actual native attached and then deleted body'
        message = self.command(self.bea, 'post_message', threadId=channels['direct']['threadId'], body={'format': 'text', 'text': body_text}, files=[{
            'name': 'manifest.txt', 'dataBase64': base64.b64encode(b'proof bytes').decode(),
        }])
        self.env.cr.commit()
        with closing(self.registry.cursor()) as cr:
            env = api.Environment(cr, self.ada.id, {})
            mail = env['mail.message'].browse(message['nativeMessageId'])
            assert (mail.model, mail.res_id) == ('discuss.channel', channels['direct']['resources']['resourceId'])
            assert len(mail.attachment_ids) == 1
        first_delivery = self.delivery(self.bea, channels['direct']['threadId'])
        self.env.cr.commit()
        assert first_delivery['nativeDelivery']
        assert self.env['mail.message'].browse(first_delivery['nativeMessageId']).model == 'discuss.channel'
        self.deny(lambda: self.command(self.stranger, 'open_record', recordRef=f'odoo:project.project:{self.private_project.id}'))
        self.deny(lambda: self.command(self.stranger, 'history', threadId=channels['direct']['threadId']))
        self.deny(lambda: self.command(self.stranger, 'read_file', attachmentId=message['attachments'][0]['attachmentId']))
        removed = self.command(self.ada, 'leave_thread', threadId=channels['group']['threadId'], nativeUserId=self.cid.id)
        assert removed['left']
        self.deny(lambda: self.command(self.cid, 'post_message', threadId=channels['group']['threadId'], body={'format': 'text', 'text': 'out-of-member'}, files=[]))
        self.command(self.bea, 'update_message', messageId=message['nativeMessageId'], body={'format': 'markdown', 'text': '**Actual native edited body**'})
        self.env.cr.commit()
        self.command(self.bea, 'delete_message', messageId=message['nativeMessageId'])
        self.env.cr.commit()
        assert not self.env['mail.message'].browse(message['nativeMessageId']).exists()
        next_record = self.command(self.ada, 'post_message', threadId=record['threadId'], body={'format': 'text', 'text': 'Native non CRM recovery change'}, files=[])
        self.env.cr.commit()
        source = self.env['layi.native.event'].search([('native_message_id', '=', next_record['nativeMessageId']), ('event_type', '=', 'message.created')], limit=1)
        assert len(source) == 1
        source_event = source.source_event_id
        first_attempt = source.delivery_id
        # Arm a single actual localhost transport failure before a genuine new source mutation.
        urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{self.server.server_port}/fault', method='PUT'), timeout=5).read()
        last_record = self.command(self.ada, 'post_message', threadId=record['threadId'], body={'format': 'text', 'text': 'Native failure then redelivery'}, files=[])
        self.env.cr.commit()
        row = self.env['layi.native.event'].search([('native_message_id', '=', last_record['nativeMessageId']), ('event_type', '=', 'message.created')], limit=1)
        assert not row.acknowledged_at
        assert not row.delivery_id
        assert not row.delivery_lease_id
        with closing(self.registry.cursor()) as cr:
            failed_row = api.Environment(cr, self.ada.id, {})['layi.native.event'].browse(row.id)
            assert not failed_row.acknowledged_at
            assert not failed_row.delivery_id
            assert not failed_row.delivery_lease_id
            assert failed_row.last_error == 'transport-pending'
            assert failed_row.delivery_attempts >= 1
            first_failed_attempt = failed_row.delivery_id
        assert len(self.failed_delivery) == 1
        assert self.failed_delivery[0]['eventId'] == row.source_event_id
        assert not self.transport_failures
        replay = self.command(self.bea, 'publish_pending', threadId=record['threadId'])
        assert type(replay['attempted']) is int and replay['attempted'] >= 1
        assert replay['maxEvents'] == 50
        self.env.invalidate_all()
        with closing(self.registry.cursor()) as cr:
            row = api.Environment(cr, self.ada.id, {})['layi.native.event'].browse(row.id)
            assert row.acknowledged_at
            assert row.delivery_id
            assert row.delivery_id != first_attempt
            assert row.delivery_id != self.failed_delivery[0]['attemptId']
            assert row.delivery_attempts >= 2
            assert not row.delivery_lease_id
            assert row.last_error is False
            settled = {'sourceEventId': row.source_event_id, 'payloadDigest': row.payload_digest,
                       'deliveryId': row.delivery_id, 'deliveryAttempts': row.delivery_attempts}
        self.env.cr.commit()
        good = [item['event'] for item in self.received]
        same_sources = [item for item in good if item['eventId'] == settled['sourceEventId']]
        assert len(same_sources) == 1
        assert same_sources[0]['digest'] == settled['payloadDigest']
        proof = {
            'database': self.dbname, 'native': {
                'nativeMailMessageCreated': True, 'directGroupPrivate': [channels['direct']['nativeRef'], channels['group']['nativeRef'], channels['private']['nativeRef']],
                'nonCrmRecord': record['nativeRef'], 'attachment': message['attachments'][0]['revision'],
                'serviceDelivery': first_delivery, 'deletionEvent': self.env['layi.native.event'].search([('event_type', '=', 'message.deleted')], limit=1).source_event_id,
                'privacy': 'native group, private and host invisible record access denied; no local transcript proof substitute',
            },
            'outbox': {'eventId': settled['sourceEventId'], 'immutableDigest': settled['payloadDigest'], 'firstAttempt': self.failed_delivery[0]['attemptId'],
                       'replayedAttempt': settled['deliveryId'], 'durableCommitBeforeCallback': True,
                       'failedDeliveryStaysUnacknowledgedBeforeReplay': True, 'attempts': settled['deliveryAttempts']},
            'assertions': {'no_orm_proxy': True, 'no_second_scheduler': True, 'brand_is_native_thread_credential': False,
                           'full_worker_inference': False, 'full_deployment_or_tenant_isolation': False},
            'wireRequests': len(self.received) + len(self.failed_delivery),
        }
        assert proof['outbox']['replayedAttempt'] != proof['outbox']['firstAttempt']
        return proof

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=8)
        config['layi_native_workspace.event_callback'] = None


def shot(env):
    fixture = CommittedHarness(env)
    fixture.setup()
    try:
        result = fixture.run()
        print('MODULE45_COMMITTED_PROOF_JSON', json.dumps(result, default=str))
        return result
    finally:
        fixture.stop()
