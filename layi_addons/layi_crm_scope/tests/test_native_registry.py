# SPDX-License-Identifier: LGPL-3.0-or-later
import hashlib
import json

from odoo.exceptions import AccessDenied
from odoo.tests import HttpCase
from odoo.tools import config

from .common import COMPANY_ID, DB_ID, PROJECT_A, ScopedCrmState
from ..models.native_registry import record_ref


class TestNativeRegistry(ScopedCrmState, HttpCase):
    private_key = 'native-private-registry-test-key-at-least-32-bytes'
    post_install = True

    def setUp(self):
        super().setUp()
        previous = self.env['layi_crm_scope.operation_registration'].search([])
        previous.active = False
        previous = self.env['layi_crm_scope.operation_registration'].search([])
        previous.active = False
        self.registration = self._registration()

    def _registration(self):
        return self.env['layi_crm_scope.operation_registration'].new({
            'registry_ref': self.read_registry.registry_ref,
            'database_ref': DB_ID,
            'application_binding_id': self.read_registry.application_id,
            'service_binding_id': self.read_registry.service_id,
            'company_uuid': COMPANY_ID,
            'project_uuid': PROJECT_A,
            'native_user_id': self.user.id,
        })

    def _scope(self):
        return {'version': 1, 'scope': {
            'companyId': COMPANY_ID, 'applicationId': self.read_registry.application_id,
            'customerProjectId': PROJECT_A, 'nativeDatabaseRef': DB_ID,
            'odooNativeUserId': self.user.id,
        }}

    def _post(self, path, payload):
        raw = json.dumps(payload).encode()
        return self.url_open(path, data=raw, headers={
            'Content-Type': 'application/json', 'X-Odoo-Database': self.registry.db_name,
            'X-Layi-Native-Registry-Signature': hashlib.sha256(b'layi.native-workspace.registry.v1\0' + self.private_key.encode() + raw).hexdigest(),
        })

    def test_registered_employee_and_record_scope(self):
        self._registration()
        config['layi_crm_scope.private_interaction_hs256_key'] = self.private_key
        config['layi_crm_scope.native_database_ref'] = DB_ID
        partner = self.env['res.partner'].create({
            'name': 'Registered native account', 'company_id': self.company.id,
            'layi_registry_ref': self.read_registry.registry_ref,
            'layi_company_uuid': COMPANY_ID,
            'layi_customer_project_id': PROJECT_A,
            'layi_binding_type': 'reseller_project',
        })
        response = self._post('/layi/internal/odoo/workspace/employee', self._scope())
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {
            'employee': True, 'active': True, 'administrator': False, 'superuser': False,
            'companyId': COMPANY_ID, 'applicationId': self.read_registry.application_id,
            'nativeDatabaseRef': DB_ID, 'odooNativeUserId': self.user.id,
        })
        selected = self._scope()
        selected['record'] = {'model': 'res.partner', 'id': partner.id}
        identity = self._post('/layi/internal/odoo/workspace/record-identity', selected)
        self.assertEqual(identity.status_code, 200, identity.text)
        self.assertEqual(len(identity.json()['recordUid']), 36)

        foreign = self.env['res.partner'].create({
            'name': 'Other company scope', 'company_id': self.company.id,
            'layi_registry_ref': self.read_registry.registry_ref,
            'layi_company_uuid': COMPANY_ID,
            'layi_customer_project_id': PROJECT_A,
            'layi_binding_type': 'direct_company',
        })
        selected['record']['id'] = foreign.id
        self.assertEqual(self._post('/layi/internal/odoo/workspace/record-identity', selected).status_code, 403)
        selected['record'] = {'model': 'res.partner', 'id': partner.id}
        self._scope()['scope']['odooNativeUserId'] = self.env.ref('base.user_admin').id
        self.assertEqual(self._post('/layi/internal/odoo/workspace/employee', self._scope()).status_code, 403)

        wrong = json.dumps(self._scope() | {'scope': self._scope()['scope'] | {'companyId': str(__import__('uuid').uuid4())}}).encode()
        self.assertEqual(self.url_open('/layi/internal/odoo/workspace/employee', data=wrong, headers={
            'Content-Type': 'application/json', 'X-Odoo-Database': self.registry.db_name,
            'X-Layi-Native-Registry-Signature': '0' * 64,
        }).status_code, 403)
