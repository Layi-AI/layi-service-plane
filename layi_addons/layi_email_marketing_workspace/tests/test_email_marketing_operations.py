# SPDX-License-Identifier: LGPL-3.0-or-later
"""Email Marketing boundary proofs.

Three behaviours must hold, matching the task contract:

(a) an unconfigured transport — or an absent ``mass_mailing`` module — reports
    the explicit ``unsupported`` capability instead of failing or silently
    no-op;
(b) a configured send is idempotent: a replayed command preserves identity and
    never enqueues a second native mailing;
(c) an uncertain/unknown outcome is retained, never upgraded to ``sent``.
"""
from unittest.mock import patch

from odoo.tests import tagged

from .common import EmailMarketingHttpCase


@tagged('post_install', '-at_install', 'layi_email_marketing')
class TestEmailMarketingBoundary(EmailMarketingHttpCase):
    # ---- (a) explicit unsupported, never silent ---------------------------------

    def test_absent_native_module_reports_explicit_unsupported(self):
        """With ``mass_mailing`` absent the boundary is ``unsupported``, not silent."""
        configuration = self.configuration
        # Simulate the module being absent at the module-level constant the
        # boundary reads, without touching a sibling module or the DB.
        with patch('odoo.addons.layi_email_marketing_workspace.models.configuration.NATIVE_TRANSPORT_MODEL',
                   'mailing.mailing.not-installed'):
            readiness = configuration._readiness()
        self.assertEqual(readiness['state'], 'unsupported')
        self.assertEqual(readiness['reason'], 'native_email_marketing_module_absent')
        self.assertIn('arbitrary-gmail-token-reuse', readiness['unsupported'])
        for stage in readiness['stages']:
            self.assertEqual(stage['state'], 'unsupported')
        with patch('odoo.addons.layi_email_marketing_workspace.models.configuration.NATIVE_TRANSPORT_MODEL',
                   'mailing.mailing.not-installed'):
            manifest = self.env['layi.email.marketing.configuration'].manifest()
        self.assertIn('arbitrary-gmail-token-reuse', manifest['unsupported'])
        self.assertFalse(manifest['readiness']['nativeModuleInstalled'])

    def test_unconfigured_company_is_unsupported_for_effect(self):
        """No configuration row → the native effect fails closed as unsupported."""
        intent_model = self.env['layi.email.marketing.intent']
        configuration_model = self.env['layi.email.marketing.configuration']
        self.configuration.active = False
        found = configuration_model._for_company(self.company)
        self.assertFalse(found)
        # The live readiness of a company with no row is unsupported, not a
        # silent pass, and no effect intent is ever created.
        readiness = configuration_model._absent_readiness(self.company)
        self.assertEqual(readiness[0], 'unsupported')
        payload = configuration_model._readiness_payload(*readiness)
        self.assertEqual(payload['state'], 'unsupported')
        self.assertIn('arbitrary-gmail-token-reuse', payload['unsupported'])
        self.assertEqual(intent_model.search_count([]), 0)

    # ---- (b) idempotent replay --------------------------------------------------

    def test_configured_send_is_idempotent(self):
        """A replayed command preserves identity and enqueues exactly one mailing."""
        _approval, command = self.approve()
        with patch('odoo.addons.layi_email_marketing_workspace.models.operations.'
                   'LayiEmailMarketingOperations._dispatch_once', autospec=True, side_effect=_enqueue_stub) as dispatch:
            response = self.post(command)
            self.assertEqual(response.status_code, 200, response.text)
            receipt = response.json()
            self.assertEqual(receipt['service_key'], 'communication')
            self.assertEqual(receipt['status'], 'pending')
            self.assertNotEqual(receipt['status'], 'succeeded')
            self.assertEqual(dispatch.call_count, 1)
            intent = self.env['layi.email.marketing.intent'].search([('command_id', '=', command['id'])])
            self.assertEqual(len(intent), 1)
            original_receipt_id = receipt['receipt_id']
            # Exact replay of the same command id: same receipt, one dispatch.
            replay = self.post(command)
            self.assertEqual(replay.status_code, 200, replay.text)
            self.assertEqual(replay.json()['receipt_id'], original_receipt_id)
            self.assertEqual(dispatch.call_count, 1)
            # Same effect reference, fresh command id: the durable effect identity
            # still refuses a second enqueue.
            repeated = self.command(body=dict(command['body']))
            duplicate = self.post(repeated)
            self.assertEqual(duplicate.status_code, 200, duplicate.text)
            self.assertEqual(duplicate.json()['records']['effect_reference'], command['body']['effect_reference'])
            self.assertEqual(dispatch.call_count, 1)
        self.assertEqual(self.env['layi.email.marketing.intent'].search_count([]), 1)

    # ---- (c) unknown retained ---------------------------------------------------

    def test_uncertain_outcome_is_retained_not_marked_sent(self):
        _approval, command = self.approve()
        with patch('odoo.addons.layi_email_marketing_workspace.models.operations.'
                   'LayiEmailMarketingOperations._dispatch_once', autospec=True, side_effect=_uncertain_stub) as dispatch:
            response = self.post(command)
            self.assertEqual(response.status_code, 200, response.text)
            receipt = response.json()
            self.assertEqual(receipt['status'], 'unknown')
            self.assertTrue(receipt['details']['reconciliation_required'])
            self.assertNotIn('mailing_id', receipt['records'])
            self.assertEqual(dispatch.call_count, 1)
            intent = self.env['layi.email.marketing.intent'].search([('command_id', '=', command['id'])])
            self.assertEqual(len(intent), 1)
            self.assertEqual(intent.outcome, 'unknown')
            self.assertNotEqual(intent.outcome, 'succeeded')
            self.assertFalse(intent.mailing_id_ref)
            # Replay keeps the same unknown outcome and never resends.
            once = self.post(command)
            self.assertEqual(once.status_code, 200, once.text)
            self.assertEqual(once.json()['status'], 'unknown')
            self.assertEqual(dispatch.call_count, 1)

    def test_manifest_lists_boundary_refusals(self):
        manifest = self.env['layi.email.marketing.configuration'].manifest()
        for refusal in ('arbitrary-gmail-token-reuse', 'generic-orm', 'second-scheduler'):
            self.assertIn(refusal, manifest['unsupported'])
        readiness = self.configuration._readiness()
        self.assertIn('arbitrary-gmail-token-reuse', readiness['unsupported'])


def _enqueue_stub(self, intent):
    """Native enqueue succeeded: produce a pending (not sent) projection."""
    self.env['layi.email.marketing.intent'].sudo().browse(intent.id).write({
        'outcome': 'pending', 'native_state': 'in_queue',
    })
    return self._projection(self.env['layi.email.marketing.intent'].sudo().browse(intent.id), from_receipt=True)


def _uncertain_stub(self, intent):
    """Native outcome unconfirmed: retain unknown, never fabricate success."""
    self.env['layi.email.marketing.intent'].sudo().browse(intent.id).write({
        'outcome': 'unknown', 'native_state': 'error',
        'failure_reason': 'native_outcome_unconfirmed',
    })
    return self._projection(self.env['layi.email.marketing.intent'].sudo().browse(intent.id), from_receipt=True)




