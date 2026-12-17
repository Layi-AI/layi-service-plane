# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
import uuid

from odoo.exceptions import AccessDenied
from odoo.tests.common import tagged
from odoo.addons.layi_native_workspace.tests.test_native_workspace import NativeWorkspaceCommon


@tagged('post_install', '-at_install', 'layi_source')
class TestNativeProviderSourceAdmission(NativeWorkspaceCommon):
    """Host model regression; source HTTP authentication is a separate genuine WSGI gate."""

    def test_self_delivery_is_a_nonhuman_source(self):
        direct = self.open_channel('direct')
        parent = self.actor().execute(self.command('post_message', threadId=direct['threadId'],
            body={'format': 'text', 'text': 'Native parent'}, files=[]))
        raw = self.command('deliver_message', deliveryId=str(uuid.uuid4()),
            idempotencyKey=str(uuid.uuid4()), threadId=direct['threadId'],
            body={'format': 'text', 'text': 'Native worker output'}, externalId=self.key('external-response'),
            asUserId=self.bea.id, files=[], replyTo=parent['nativeMessageId'])
        reference = self.workspace_reference(direct)
        raw['context'] = {'workerReference': reference['referenceKey'],
            'projectConfinement': 'not-established', 'workspaceReference': reference}
        payload = {'deliveryId': raw['deliveryId'], 'idempotencyKey': raw['idempotencyKey'],
            'externalId': raw['externalId'], 'threadId': direct['threadId'],
            'nativeRef': 'odoo:discuss.channel:' + str(direct['resources']['resourceId']),
            'authorUserId': self.bea.id, 'body': raw['body'], 'files': [],
            'context': raw['context'], 'replyTo': parent['nativeMessageId']}
        # Mirror the controller exactly: a raw command with its own nativeRef resolved
        # into the signed payload, not a synthetic source-only payload shortcut.
        raw['nativeRef'] = 'odoo:discuss.channel:' + str(direct['resources']['resourceId'])
        from ..controllers.commands import delivery_signature
        _, signature = delivery_signature(raw, self.env['layi.native.delivery']._signing_key())
        raw.pop('nativeRef')
        context = {'layi_native_delivery_admitted': True,
            'layi_native_delivery_signature': signature,
            'layi_native_transport_registration': '1d58c93f-e3cd-4619-a2d2-a161e6dcf258',
            'layi_native_delivery_payload': raw}
        receipt = self.actor(self.bea).with_context(**context).execute(raw)
        message = self.env['mail.message'].browse(receipt['nativeMessageId'])
        event = self.env['layi.native.event'].search([
            ('native_message_id', '=', message.id), ('event_type', '=', 'message.created')], limit=1)
        self.assertEqual(message.parent_id.id, parent['nativeMessageId'])
        self.assertEqual(event.origin, 'delivery')
        self.assertEqual(event.source_delivery_id, receipt['deliveryId'])
        self.assertEqual(event.payload['deliveryId'], receipt['deliveryId'])
        self.assertEqual(event.external_actor_key, receipt['externalId'])
        self.assertEqual(receipt['workerCompleted'], False)
        self.assertFalse(receipt['businessAccepted'])
        with self.assertRaises(AccessDenied):
            self.actor(self.bea).with_context(
                layi_native_delivery_row_id=receipt['deliveryId'],
                layi_native_external_actor_key='mismatch',
            ).execute(self.command('post_message', threadId=direct['threadId'],
                body={'format': 'text', 'text': 'not-the-original-worker-command'}, files=[]))
