# SPDX-License-Identifier: LGPL-3.0-or-later
from odoo.exceptions import AccessDenied
from odoo.http import request

from .common import PROJECT_B, REGISTRY_ID, ScopedCrmCommon


class TestTrustedBinding(ScopedCrmCommon):
    def test_missing_binding_denied(self):
        command = self.command()
        with self.assertRaisesRegex(AccessDenied, 'Missing'):
            self.facade._execute(command, command['command'], None, '0' * 64)

    def test_missing_registry_denied(self):
        with self.assertRaisesRegex(AccessDenied, 'binding missing'):
            self.execute(self.command(), registry='971344ec-40ac-4d16-b6c6-2da39da16064')

    def test_wrong_project_registry_denied(self):
        command = self.command(project=PROJECT_B)
        with self.assertRaisesRegex(AccessDenied, 'mismatch'):
            self.execute(command, registry=REGISTRY_ID)
        # Current project identity cannot be recovered by a different raw id.
        command['project_id'] = 'ee2e551e-0e69-4c02-a88b-7982c8ae30cc'
        with self.assertRaisesRegex(AccessDenied, 'mismatch'):
            self.execute(command)

    def test_revoked_epoch_denied_before_replay(self):
        command = self.command(revision=2)
        command['id'] = command['operation_id']
        with self.assertRaisesRegex(AccessDenied, 'mismatch|mismatch'):
            self.execute(command, registry='b935a5a9-269f-4f53-a0cd-7d0affb91e65')

    def test_signed_lineage_and_body_tamper_denied(self):
        command = self.command()
        with self.assertRaisesRegex(AccessDenied, 'Invalid trusted binding'):
            self.facade._execute(command, command['command'], self.token(command), '0' * 64)
        forged = dict(command, body=dict(command['body'], name='forged'))
        # Alter the envelope after its HMAC was constructed to exercise the raw
        # request signature check rather than treating a good-faith new envelope
        # as the original digest.
        from unittest.mock import patch
        from ..models.binding import trusted_claim
        with patch(f'{ScopedCrmCommon.__module__}.trusted_claim', return_value=trusted_claim(command, '2b40f727-f1f3-4006-b8d0-278950e06581')):
            with self.assertRaisesRegex(AccessDenied, 'Invalid trusted binding'):
                self.execute(forged)

    def test_stock_and_superuser_are_not_service_context(self):
        command = self.command()
        with self.assertRaisesRegex(AccessDenied, 'service user'):
            self.env['layi.crm.operations'].sudo()._execute(command, command['command'], self.token(command), '0' * 64)
