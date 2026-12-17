# SPDX-License-Identifier: LGPL-3.0-or-later
from unittest.mock import patch

from odoo.tests import tagged
from odoo.exceptions import AccessError

from odoo.addons.sms_twilio.tools.sms_api import SmsApiTwilio
from .common import CommunicationHttpCase


def synthetic_result(model, messages, delivery_reports_url=False):
    message = messages[0]
    number = message['numbers'][0]
    return [{
        'uuid': number['uuid'], 'state': 'sent',
        'sms_twilio_sid': 'SM12345678987654321234567898765432',
    }]


def synthetic_unknown(model, messages, delivery_reports_url=False):
    number = messages[0]['numbers'][0]
    return [{'uuid': number['uuid'], 'state': 'server_error'}]


@tagged('post_install', '-at_install', 'layi_communication', 'test_sms_operations')
class TestCommunicationHttp(CommunicationHttpCase):
    def test_pending_repeated_effect_none_dispatched_and_readback_delivered(self):
        approval, command = self.approve()
        with patch.object(SmsApiTwilio, '_send_sms_batch', autospec=True, side_effect=synthetic_result) as send:
            response = self.post(command)
            self.assertEqual(response.status_code, 200, response.text)
            receipt = response.json()
            self.assertEqual(receipt['service_key'], 'communication')
            self.assertEqual(receipt['status'], 'pending')
            self.assertEqual(receipt['records']['native_state'], 'pending')
            self.assertNotEqual(receipt['records']['native_state'], 'sent')
            self.assertEqual(send.call_count, 1)
            intent = self.env['layi.communication.sms.intent'].search([('command_id', '=', command['id'])])
            self.assertEqual(len(intent), 1)
            self.assertEqual(intent.sms_id._get_sms_company(), self.company)
            self.assertEqual(intent.sms_uuid, receipt['records']['sms_uuid'])
            self.assertEqual(intent.provider_sid, 'SM12345678987654321234567898765432')
            self.assertEqual(intent.approval_id, approval)
            self.assertFalse(self.env['res.users'].browse(self.user.id)._is_superuser())
            replay = self.post(command)
            self.assertEqual(replay.status_code, 200, replay.text)
            self.assertEqual(replay.json()['receipt_id'], receipt['receipt_id'])
            self.assertEqual(send.call_count, 1)
            repeated_effect = self.command(body=dict(command['body']))
            duplicate = self.post(repeated_effect)
            self.assertEqual(duplicate.status_code, 200, duplicate.text)
            self.assertEqual(duplicate.json()['records']['original_command_id'], command['id'])
            self.assertEqual(send.call_count, 1)
            readback = self.command(operation='communication.sms.readback', body=self.readback_body(approval))
            pending = self.post(readback).json()
            self.assertEqual(pending['status'], 'pending')
            self.assertEqual(send.call_count, 1)
            # Exact command replay preserves the first confirmed attempt; only
            # native delivery evidence may later mark the result complete.
            handled_stored = intent.env['sms.sms'].sudo().search([('uuid', '=', intent.sms_uuid)])
            handled_stored._update_sms_state_and_trackers('sent')  # native callback/tracker terminal path
            self.assertEqual(self.env['sms.sms'].sudo().search([('uuid', '=', intent.sms_uuid)]).state, 'sent')
            delivered_readback = self.command(operation='communication.sms.readback', body=self.readback_body(approval))
            self.assertEqual(intent.sms_id.state, 'sent')
            self.assertEqual(intent.sms_id.record_company_id, self.company)
            delivered = self.post(delivered_readback)
            self.assertEqual(delivered.status_code, 200, delivered.text)
            self.assertEqual(delivered.json()['status'], 'succeeded')
            self.assertEqual(delivered.json()['records']['native_state'], 'sent')
            self.assertEqual(send.call_count, 1)

    def test_uncertain_after_send_never_retries_and_has_original_reconciliation(self):
        _approval, command = self.approve()
        with patch.object(SmsApiTwilio, '_send_sms_batch', autospec=True, side_effect=synthetic_unknown) as send:
            response = self.post(command)
            self.assertEqual(response.status_code, 200, response.text)
            receipt = response.json()
            self.assertEqual(receipt['status'], 'unknown')
            self.assertTrue(receipt['details']['reconciliation_required'])
            self.assertNotIn('provider_sid', receipt['records'])
            self.assertEqual(send.call_count, 1)
            self.assertEqual(self.env['layi.communication.sms.intent'].search_count([
                ('effect_reference', '=', command['body']['effect_reference']),
            ]), 1)
            once = self.post(command)
            self.assertEqual(once.status_code, 200, once.text)
            self.assertEqual(once.json()['status'], 'unknown')
            self.assertEqual(send.call_count, 1)

    def test_post_effect_receipt_failure_recovers_unknown_without_second_dispatch(self):
        approval, command = self.approve()
        receipt_model = self.env['layi.crm.operation.receipt'].__class__
        from odoo.models import BaseModel
        self.prepare_registry(command)
        with patch.object(SmsApiTwilio, '_send_sms_batch', autospec=True, side_effect=synthetic_result) as send:
            original_create = BaseModel.create.__wrapped__
            with patch.object(BaseModel, 'create', autospec=True, side_effect=lambda rec, vals: original_create(rec, vals if isinstance(vals, (list, tuple)) else [vals]) if rec._name != 'layi.crm.operation.receipt' or rec.env.su else (_ for _ in ()).throw(RuntimeError('synthetic receipt persistence failure'))):
                response = self.post(command, prepare=False)
            self.assertEqual(response.status_code, 200, response.text)
            recovered = response.json()
            self.assertEqual(recovered['status'], 'unknown')
            self.assertTrue(recovered['details']['reconciliation_required'])
            self.assertTrue(recovered['details']['receipt_write_unconfirmed'])
            intent = self.env['layi.communication.sms.intent'].search([('command_id', '=', command['id'])])
            self.assertTrue(intent.provider_attempt_started)
            self.assertEqual(intent.outcome, 'unknown')
            self.assertEqual(send.call_count, 1)
            replay = self.post(command)
            self.assertEqual(replay.status_code, 200, replay.text)
            self.assertEqual(replay.json()['status'], 'unknown')
            self.assertEqual(send.call_count, 1)
            second = self.command(body=dict(command['body']))
            replayed_effect = self.post(second)
            self.assertEqual(send.call_count, 1)
            self.assertEqual(replayed_effect.status_code, 200, replayed_effect.text)
            self.assertEqual(replayed_effect.json()['records']['original_command_id'], command['id'])
            readback = self.command(operation='communication.sms.readback', body=self.readback_body(approval))
            read = self.post(readback)
            self.assertEqual(read.status_code, 200, read.text)
            self.assertEqual(read.json()['status'], 'unknown')
            self.assertEqual(read.json()['records']['native_state'], 'pending')
            self.assertEqual(send.call_count, 1)
            self.assertEqual(read.json()['records']['provider_sid'], intent.provider_sid)

    def test_pre_send_guards_have_no_provider_access_or_grant_power(self):
        _approval, command = self.approve()
        cases = [
            'unapproved', 'wrong_service', 'revoked', 'disabled', 'other_company', 'bad_text',
        ]
        for case in cases:
            with self.subTest(case=case):
                self.registration.active = True
                self.registration.communication_enabled = True
                candidate = command
                if case == 'unapproved':
                    candidate = self.command(body=self.effect_body())
                elif case == 'wrong_service':
                    candidate = self.command(body=dict(command['body']))
                    candidate['id'] = command['id'] + '-different'
                elif case == 'revoked':
                    self.registration.active = False
                elif case == 'disabled':
                    self.registration.communication_enabled = False
                elif case == 'other_company':
                    foreign = self.company
                    foreign_partner = self.env['res.partner'].create({
                        'name': 'Other project partner', 'phone': self.partner.phone, 'company_id': foreign.id,
                        'layi_registry_ref': '9cb9e3bc-bdde-4193-a3dd-db86bdfc73f4',
                        'layi_company_uuid': foreign.layi_company_uuid, 'layi_binding_type': 'direct_company',
                    })
                    self.assertNotEqual(self.partner.layi_registry_ref, foreign_partner.layi_registry_ref)
                    foreign_effect = str(__import__('uuid').uuid4())
                    approval = self.env['layi.communication.sms.effect.approval'].create({
                        'company_id': foreign.id, 'native_company_uuid': foreign.layi_company_uuid,
                        'registry_ref': foreign_partner.layi_registry_ref, 'operation_registration_id': self.registration.id,
                        'partner_ref': command['body']['partner_ref'], 'partner_id': foreign_partner.id,
                        'sender_number_resource': command['body']['sender_number_resource'], 'sender_number_id': self.sender.id,
                        'recipient_number': self.partner.phone, 'consent_reference': command['body']['consent_reference'],
                        'effect_reference': foreign_effect, 'policy_reference': command['body']['policy_reference'],
                    })
                    candidate = self.command(body=dict(command['body'], effect_reference=approval.effect_reference))
                elif case == 'bad_text':
                    candidate = self.command(body=dict(command['body'], text=1610 * 'x', authToken='synthetic-not-a-secret'))
                token = self.token(candidate, service_key='sales') if case == 'wrong_service' else None
                with patch.object(SmsApiTwilio, '_send_sms_batch', autospec=True, side_effect=synthetic_result) as send:
                    result = self.post(candidate, token=token)
                    self.assertEqual(result.status_code, 403, result.text)
                    self.assertEqual(send.call_count, 0)
        self.assertEqual(self.env['layi.communication.sms.intent'].search_count([]), 0)
        with self.assertRaises(AccessError):
            self.env['layi.communication.sms.effect.approval'].with_user(self.user).check_access('create')
