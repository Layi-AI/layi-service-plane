# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
"""Real provider HTTP ingress for a signed registered document generation."""
import base64
import hashlib
import hmac
import uuid
from odoo.tests import HttpCase, tagged
from odoo.tools import config
from odoo.addons.layi_native_workspace.tests.test_document_activation import TestNativeDocumentActivation
from ..contracts import canonical


@tagged('post_install')
class TestNativeDocumentProviderHttp(TestNativeDocumentActivation, HttpCase):
    def test_real_provider_route_admits_v2_and_preserves_generation_replay(self):
        binding, message, attachment = self.attachment_on(self.project)
        authorization = self.authorization(binding, message, attachment)
        operation_id = str(uuid.uuid4())
        command = {'contract': 'layi.workspace.delivery.v1', 'operation': 'activate_document',
                   'requestId': operation_id, 'authorization': authorization}
        command['transportV2'] = {'operationId': operation_id, 'callerAccess': 'native_host_read',
            'requestHash': hmac.new(self.transport_key, canonical(command).encode(), hashlib.sha256).hexdigest()}

        def post(value):
            payload = canonical(value).encode()
            return self.url_open('/layi/internal/native/provider/command', data=payload,
                headers={'Content-Type': 'application/json',
                         'X-Layi-Native-Transport-Registration': config['layi_native_workspace.transport_registration']['registrationId'],
                         'X-Layi-Native-Transport-Signature': hmac.new(base64.b64decode(config['layi_native_workspace.delivery_signing_key']), payload, hashlib.sha256).hexdigest()})

        response = post(command)
        self.assertEqual(response.status_code, 200, response.text)
        activated = response.json()
        self.assertEqual(activated['generation']['operationId'], activated['documentOperation']['operationId'])
        self.assertEqual(activated['generation']['requestHash'], activated['documentOperation']['requestHash'])
        learned_response = post(activated['synchronize'])
        self.assertEqual(learned_response.status_code, 200, learned_response.text)
        learned = learned_response.json()
        self.assertIn('hardware-key review', learned['event']['payload']['document_text'])
        self.assertEqual({key: value for key, value in activated['documentRegistration'].items() if key not in {'nativeRevision', 'nativeRevisionDigest'}},
                         {key: value for key, value in learned['documentRegistration'].items() if key not in {'nativeRevision', 'nativeRevisionDigest'}})
        self.assertEqual(learned['documentRegistration']['nativeRevision'], '1')
        self.assertEqual(learned['nativeRevisionDigest'], learned['documentRegistration']['nativeRevisionDigest'])
        self.assertNotIn('token', learned['documentRegistration'])
        retry = dict(command, requestId=str(uuid.uuid4()))
        retry['transportV2'] = dict(command['transportV2'],
            requestHash=hmac.new(self.transport_key, canonical({key: retry[key] for key in ('contract', 'operation', 'requestId', 'authorization')}).encode(), hashlib.sha256).hexdigest())
        repeated = post(retry)
        self.assertEqual(repeated.status_code, 200, repeated.text)
        self.assertEqual(repeated.json()['generation']['generationId'], activated['generation']['generationId'])
        self.assertEqual(repeated.json()['documentOperation'], learned['documentOperation'])
        self.assertEqual(post(activated['synchronize']).json(), learned)

        bounded = {'operation': 'marketing.mailings.draft.prepare_from_source', 'requestId': operation_id,
                   'contract': 'layi.workspace.delivery.v1', 'authorization': authorization}
        self.assertEqual(post(bounded).status_code, 403)
        tampered = dict(command, transportV2=dict(command['transportV2'], requestHash='0' * 64))
        self.assertEqual(post(tampered).status_code, 403)
