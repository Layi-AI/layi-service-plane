# SPDX-License-Identifier: LGPL-3.0-or-later
from odoo.exceptions import AccessDenied

from .common import PROJECT_A, ScopedCrmCommon


class TestNativeQualifiedOutcome(ScopedCrmCommon):
    def test_only_real_canonical_qualified_stage_opens_registered_goal_input(self):
        for qualified in (False, True):
            body = {
                'name': 'Actual qualified write' if qualified else 'Only created',
                'contact_name': 'Native buyer',
                'email': f'qualified-{qualified}@example.invalid', 'expected_revenue': 50,
            }
            if qualified:
                canonical = self.env.ref('crm.stage_lead2')
                self.assertTrue(canonical.layi_sales_qualification)
                self.assertEqual(canonical.name, 'Qualified')
                self.assertFalse(canonical.is_won)
                self.assertFalse(self.env.ref('crm.stage_lead1').layi_sales_qualification)
                body['qualification'] = {'native_stage': 'qualified'}
            command = self.extended_command(body=body)
            receipt = self.execute(command)
            lead = self.env['crm.lead'].browse(receipt['records']['opportunity_id'])
            assert lead.exists() == lead and lead.type == 'opportunity'
            assert lead.layi_customer_project_id == PROJECT_A
            if not qualified:
                assert 'native_qualification' not in receipt['details']
                self.assertFalse(self.facade.env['layi.crm.qualified_outcome.publisher'].project(
                    receipt['receipt_id'], 'http://native.fixture.invalid',
                )['receipt']['details'].get('native_qualification'))
            else:
                actual = receipt['details']['native_qualification']
                self.assertEqual(actual['recordUid'], receipt['records']['record_uid'])
                self.assertEqual(actual['recordUid'], receipt['records']['native_record_ref'])
                self.assertEqual(actual['recordUid'], receipt['details']['native_record_ref'])
                self.assertEqual(actual['opportunityId'], receipt['records']['opportunity_id'])
                self.assertEqual(actual['stageId'], self.env.ref('crm.stage_lead2').id)
                self.assertEqual(actual['partnerId'], receipt['records']['partner_id'])
                self.assertEqual(actual['partnerId'], receipt['records']['contact']['id'])
                self.assertEqual(actual['contactName'], receipt['records']['contact']['name'])
                self.assertEqual(actual['contactEmail'], receipt['records']['contact']['email'])
                self.assertEqual(actual['partnerId'], lead.partner_id.id)
                self.assertEqual(actual['contactEmail'], lead.email_normalized)
                projection = self.facade.env['layi.crm.qualified_outcome.publisher'].project(
                    receipt['receipt_id'], 'http://native.fixture.invalid',
                )
                self.assertEqual(projection['receipt'], receipt)
                self.assertEqual(projection['command'], command)
                self.assertEqual(projection['registry']['project_uuid'], PROJECT_A)
                self.assertEqual(projection['registry']['company_uuid'], self.company.layi_company_uuid)
                assert projection['synthetic'] is False and projection['outbox'] is False

    def test_another_stage_is_not_qualified_business_evidence(self):
        command = self.extended_command(body={
            'name': 'Created without matching criterion', 'contact_name': 'Native buyer',
            'email': 'not-qualified@example.invalid', 'expected_revenue': 42,
        })
        receipt = self.execute(command)
        lead = self.env['crm.lead'].browse(receipt['records']['opportunity_id'])
        self.assertTrue(self.env.ref('crm.stage_lead2').layi_sales_qualification)
        lead.stage_id = self.env.ref('crm.stage_lead1')
        self.assertFalse(lead.stage_id.layi_sales_qualification)
        self.assertNotIn('native_qualification', receipt['details'])
        self.binding_registry.search([('operation', '=', command['command'])]).write({'revoked': True})
        with self.assertRaises(AccessDenied):
            self.facade.env['layi.crm.qualified_outcome.publisher'].project(
                receipt['receipt_id'], 'http://native.fixture.invalid',
            )
