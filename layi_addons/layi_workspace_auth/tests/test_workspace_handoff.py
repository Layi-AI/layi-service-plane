import hashlib
import time
from unittest.mock import patch

from odoo import Command
import uuid
from odoo.exceptions import AccessDenied
from odoo.tests import HttpCase
from odoo.tools import config

from odoo.addons.layi_workspace_auth import relay
from odoo.addons.layi_workspace_auth.models import workspace
from .common import ACTOR, APPLICATION, CHALLENGE, COMPANY, DATABASE_REF, OTHER_PROJECT, PROJECT, SECRET, TICKET, WorkspaceFixture, consume_provider


class TestWorkspaceProof(WorkspaceFixture):
    def test_sales_pipeline_excludes_project_and_revoked_registry(self):
        reader = self.env['res.users'].create({
            'name': 'Sales reader', 'login': 'sales-reader@example.invalid',
            'company_id': self.company.id, 'company_ids': [Command.set(self.company.ids)],
            'group_ids': [Command.set([self.env.ref('base.group_user').id,
                                       self.env.ref('layi_workspace_auth.group_sales_overview').id])],
        })
        ref, service = str(uuid.uuid4()), str(uuid.uuid4())
        direct = self.mapping.copy({'customer_project_id': False, 'native_user_id': reader.id})
        registry = self.env['layi.scope.registry'].create({
            'operation': 'crm.contacts.read', 'registry_ref': ref, 'db_uuid': DATABASE_REF,
            'application_id': APPLICATION, 'service_id': service, 'service_key': 'sales',
            'company_uuid': COMPANY, 'binding_type': 'direct_company', 'actor_id': ACTOR,
        })
        values = {'name': 'Direct', 'type': 'opportunity', 'company_id': self.company.id,
                  'layi_registry_ref': ref, 'layi_company_uuid': COMPANY,
                  'layi_binding_type': 'direct_company', 'expected_revenue': 125,
                  'date_deadline': '2020-01-01'}
        lead = self.env['crm.lead'].create(values)
        other = self.env['crm.lead'].create(dict(values, name='Project', layi_binding_type='reseller_project',
                                                 layi_customer_project_id=PROJECT))
        with patch.dict(config.options.maps[0], {'layi_workspace_auth.scope_registry_ref': ref,
                                                'layi_workspace_auth.service_binding_id': service}):
            mapped = direct.with_user(reader).with_context(allowed_company_ids=self.company.ids)
            with self.assertRaises(AccessDenied):
                self.mapping.with_user(self.user)._sales_overview()
            result = mapped._sales_overview()
            self.assertEqual(result['amount'], 125)
            self.assertEqual(result['overdue'], 1)
            html = self.env['ir.ui.view']._render_template('layi_workspace_auth.sales_overview', {
                'overview': result, 'stage': None, 'company': self.company.name,
            })
            self.assertIn('<meter', str(html))
            self.assertIn(f'/layi/sales?record={lead.id}', str(html))
            self.assertNotIn(f'/layi/sales?record={other.id}', str(html))
            self.assertNotIn('Ask worker', str(html))
            detail = mapped._sales_overview(record=lead.id)
            self.assertEqual(detail['record']['name'], 'Direct')
            detail_html = str(self.env['ir.ui.view']._render_template('layi_workspace_auth.sales_overview', {
                'overview': detail, 'stage': None, 'company': self.company.name,
            }))
            self.assertIn('Ask worker', detail_html)
            self.assertIn('Worker interaction unavailable', detail_html)
            self.assertNotIn('/worker"', detail_html)
            self.assertFalse(mapped._sales_overview(record=other.id)['record'])
            registry.revoked = True
            self.assertFalse(mapped._sales_overview()['available'])

    def test_exact_context_binds_scope_and_nonadmin_uid(self):
        proof = self.submit()
        self.assertEqual(proof['context']['challengeId'], CHALLENGE)
        self.assertEqual(proof['context']['actorUserId'], ACTOR)
        self.assertEqual(proof['context']['customerProjectId'], PROJECT)
        self.assertEqual(proof['context']['companyId'], COMPANY)
        self.assertEqual(proof['context']['applicationId'], APPLICATION)
        self.assertEqual(proof['context']['serviceKey'], 'sales')
        self.assertEqual(proof['context']['nativeDatabaseRef'], DATABASE_REF)
        self.assertEqual(proof['context']['odooNativeUserId'], self.user.id)
        self.assertEqual(proof['native']['userId'], self.user.id)
        self.assertEqual(proof['context']['roles'], ['browse'])
        self.assertEqual(proof['sessionIssued'], False)
        self.assertNotEqual(self.user.id, 2)

    def test_raw_ticket_and_password_are_not_returned(self):
        proof = self.submit()
        self.assertNotIn(TICKET, repr(proof))
        self.assertNotIn('password', repr(proof))
        self.assertNotIn('cookie', repr(proof).lower())

    def test_consume_rejects_native_reference_field_smuggling(self):
        claims = relay.decode_and_verify(self.assertion(), SECRET)
        command = relay.build_consume_command(claims)
        command['expected']['extra'] = 'unbounded'
        with self.assertRaises(AccessDenied):
            self.env['layi.workspace.handoff']._consume({'command': command, 'assertion': self.assertion()})

    def test_nonce_is_not_interchangeable_or_supplied(self):
        precomputed = hashlib.sha256(TICKET.encode()).hexdigest()
        self.assertNotEqual(relay.workspace_nonce(TICKET), precomputed)
        with self.assert_denied():
            self.submit(assertion=self.assertion(nonce=precomputed))

    def test_ticket_hash_path_cannot_select_another_assertion(self):
        bad_hash = hashlib.sha256(b'not-the-ticket').hexdigest()
        with self.assert_denied():
            self.submit(token_hash=bad_hash)

    def test_invalid_signature_is_not_a_mapping_or_user_lookup(self):
        with self.assert_denied():
            self.submit(assertion=self.assertion()[:-1] + ('A' if self.assertion()[-1] != 'A' else 'B'))

    def test_expired_and_future_and_overlong_ttls_fail(self):
        now = int(time.time())
        for changes in (
            {'iat': now - 61, 'nbf': now - 61, 'exp': now - 1},
            {'iat': now + 60, 'nbf': now + 60, 'exp': now + 90},
            {'iat': now - 1, 'nbf': now - 1, 'exp': now + 61},
        ):
            with self.subTest(changes=changes), self.assert_denied():
                self.submit(assertion=self.assertion(**changes))

    def test_actor_project_and_service_must_match_consume_context(self):
        for context in (
            {'actorUserId': 'fixture-other-staff'},
            {'customerProjectId': OTHER_PROJECT, 'authorityRevision': 7},
            {'serviceKey': 'marketing'},
            {'companyId': '7ee38ca4-46bd-42ed-91dc-ca3da2d57ca7'},
            {'applicationId': '46968ba7-9871-41a5-ab10-241c81048e2f'},
            {'nativeDatabaseRef': '867620e1-7e6e-4afe-8da3-dcf75d62d604'},
        ):
            current = relay.build_context(
                CHALLENGE, ACTOR, self.user.id, list(self.mapping.mapped_roles),
                'browse', self.mapping.customer_project_id, 3,
            )
            with self.subTest(context=context), self.assert_denied():
                with patch.dict(consume_provider.__dict__, context=current | context):
                    self.submit()
            consume_provider.context = None

    def test_native_uid_must_be_exact_and_nonadmin(self):
        consume_provider.context = relay.build_context(CHALLENGE, ACTOR, self.user.id + 500, ['browse'], 'browse', PROJECT, 3)
        with self.assert_denied():
            self.submit()
        consume_provider.context = None
        self.user.sudo().write({'group_ids': [Command.link(self.env.ref('base.group_system').id)]})
        with self.assert_denied():
            self.submit()
        self.user.sudo().write({'group_ids': [Command.unlink(self.env.ref('base.group_system').id)]})

    def test_direct_company_registration_without_project_is_valid(self):
        direct_user = self.env['res.users'].create({
            'name': 'Direct workspace operator', 'login': 'direct-workspace-operator',
            'company_id': self.company.id, 'company_ids': [Command.link(self.company.id)],
            'group_ids': [Command.set([
                self.env.ref('base.group_user').id,
                self.env.ref('layi_workspace_auth.group_layi_workspace_browse').id,
            ])],
        })
        mapping = self.env['layi.workspace.mapping'].create({
            'native_user_id': direct_user.id, 'actor_user_id': ACTOR + '-direct',
            'native_database_ref': DATABASE_REF, 'company_id': self.company.id,
            'application_id': APPLICATION, 'service_key': 'marketing',
            'customer_project_id': False, 'mapped_roles': ['browse'],
        })
        self.assertFalse(mapping.customer_project_id)
        self.assertEqual(mapping.bind(
            ACTOR + '-direct', DATABASE_REF, ['browse'],
            company_uuid=COMPANY, project_id=False,
        ).id, mapping.id)
        for invalid in ('', 'not-a-project'):
            with self.subTest(invalid=invalid), self.assertRaises(AccessDenied):
                mapping.write({'customer_project_id': invalid})
        with self.assertRaises(AccessDenied):
            mapping.write({'customer_project_id': str(uuid.uuid4())})
        with self.assertRaises(AccessDenied):
            mapping.bind(
                ACTOR + '-direct', DATABASE_REF, ['browse'],
                company_uuid=COMPANY, project_id=str(uuid.uuid4()),
            )

    def test_preprovisioned_admin_cannot_bypass_nonadmin_mapping(self):
        with self.assertRaises(AccessDenied), self.env.cr.savepoint():
            self.env['layi.workspace.mapping'].create({
            'native_user_id': self.env.ref('base.user_admin').id,
            'actor_user_id': 'fixture-admin',
            'native_database_ref': DATABASE_REF, 'application_id': APPLICATION, 'service_key': 'sales',
            'company_id': self.company.id, 'mapped_roles': ['browse', 'operate', 'configure'],
        })
        with self.assertRaises(AccessDenied):
            self.env['layi.workspace.mapping'].bind(
                'fixture-admin', DATABASE_REF, ['browse'], COMPANY, self.company.id,
            )

    def test_company_id_helper_fails_closed_without_matching_company(self):
        with self.assertRaises(AccessDenied):
            self.env['layi.workspace.handoff']._company_id(OTHER_PROJECT)

    def test_mapping_cannot_be_ambient_or_email_bound(self):
        mapping = self.mapping
        self.assertEqual(mapping.bind(ACTOR, DATABASE_REF, ['browse'], company_id=self.company.id, project_id=PROJECT).native_user_id, self.user)
        with self.assertRaises(AccessDenied):
            mapping.bind(ACTOR, DATABASE_REF, ['browse'], company_uuid=COMPANY, project_id=OTHER_PROJECT)
        with self.assertRaises(AccessDenied):
            mapping.bind(ACTOR, DATABASE_REF, ['configure'], company_uuid=COMPANY, project_id=PROJECT)
        with self.assertRaises(AccessDenied), self.env.cr.savepoint():
            mapping.active = False
            mapping.bind(ACTOR, DATABASE_REF, ['browse'], company_uuid=COMPANY, project_id=PROJECT)
        mapping.active = True

    def test_callback_requirment_has_no_local_fallback(self):
        for key in ('layi.scope.handoff_adapter', 'layi_workspace_auth.relay_secret'):
            with patch.dict(config.options.maps[0], {key: ''}):
                with self.assert_denied():
                    if key == relay.ADAPTER_PATH:
                        self.env['layi.workspace.handoff']._consume({'ticket': TICKET})
                    else:
                        self.submit()

    def test_no_callback_supplied_uid_or_ambient_auth_is_trusted(self):
        self.user.password = 'must-not-be-used'
        with self.assert_denied():
            self.submit(query='?uid=2&customerProjectId=' + OTHER_PROJECT)


class TestWorkspaceHttp(WorkspaceFixture, HttpCase):
    def test_http_dispatch_proof_is_context_only_no_cookie_or_redirect(self):
        token = self.assertion()
        response = self.url_open(
            '/layi/v1/workspace/handoff/' + relay.ticket_hash(TICKET),
            headers={'X-Layi-Workspace-Assertion': token}, allow_redirects=False,
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn('no-store', response.headers.get('Cache-Control', ''))
        self.assertIsNone(response.headers.get('Location'))
        self.assertNotIn('session_id', response.headers.get('Set-Cookie', ''))
        body = response.json()
        self.assertEqual(body['context']['odooNativeUserId'], self.user.id)
        self.assertFalse(body['sessionIssued'])
        self.assertNotIn(TICKET, response.text)

    def test_http_duplicate_bad_path_query_and_expiry_are_not_successful(self):
        token = self.assertion()
        path = '/layi/v1/workspace/handoff/' + relay.ticket_hash(TICKET)
        self.assertEqual(self.url_open(path, headers={'X-Layi-Workspace-Assertion': token}).status_code, 200)
        responses = [
            self.url_open(path, headers={'X-Layi-Workspace-Assertion': token}),
            self.url_open(path + '?uid=2', headers={'X-Layi-Workspace-Assertion': token}),
            self.url_open('/layi/v1/workspace/handoff/not-a-sha256', headers={'X-Layi-Workspace-Assertion': token}),
        ]
        now = int(time.time())
        expired = self.assertion(iat=now - 61, nbf=now - 61, exp=now - 1)
        responses.append(self.url_open(path, headers={'X-Layi-Workspace-Assertion': expired}))
        for response in responses:
            with self.subTest(status=response.status_code):
                self.assertEqual(response.status_code, 401)
                self.assertNotIn('session_id', response.headers.get('Set-Cookie', ''))
                self.assertFalse(response.json().get('sessionIssued', True))

    def test_unconfigured_native_runtime_denies_without_issuing_a_session(self):
        path = '/layi/v1/workspace/handoff/' + relay.ticket_hash(TICKET)
        with patch.dict(config.options.maps[0], {'layi.scope.handoff_adapter': ''}):
            response = self.url_open(path, headers={'X-Layi-Workspace-Assertion': self.assertion()})
        self.assertEqual(response.status_code, 401)
        self.assertNotIn('session_id', response.headers.get('Set-Cookie', ''))
