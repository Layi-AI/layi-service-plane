# SPDX-License-Identifier: LGPL-3.0-or-later
import hashlib
import json
import uuid
from odoo.exceptions import AccessDenied, AccessError, UserError, ValidationError

from .common import COMPANY_ID, PROJECT_A, PROJECT_B, REGISTRY_ID_B, ScopedCrmCommon


class TestScopedOperations(ScopedCrmCommon):
    def test_contacts_same_name_distinct_emails_no_stock_leak(self):
        self.env['res.partner'].create({
            'name': 'Shared Name', 'email': 'stock@example.test',
        })
        created = []
        for project, registry, email in (
            (PROJECT_A, '2b40f727-f1f3-4006-b8d0-278950e06581', 'one@example.test'),
            (PROJECT_B, REGISTRY_ID_B, 'two@example.test'),
        ):
            created.append(self.execute(self.command(project=project, body={
                'name': 'Shared opportunity', 'contact_name': 'Shared Name',
                'email': email, 'expected_revenue': 10.5,
            }), registry=registry))
        partner = self.env['res.partner'].browse(created[0]['records']['partner_id'])
        self.assertEqual(partner.layi_customer_project_id, PROJECT_A)
        self.assertEqual(partner.layi_company_uuid, self.company.layi_company_uuid)
        self.assertEqual(partner.layi_binding_type, 'reseller_project')
        first = self.execute(self.command('crm.contacts.read', body={'search': 'one@example.test'}), registry=self.read_registry.registry_ref)
        self.assertEqual(first['records']['items'], [{
            'id': created[0]['records']['partner_id'], 'name': 'Shared Name', 'email': 'one@example.test',
        }])
        lead_a = self.env['crm.lead'].browse(created[0]['records']['opportunity_id'])
        lead_b = self.env['crm.lead'].browse(created[1]['records']['opportunity_id'])
        self.assertNotEqual(lead_a.partner_id, lead_b.partner_id)
        self.assertEqual(lead_a.partner_name, lead_a.partner_id.name)
        self.assertEqual(lead_a.contact_name, lead_a.partner_id.name)
        self.assertFalse(lead_a.user_id or lead_a.team_id)
        self.assertFalse(lead_b.partner_id.parent_id)
        self.assertEqual(lead_a.company_id, self.company)
        self.assertEqual(lead_b.partner_id.email_normalized, 'two@example.test')

    def test_read_exact_active_contact_in_registry_scope(self):
        partner = self.env['res.partner'].create({
            'name': 'Exact active contact', 'email': 'exact-active@example.test',
            'active': True, 'company_id': self.company.id,
            'layi_registry_ref': self.read_registry.registry_ref,
            'layi_customer_project_id': PROJECT_A,
            'layi_company_uuid': self.company.layi_company_uuid,
            'layi_binding_type': 'reseller_project',
        })
        command = self.command('crm.contacts.read', body={'id': partner.id})
        receipt = self.execute(command, self.read_registry.registry_ref)
        self.assertEqual(receipt['records']['items'], [{
            'id': partner.id, 'name': 'Exact active contact',
            'email': 'exact-active@example.test',
        }])

    def test_read_and_create_replay_return_original(self):
        command = self.command(body={
            'name': 'Replayed opportunity', 'contact_name': 'Shared Name',
            'email': 'replay@example.test', 'expected_revenue': 50,
        })
        original = self.execute(command)
        timed_out_replay = self.execute(command)
        self.assertEqual(timed_out_replay, original)
        self.assertEqual(self.env['crm.lead'].search_count([('email_normalized', '=', 'replay@example.test')]), 1)
        self.assertEqual(self.env['layi.crm.operation.receipt'].search_count([('command_id', '=', command['id'])]), 1)
        read_command = self.command('crm.contacts.read')
        # locate the project read fixture dynamically to keep fixture references opaque
        ref = self.read_registry.registry_ref
        self.assertEqual(self.execute(read_command, ref), self.execute(read_command, ref))

    def test_changed_replay_and_disallowed_payload_rejected(self):
        command = self.command()
        with self.assertRaisesRegex(AccessDenied, 'Invalid trusted binding'):
            copied = dict(command, expected_authority_revision=1)
            self.invoke_with_mutated_payload(copied, {'search': 'Tampered'})
        with self.assertRaises(UserError):
            self.execute(self.command(body={'model': 'res.partner', 'method': 'search_read'}))
        with self.assertRaises(UserError):
            self.execute(self.command('crm.contacts.read', body={'fields': ['name', 'email', 'phone']}))

    def test_orphaned_partner_and_duplicate_email_in_other_project(self):
        foreign = self.env['res.partner'].create({
            'name': 'Shared Name', 'email': 'two@example.test',
            'layi_registry_ref': REGISTRY_ID_B, 'layi_customer_project_id': PROJECT_B,
            'layi_company_uuid': self.company.layi_company_uuid, 'company_id': self.company.id,
            'layi_binding_type': 'reseller_project',
        })
        lead = self.env['crm.lead'].create({
            'name': 'Should not link', 'type': 'opportunity',
            'email_from': 'two@example.test', 'contact_name': 'Shared Name',
            'layi_registry_ref': self.read_registry.registry_ref,
            'layi_customer_project_id': PROJECT_A, 'layi_company_uuid': self.company.layi_company_uuid,
            'layi_binding_type': 'reseller_project', 'user_id': False, 'team_id': False,
        })
        self.assertFalse(lead._find_matching_partner())
        with self.assertRaisesRegex(ValidationError, 'partner|project|Scope'):
            lead.write({'partner_id': foreign.id})

    def test_binding_type_is_registry_selected_and_foreign_company_denied(self):
        from .common import DB_ID
        command = self.command(project=None, body={
            'name': 'Direct-company operation', 'contact_name': 'Direct company contact',
            'email': 'direct-company@example.test', 'expected_revenue': 50,
        })
        registry_ref = str(uuid.uuid4())
        registry = self.binding_registry.create({
            'registry_ref': registry_ref, 'db_uuid': DB_ID, 'company_uuid': command['company_id'], 'project_uuid': None,
            'actor_id': command['agent_id'], 'operation': command['command'], 'binding_type': 'direct_company',
        })
        normalized = self.facade._normalize_envelope(command, command['command'])
        digest = hashlib.sha256(json.dumps(command, separators=(',', ':')).encode()).hexdigest()
        scoped = self.binding_registry._resolve_admission(normalized, self.token(command, registry_ref), digest, registry_ref=registry_ref)
        self.assertEqual((scoped['binding_type'], scoped['project_uuid']), ('direct_company', None))
        self.execute(command, registry_ref)
        with self.assertRaises((AccessDenied, ValidationError)), self.env.cr.savepoint():
            registry.company_uuid = str(uuid.uuid4())
            self.execute(command, registry_ref)
        with self.assertRaises((AccessDenied, ValidationError)), self.env.cr.savepoint():
            registry.company_uuid = COMPANY_ID
            registry.project_uuid = PROJECT_A
            self.execute(command, registry_ref)

    def test_scoped_default_creation_company_and_partner_name(self):

        registry = self.read_registry
        context = dict(
            self.facade.env.context, layi_scope_active=True,
            layi_registry_ref=registry.registry_ref, layi_customer_project_id=PROJECT_A,
            layi_company_uuid=self.company.layi_company_uuid, layi_company_numeric_id=self.company.id,
            layi_binding_type='reseller_project',
        )
        env = self.binding_registry.with_user(self.user).with_context(context, prefetch_fields=False).with_company(self.company).env
        lead = env['crm.lead'].new({'name': 'Draft opportunity'})
        self.assertEqual(lead.type, 'opportunity')
        self.assertFalse(lead.team_id or lead.user_id)
        self.assertEqual(lead.company_id, self.company)

    def invoke_with_mutated_payload(self, command, body):
        altered = dict(command, body=body)
        payload = self.token(command)
        import hashlib
        digest = hashlib.sha256(json.dumps(altered, separators=(',', ':')).encode()).hexdigest()
        return self.facade._execute(altered, command['command'], payload, digest)
