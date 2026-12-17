# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
"""ADR-026 D2 / Task 48 S0 — record-event subscription registry attach model.

Assertions:
* (a) no registry row ⇒ no event (``resolve`` refuses; ``is_subscribed`` is False);
* (b) a matching row resolves to its binding/worker/project/authority;
* (c) a foreign-company row is refused (both at provisioning and at resolution);
* (d) an ``unsupported`` (absent module) row is refused.
"""
import uuid

from odoo import Command
from odoo.exceptions import AccessDenied, AccessError
from odoo.tests import TransactionCase

from odoo.addons.layi_native_workspace.models.contracts import digest

COMPANY = '0a250b72-c877-4d5f-a5d6-f8e4ae464423'
FOREIGN = '7b1c4d90-2e6a-4d3f-8c15-9a2f6b0d41e7'
INSTALLATION = 'dedadb0a-78e2-43f9-a2e8-45b5bfe58441'
WORKSPACE = 'a28cb492-d53d-4558-95d6-d8146add80ce'
DATABASE = '44b0106a-4ad9-4def-a9b0-8ac66d5d64ed'
APPLICATION = 'a6d5f3ed-997c-4473-81b7-0fa8e59e5618'
CONTRACT_BINDING = '4a2d2b2f-ad32-468b-a9d1-1df666f1111c'


class TestNativeRecordSubscription(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from odoo.tools import config
        cls.prior = config.get('layi_native_workspace.contract_authority_registration')
        cls.company = cls.env.ref('base.main_company')
        cls.company.layi_company_uuid = COMPANY
        cls.env['ir.config_parameter'].set_str('layi_native_workspace.contract_registration_version', 'ODOO-WS-001.native-v1')
        config['layi_native_workspace.contract_authority_registration'] = {
            'installationId': INSTALLATION, 'workspaceId': WORKSPACE, 'databaseRef': DATABASE,
            'applicationId': APPLICATION, 'companyId': COMPANY, 'projectId': None,
            'companyRowId': cls.company.id, 'authorityReference': 'task48-registration',
            'authorityRevision': 1, 'contractVersion': 'ODOO-WS-001.native-v1',
        }
        cls.contract = cls.env['layi.native.contract'].with_context(layi_native_contract_provisioned=True).bind({
            'installationId': INSTALLATION, 'workspaceId': WORKSPACE, 'databaseRef': DATABASE,
            'applicationId': APPLICATION, 'companyId': COMPANY, 'projectId': None,
            'companyRowId': cls.company.id, 'authorityReference': 'task48-registration',
            'authorityRevision': 1, 'contractVersion': 'ODOO-WS-001.native-v1',
            'bindingId': CONTRACT_BINDING,
        })
        group = cls.env.ref('layi_native_workspace.group_layi_native_operator')
        cls.user = cls.env['res.users'].create({
            'name': 'Task48 Operator', 'login': 'task48-' + uuid.uuid4().hex[:12],
            'company_id': cls.company.id, 'company_ids': [Command.link(cls.company.id)], 'share': False,
            'group_ids': [Command.set([cls.env.ref('base.group_user').id, group.id])],
        })
        cls.project = cls.env['project.project'].create({'name': 'Task48 record host', 'privacy_visibility': 'employees'})
        # A real native binding over the project record (record-scope thread).
        binding = cls.env['layi.native.commands'].with_user(cls.user).execute({
            'contract': 'layi.workspace.delivery.v1', 'operation': 'open_record',
            'requestId': str(uuid.uuid4()), 'recordRef': f'odoo:project.project:{cls.project.id}',
        })
        cls.binding = cls.env['layi.native.binding'].search([('thread_id', '=', binding['threadId'])], limit=1)

    @classmethod
    def tearDownClass(cls):
        from odoo.tools import config
        config['layi_native_workspace.contract_authority_registration'] = cls.prior
        super().tearDownClass()

    def make_row(self, **overrides):
        values = {
            'company_uuid': COMPANY, 'source_module': 'project', 'model_name': 'project.project',
            'trigger': 'on_create_or_write', 'change_scope': {'kind': 'fields', 'fields': ['stage_id']},
            'binding_id': self.binding.id, 'target_worker_ref': str(uuid.uuid4()),
            'project_ref': None, 'authority_ref': 'authority:' + str(uuid.uuid4()),
            'registry_revision': 1, 'active': True,
        }
        values.update(overrides)
        return self.env['layi.native.record.subscription'].create(values)

    def test_no_row_means_no_event(self):
        self.assertFalse(self.env['layi.native.record.subscription'].is_subscribed(
            'project.project', 'on_create_or_write', fields_changed=['stage_id']))
        with self.assertRaises(AccessDenied):
            self.env['layi.native.record.subscription'].resolve(
                'project.project', 'on_create_or_write', fields_changed=['stage_id'])

    def test_matching_row_resolves_binding_worker_authority(self):
        row = self.make_row()
        resolved = self.env['layi.native.record.subscription'].resolve(
            'project.project', 'on_create_or_write', fields_changed=['stage_id'])
        self.assertEqual(resolved['subscriptionId'], row.id)
        self.assertEqual(resolved['bindingId'], self.binding.id)
        self.assertEqual(resolved['targetWorkerRef'], row.target_worker_ref)
        self.assertEqual(resolved['authorityRef'], row.authority_ref)
        self.assertEqual(resolved['companyId'], COMPANY)
        self.assertTrue(resolved['active'])
        self.assertEqual(row.change_scope_digest, digest(row.change_scope))
        manifest = self.env['layi.native.record.subscription']._registry_manifest('project.project')
        self.assertEqual([entry['subscriptionId'] for entry in manifest['subscriptions']], [row.id])

    def test_scope_mismatch_is_no_event(self):
        self.make_row(change_scope={'kind': 'fields', 'fields': ['stage_id']})
        self.assertFalse(self.env['layi.native.record.subscription'].is_subscribed(
            'project.project', 'on_create_or_write', fields_changed=['name']))

    def test_foreign_company_row_refused(self):
        with self.assertRaises((AccessDenied, AccessError)):
            self.make_row(company_uuid=FOREIGN)
        # A row persisted under another installation's company never resolves here.
        foreign = self.env['layi.native.record.subscription'].sudo().create({
            'company_uuid': FOREIGN, 'source_module': 'project', 'model_name': 'project.project',
            'trigger': 'on_create_or_write', 'change_scope': {'kind': 'any'},
            'change_scope_digest': digest({'kind': 'any', 'fields': [], 'oldValue': None, 'newValue': None,
                                           'matterKey': None, 'description': None}),
            'binding_id': self.binding.id, 'target_worker_ref': str(uuid.uuid4()),
            'authority_ref': 'authority:' + str(uuid.uuid4()), 'registry_revision': 1, 'active': True,
        })
        self.assertTrue(foreign.exists())
        with self.assertRaises(AccessDenied):
            self.env['layi.native.record.subscription'].resolve('project.project', 'on_create_or_write')

    def test_absent_module_row_is_unsupported(self):
        self.make_row(source_module='layi_absent_governed_module')
        with self.assertRaises(AccessDenied) as caught:
            self.env['layi.native.record.subscription'].resolve('project.project', 'on_create_or_write',
                                                                 fields_changed=['stage_id'])
        self.assertIn('unsupported', str(caught.exception))
        self.assertFalse(self.env['layi.native.record.subscription'].is_subscribed(
            'project.project', 'on_create_or_write', fields_changed=['stage_id']))

    def test_inactive_row_is_no_event(self):
        self.make_row(active=False)
        self.assertFalse(self.env['layi.native.record.subscription'].is_subscribed(
            'project.project', 'on_create_or_write', fields_changed=['stage_id']))

    def test_duplicate_scope_refused(self):
        self.make_row()
        with self.assertRaises((AccessDenied, AccessError)):
            self.make_row()

    def test_revision_must_advance_and_fields_are_immutable(self):
        row = self.make_row()
        with self.assertRaises(AccessDenied):
            row.write({'registry_revision': 1})
        with self.assertRaises(AccessDenied):
            row.write({'binding_id': False})
        row.write({'active': False, 'registry_revision': 2})
        self.assertFalse(row.active)
        self.assertEqual(row.registry_revision, 2)

    def test_raise_hook_returns_manifest_or_refuses(self):
        row = self.make_row()
        raised = self.env['layi.native.record.subscription'].raise_change(
            'project.project', 'on_create_or_write', fields_changed=['stage_id'])
        self.assertEqual(raised['subscriptionId'], row.id)
