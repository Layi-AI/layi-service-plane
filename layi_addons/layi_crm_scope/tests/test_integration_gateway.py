# SPDX-License-Identifier: LGPL-3.0-or-later
import base64
import hashlib
import hmac
import json
import uuid
from types import SimpleNamespace
from unittest.mock import patch

from odoo import Command
from odoo.tests import HttpCase
from odoo.tools import config

from .common import PROJECT_A, PROJECT_B, REGISTRY_ID_B, ScopedCrmState


class TestIntegrationGateway(ScopedCrmState, HttpCase):
    integration_key = 'layi-integration-test-only-hs256-key-0123456789'
    gateway_key = 'layi-gateway-test-only-hs256-key-0123456789'
    gateway_kid = 'test-gateway-key'

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for key, value in {
            'layi_crm_scope.integration_hs256_key': cls.integration_key,
            'layi_crm_scope.gateway_hs256_key': cls.gateway_key,
            'layi_crm_scope.gateway_key_id': cls.gateway_kid,
            'layi_crm_scope.native_database_ref': '0fda8033-2a3c-41a8-b432-293546495dc8',
            'layi_crm_scope.registry_ref': cls.read_registry.registry_ref,
        }.items():
            config[key] = value
        cls.registration = cls.env['layi_crm_scope.operation_registration'].create({
            'registry_ref': cls.read_registry.registry_ref,
            'database_ref': '0fda8033-2a3c-41a8-b432-293546495dc8',
            'application_binding_id': 'afbe3ba4-4161-4a4e-821b-4bfbf52a92a1',
            'service_binding_id': 'dd65f491-eea8-43b9-b776-3f8bc0c1a104',
            'company_uuid': cls.company.layi_company_uuid,
            'project_uuid': '8274c9a9-81c4-48ba-9264-3f09ad1526eb',
            'native_user_id': cls.user.id,
        })
        cls.prepare_registry(cls.extended_command_static())

    @classmethod
    def tearDownClass(cls):
        for key in (
            'layi_crm_scope.integration_hs256_key', 'layi_crm_scope.gateway_hs256_key',
            'layi_crm_scope.gateway_key_id', 'layi_crm_scope.native_database_ref', 'layi_crm_scope.registry_ref',
        ):
            config[key] = None
        super().tearDownClass()

    @classmethod
    def extended_command_static(cls, **overrides):
        command = {
            'contract_version': 'layi.odoo.command.v1', 'contract_revision': 1,
            'id': 'c98d3637-43ee-43b7-8c7f-50bcb995be24',
            'operation_id': 'a3e3839d-b167-4d40-a20c-9db52120c08e',
            'request_id': '8d14b0df-8c04-4c95-8bda-a5323e1cbf68',
            'database_ref': '0fda8033-2a3c-41a8-b432-293546495dc8',
            'command': 'crm.contacts.read', 'company_id': '41b4e461-32d9-4385-89c3-95524ae5cd31',
            'project_id': '8274c9a9-81c4-48ba-9264-3f09ad1526eb',
            'application_binding_id': 'afbe3ba4-4161-4a4e-821b-4bfbf52a92a1',
            'service_binding_id': 'dd65f491-eea8-43b9-b776-3f8bc0c1a104',
            'expected_authority_revision': 1,
            'requested_operation': {
                'name': 'crm.contacts.read',
                'operator_company_id': '41b4e461-32d9-4385-89c3-95524ae5cd31',
                'project_id': '8274c9a9-81c4-48ba-9264-3f09ad1526eb',
            },
            'actor': {
                'actor_class': 'worker', 'actor_id': 'fixture-worker',
                'agent_id': 'aaba57b7-f21a-4742-8035-152177506154',
            },
            'origin': {
                'task_id': 'fd57dae5-7e7c-4b18-9b81-f86ebfedc762',
                'run_id': '10509cbc-cb72-4fd8-af90-ceb76244a80b', 'job_id': '8675309',
            },
            'body': {'search': 'integration-gateway@example.test'},
        }
        command.update(overrides)
        return command

    @classmethod
    def prepare_registry(cls, command):
        registry = cls.binding_registry.search([
            ('registry_ref', '=', cls.read_registry.registry_ref),
            ('operation', '=', command['command']),
        ], limit=1)
        registry.write({
            'application_id': command['application_binding_id'],
            'service_id': command['service_binding_id'],
            'actor_class': command['actor']['actor_class'],
            'actor_id': command['actor']['actor_id'],
            'actor_agent_id': command['actor'].get('agent_id'),
            'origin': command['origin'], 'raw_command': command,
        })
        return registry

    def integration_token(self, command):
        now = 1760000000
        identity = {key: command[key] for key in (
            'application_binding_id', 'service_binding_id', 'database_ref', 'id', 'request_id',
            'operation_id', 'expected_authority_revision', 'company_id', 'project_id', 'origin',
        )}
        agent_id = command['actor'].get('agent_id')
        identity.update({
            'command_id': identity.pop('id'), 'authority_revision': identity.pop('expected_authority_revision'),
            'actor_class': command['actor']['actor_class'], 'actor_id': command['actor']['actor_id'],
            'provision_mode': 'direct' if command['project_id'] is None else 'reseller',
            'service_key': 'sales', 'command': command['command'],
            'requested_operation': command['requested_operation'],
        })
        if agent_id:
            identity['agent_id'] = agent_id
        identity.update({
            'iss': 'urn:layi:integration', 'sub': 'odoo-command-invoker',
            'aud': 'urn:layi:registry:operations-api', 'iat': now, 'nbf': now,
            'exp': now + 60, 'jti': command['id'], 'token_use': 'service_access',
            'scope': 'odoo:commands:invoke',
        })
        parts = [
            base64.urlsafe_b64encode(json.dumps({'alg': 'HS256', 'typ': 'JWT'}, separators=(',', ':')).encode()).decode().rstrip('='),
            base64.urlsafe_b64encode(json.dumps(identity, separators=(',', ':')).encode()).decode().rstrip('='),
        ]
        digest = hmac.new(
            self.integration_key.encode(), '.'.join(parts).encode(), hashlib.sha256,
        ).digest()
        return '.'.join([*parts, base64.urlsafe_b64encode(digest).decode().rstrip('=')])

    def gateway_signature(self, command):
        digest = hashlib.sha256(json.dumps(command, separators=(',', ':')).encode()).hexdigest()
        claims = json.dumps({
            'v': 'layi.odoo.operation-authority.v1', 'iat': 1760000000,
            'digest': digest, 'kid': self.gateway_kid, 'registry_ref': self.read_registry.registry_ref,
        }, separators=(',', ':'))
        return claims + '.' + base64.urlsafe_b64encode(hmac.new(
            self.gateway_key.encode(), claims.encode(), hashlib.sha256,
        ).digest()).decode().rstrip('=')

    def post(self, command, token=None, signature=None, extra_headers=None):
        from odoo.addons.layi_crm_scope.models import operation_gateway
        fixed_clock = SimpleNamespace(time=lambda: 1760000000)
        with patch.object(operation_gateway, 'time', fixed_clock):
            headers = {
                'Content-Type': 'application/json',
                'Authorization': f'Bearer {token or self.integration_token(command)}',
                'X-Odoo-Database': self.registry.db_name,
            }
            if signature is not None:
                headers['X-Layi-Operation-Authority'] = signature
            headers.update(extra_headers or {})
            self.prepare_registry(command)
            if headers['Authorization'].count('.') == 2:
                token_claims = self.env['layi_crm_scope.operation_authority']._verify_integration(
                    headers['Authorization'][7:], command,
                )
                self.assertEqual(
                    [token_claims['iat'], token_claims['nbf'], token_claims['exp']],
                    [1760000000, 1760000000, 1760000060],
                )
            return self.url_open(
                '/layi/v1/service/registry/operations',
                data=json.dumps(command, separators=(',', ':')), headers=headers,
            )

    def scoped_contact(self, name, email, project=PROJECT_A, registry_ref=None, **values):
        return self.env['res.partner'].create(values | {
            'name': name, 'email': email, 'active': True, 'company_id': self.company.id,
            'layi_registry_ref': registry_ref or self.read_registry.registry_ref,
            'layi_company_uuid': self.company.layi_company_uuid,
            'layi_customer_project_id': project,
            'layi_binding_type': 'reseller_project' if project is not None else 'direct_company',
        })

    def exact_read_command(self, contact_id, **overrides):
        values = {
            'id': str(uuid.uuid4()), 'operation_id': str(uuid.uuid4()),
            'request_id': str(uuid.uuid4()), 'body': {'id': contact_id},
        }
        values.update(overrides)
        return self.extended_command_static(**values)

    def assert_registered_employee(self):
        user = self.user
        self.assertTrue(user.active)
        self.assertFalse(user.share)
        self.assertTrue(user._is_internal())
        self.assertFalse(user._is_admin())
        self.assertFalse(user._is_superuser())
        self.assertEqual(user.company_id, self.company)
        self.assertEqual(self.registration._native_uid(
            self.extended_command_static(), self.read_registry.registry_ref,
        ), user)

    def direct_command(self, **overrides):
        command = self.extended_command_static(
            id=str(uuid.uuid4()), request_id=str(uuid.uuid4()), operation_id=str(uuid.uuid4()),
        )
        command.update({
            'project_id': None, 'expected_authority_revision': 7,
            'requested_operation': {
                'name': 'crm.contacts.read', 'operator_company_id': self.company.layi_company_uuid,
                'project_id': None,
            },
        })
        command.update(overrides)
        return command

    def prepare_direct_service(self):
        self.read_registry.write({
            'project_uuid': False, 'binding_type': 'direct_company', 'authority_revision': 7,
        })
        self.registration.write({'project_uuid': False})

    def direct_contact(self, name='Direct exact contact', registry_ref=None):
        return self.env['res.partner'].create({
            'name': name, 'email': 'direct-exact@example.test',
            'company_id': self.company.id, 'layi_registry_ref': registry_ref or self.read_registry.registry_ref,
            'layi_company_uuid': self.company.layi_company_uuid, 'layi_binding_type': 'direct_company',
        })

    def test_direct_service_exact_id_correct_epoch_and_replay(self):
        self.prepare_direct_service()
        contact = self.direct_contact()
        foreign = self.env['res.partner'].create({
            'name': 'Foreign project contact', 'company_id': self.company.id,
            'layi_registry_ref': '7800c259-a0ed-4f45-8558-c4479a18c257',
            'layi_company_uuid': self.company.layi_company_uuid,
            'layi_binding_type': 'direct_company',
        })
        command = self.direct_command(body={'id': contact.id})
        response = self.post(command)
        self.assertEqual(response.status_code, 200, response.text)
        receipt = response.json()
        self.assertEqual(receipt['records']['items'], [{
            'id': contact.id, 'name': contact.name, 'email': contact.email_normalized,
        }])
        self.assertNotIn(foreign.name, response.text)
        self.assertEqual(receipt['source_revision'], 'layi-scope-v1:7')
        self.assertEqual(receipt['origin'], command['origin'])
        self.assertEqual(receipt['actor'], command['actor'])
        self.assertEqual(self.post(command).json(), receipt)

    def test_direct_service_foreign_exact_id_is_empty_at_correct_epoch(self):
        self.prepare_direct_service()
        contact = self.direct_contact()
        foreign = self.direct_contact(
            name='Foreign direct exact contact', registry_ref='7800c259-a0ed-4f45-8558-c4479a18c257',
        )
        cases = {
            'own_registry_direct_contact': (contact.id, [contact.id]),
            'foreign_registry_direct_contact': (foreign.id, []),
        }
        for label, (contact_id, expected_ids) in cases.items():
            with self.subTest(case=label, contact_id=contact_id, revision=7):
                response = self.post(self.direct_command(body={'id': contact_id}))
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()['source_revision'], 'layi-scope-v1:7')
                self.assertEqual(
                    [item['id'] for item in response.json()['records']['items']], expected_ids,
                )

    def test_direct_service_id_payload_and_other_project_denied(self):
        self.prepare_direct_service()
        contact = self.direct_contact()
        with self.subTest(case='id_with_search', expected_status=422):
            changed = self.direct_command(body={'id': contact.id, 'search': 'other'})
            self.assertEqual(self.post(changed).status_code, 422)
        with self.subTest(case='reseller_project_command', expected_status=403):
            project = '8274c9a9-81c4-48ba-9264-3f09ad1526eb'
            foreign = self.direct_command(
                project_id=project, body={}, requested_operation={
                    'name': 'crm.contacts.read', 'operator_company_id': self.company.layi_company_uuid,
                    'project_id': project,
                },
            )
            self.assertEqual(self.post(foreign).status_code, 403)

    def test_direct_service_revoked_and_stale_epoch_denied(self):
        self.prepare_direct_service()
        contact = self.direct_contact()
        cases = {
            'stale_epoch': (False, 1),
            'revoked_current_epoch': (True, 7),
        }
        for label, (revoked, revision) in cases.items():
            with self.subTest(case=label, revoked=revoked, expected_revision=revision):
                self.read_registry.write({'revoked': revoked})
                command = self.direct_command(body={'id': contact.id}, expected_authority_revision=revision)
                self.assertEqual(self.post(command).status_code, 403)

    def test_create_replay_read_correct_registration_and_worker_origin(self):
        from .common import AGENT_ID, COMPANY_ID, PROJECT_A
        import uuid
        from .test_operation_bridge import OperationBridgeAssertions
        create = self.extended_command(
            command='crm.opportunities.create',
            requested_operation={'name': 'crm.opportunities.create', 'operator_company_id': COMPANY_ID, 'project_id': PROJECT_A},
            body={'name': 'Integration opportunity', 'contact_name': 'Integration Gateway',
                  'email': 'integration-gateway@example.test', 'expected_revenue': 125.5},
            actor={'actor_class': 'worker', 'actor_id': 'fixture-worker', 'agent_id': AGENT_ID},
        )
        create['origin']['job_id'] = '8675309'
        response = self.post(create, signature=self.gateway_signature(create))
        self.assertEqual(response.status_code, 200, response.text)
        receipt = response.json()
        self.assertNotIn('stored_command', receipt)
        self.assertNotIn('secret', response.text)
        self.assertNotIn(self.integration_key, response.text)
        self.assertNotIn(self.gateway_key, response.text)
        OperationBridgeAssertions._assert_operation_receipt(self, receipt, create)
        self.assertNotIn('id', receipt)
        self.assertNotEqual(create['id'], create['request_id'])
        self.assertNotEqual(create['id'], create['operation_id'])
        self.assertEqual(self.post(create, signature=self.gateway_signature(create)).json(), receipt)
        lead = self.env['crm.lead'].browse(receipt['records']['opportunity_id'])
        self.assertEqual((lead.create_uid, lead.company_id, lead.layi_customer_project_id),
                         (self.user, self.company, PROJECT_A))
        self.assertFalse(lead.create_uid._is_superuser())
        self.assertFalse(lead.user_id or lead.team_id)
        read = self.extended_command(
            id=str(uuid.uuid4()), request_id=str(uuid.uuid4()), operation_id=str(uuid.uuid4()),
            command='crm.contacts.read', body={'search': 'integration-gateway@example.test'},
            actor={'actor_class': 'worker', 'actor_id': 'fixture-worker', 'agent_id': AGENT_ID},
            requested_operation={'name': 'crm.contacts.read', 'operator_company_id': COMPANY_ID, 'project_id': PROJECT_A},
        )
        found = self.post(read)
        self.assertEqual(found.status_code, 200, found.text)
        self.assertEqual(found.json()['records']['items'], [receipt['records']['contact']])
        self.assertNotIn('stored_command', found.json())
    def test_registration_is_never_public_admin_or_stale(self):
        command = self.extended_command_static()
        self.assertEqual(
            self.env['layi_crm_scope.operation_registration']._native_uid(command, self.read_registry.registry_ref),
            self.user,
        )
        self.assertFalse(self.registration.native_user_id.with_user(self.user).env.su)
        self.registration.active = False
        self.assertEqual(self.post(command).status_code, 403)
        self.registration.active = True
        self.registration.native_user_id = self.env.ref('base.user_admin')
        self.assertEqual(self.post(command).status_code, 403)
        self.registration.native_user_id = self.user
        self.assertEqual(self.post(command).status_code, 200)

    def test_http_exact_record_scope_and_registered_employee(self):
        self.prepare_registry(self.extended_command_static())
        own = self.scoped_contact('Exact target contact', 'unique-exact-target@example.test')
        distractor = self.scoped_contact('Nonmatching exact target', 'other-exact-target@example.test')
        self.assertNotEqual(own.name, distractor.name)
        self.assertNotEqual(own.email, distractor.email)
        response = self.post(self.exact_read_command(own.id))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['records']['items'], [{
            'id': own.id, 'name': own.name, 'email': own.email,
        }])
        self.assertNotIn(str(distractor.id), response.text)
        with self.subTest(case='id_and_search_are_not_a_substitution'):
            response = self.post(self.exact_read_command(
                own.id, body={'id': own.id, 'search': distractor.email},
            ))
            self.assertEqual(response.status_code, 422, response.text)

        foreign = self.scoped_contact(
            'Foreign project target', 'foreign-project-target@example.test',
            project=PROJECT_B, registry_ref=REGISTRY_ID_B,
        )
        with self.subTest(case='exact_foreign_project_id_is_empty'):
            response = self.post(self.exact_read_command(foreign.id))
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()['records']['items'], [])
            self.assertNotIn(foreign.email, response.text)
        with self.subTest(case='foreign_project_command_denied'):
            response = self.post(self.exact_read_command(
                foreign.id, project_id=PROJECT_B,
                requested_operation={
                    'name': 'crm.contacts.read', 'operator_company_id': self.company.layi_company_uuid,
                    'project_id': PROJECT_B,
                },
            ))
            self.assertEqual(response.status_code, 403, response.text)
            self.assertNotIn(foreign.email, response.text)
        with self.subTest(case='wrong_native_company_command_denied'):
            other_company_uuid = str(uuid.uuid4())
            response = self.post(self.exact_read_command(
                own.id, company_id=other_company_uuid,
                requested_operation={
                    'name': 'crm.contacts.read', 'operator_company_id': other_company_uuid,
                    'project_id': PROJECT_A,
                },
            ))
            self.assertEqual(response.status_code, 403, response.text)
        self.assert_registered_employee()

    def test_arbitrary_member_or_model_inspection_is_not_an_operation(self):
        command = self.extended_command_static()
        for field in ('odooNativeUserId', 'memberId', 'model', 'method'):
            with self.subTest(field=field):
                payload = dict(command, **{field: 1})
                self.assertEqual(self.post(payload).status_code, 403)
        self.assertEqual(self.post(dict(command, command='workspace.employee.read')).status_code, 403)
        self.assertEqual(self.post(dict(command, command='res.partner.execute_kw')).status_code, 403)
        self.assertEqual(self.url_open(
            '/layi/internal/odoo/workspace/employee', data='{}',
            headers={'Content-Type': 'application/json'}, method='POST',
        ).status_code, 403)

    def test_fixed_registration_uid_scope_revocation_and_employee_properties(self):
        other_user = self.env['res.users'].create({
            'name': 'Other synthetic employee', 'login': 'other-synthetic-employee',
            'company_id': self.company.id, 'company_ids': [Command.link(self.company.id)],
            'group_ids': [Command.link(self.env.ref('base.group_user').id)],
        })
        command = self.extended_command_static()
        for label, values in {
            'wrong_member_uid': {'native_user_id': other_user.id},
            'wrong_native_company': {'company_uuid': str(uuid.uuid4())},
            'wrong_project': {'project_uuid': str(uuid.uuid4())},
            'wrong_database': {'database_ref': str(uuid.uuid4())},
        }.items():
            with self.subTest(case=label):
                self.registration.write(values)
                response = self.post(command)
                self.assertEqual(response.status_code, 403, response.text)
                self.assertNotIn('"records"', response.text)
                with self.registry.cursor() as cr:
                    cr.execute(
                        'SELECT COUNT(*) FROM layi_crm_operation_receipt WHERE create_uid = %s',
                        [other_user.id],
                    )
                    self.assertEqual(cr.fetchone()[0], 0)
        self.registration.write({
            'native_user_id': self.user.id, 'company_uuid': self.company.layi_company_uuid,
            'project_uuid': PROJECT_A, 'database_ref': command['database_ref'],
        })
        self.assertEqual(self.post(command).status_code, 200)
        self.read_registry.revoked = True
        with self.subTest(case='revoked_worker_authority'):
            self.assertEqual(self.post(command).status_code, 403, 'employee revocation must fail closed')
        self.read_registry.revoked = False
        with self.subTest(case='browser_session_cannot_select_member'):
            self.authenticate('admin', 'admin')
            self.assertEqual(self.post(command).status_code, 403)

    def test_gateway_and_integration_credentials_fail_closed(self):
        self.assertEqual(self.post(self.extended_command_static()).status_code, 200)
        command = self.extended_command_static(
            application_binding_id=str(uuid.uuid4()),
        )
        self.assertEqual(self.post(command).status_code, 403)
        self.assertEqual(self.post(command, token='not-a-jwt').status_code, 403)
        self.assertEqual(self.post(command, signature=self.gateway_signature(
            self.extended_command_static(),
        )[::-1]).status_code, 403)
        self.assertEqual(self.post(
            self.extended_command_static(), token='invalid-token',
            extra_headers={'X-Layi-Operation-Token': self.integration_token(self.extended_command_static())},
        ).status_code, 403)
