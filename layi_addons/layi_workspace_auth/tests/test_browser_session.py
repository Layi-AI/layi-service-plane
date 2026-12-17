import json
import time
import uuid
from unittest.mock import patch
from odoo import Command
from odoo.exceptions import AccessDenied
from odoo.tests import HttpCase
from odoo.tools import config
from odoo.addons.layi_workspace_auth import relay
from .common import CHALLENGE, COMPANY, ACTOR, TICKET, SECRET, consume_provider


class TestNativeDirectSession(HttpCase):
    def setUp(self):
        super().setUp()
        consume_provider.enabled = True
        self.company = self.env.ref('base.main_company')
        self.company.write({'layi_company_uuid': COMPANY})
        self.company_id = COMPANY
        self.user = self.env['res.users'].create({
            'name': 'Real direct marketing member fixture',
            'login': 'direct-current-human@not-production.invalid',
            'company_id': self.company.id, 'company_ids': [Command.link(self.company.id)],
            'group_ids': [Command.set([
                self.env.ref('base.group_user').id,
                self.env.ref('layi_marketing_workspace.group_layi_marketing_operator').id,
            ])],
        })
        self.application = str(uuid.uuid4())
        self.binding = str(uuid.uuid4())
        self.evidence = str(uuid.uuid4())
        self.mapping = self.env['layi.workspace.mapping'].create({
            'native_user_id': self.user.id, 'actor_user_id': ACTOR,
            'native_database_ref': self.database_ref, 'company_id': self.company.id,
            'application_id': self.application, 'service_key': 'marketing', 'customer_project_id': False,
            'mapped_roles': ['browse'], 'proof_issuer': 'local:credential', 'proof_subject': ACTOR,
            'proof_claim_type': 'configured_local_credential',
            'provisioned_by_user_id': 'current-real-admin', 'registration_evidence': self.evidence,
        })
        self.old_config = {key: config.get(key) for key in [
            'layi.scope.handoff_adapter', 'layi_workspace_auth.relay_secret',
            'layi_workspace_auth.native_database_ref', 'layi_workspace_auth.fixture_authority',
            'layi_workspace_auth.provisioning_actor_user_id', 'layi_workspace_auth.interactive_handoff',
            'layi_workspace_auth.human_oidc_issuers', 'layi_workspace_auth.allow_local_human_provisioning',
            'layi_workspace_auth.service_binding_id', 'layi_workspace_auth.local_human_member_provider',
        ]}
        consume_provider.tickets.clear()
        for key, value in {
            'layi.scope.handoff_adapter': 'odoo.addons.layi_workspace_auth.tests.common:consume_challenge',
            'layi_workspace_auth.relay_secret': relay.encode_key(SECRET),
            'layi_workspace_auth.native_database_ref': self.database_ref,
            'layi_workspace_auth.fixture_authority': True,
            'layi_workspace_auth.provisioning_actor_user_id': 'current-real-admin',
            'layi_workspace_auth.interactive_handoff': True,
            'layi_workspace_auth.human_oidc_issuers': 'local:credential',
            'layi_workspace_auth.allow_local_human_provisioning': True,
            'layi_workspace_auth.service_binding_id': self.binding,
            'layi_marketing_workspace.native_database_ref': self.database_ref,
        }.items():
            config[key] = value
        consume_provider.context = relay.build_context(CHALLENGE, ACTOR, self.user.id, ['browse'], 'browse', None, None) | {
            'applicationId': self.application, 'serviceKey': 'marketing', 'odooNativeUserId': self.user.id,
        }
        config['layi_workspace_auth.local_human_member_provider'] = self.member_provider
        self.member_active = True

    @property
    def database_ref(self):
        return 'e828cf6f-ea00-4da4-915d-e0510509c726'

    def member_provider(self, _):
        return {'accepted': self.member_active, 'roles': ['browse'], 'issuer': 'local:credential', 'subject': ACTOR,
                'identityClaimType': 'configured_local_credential', 'provisionedByUserId':'current-real-admin',
                'mappingEvidenceRef': self.evidence}

    def assertion(self):
        expected = {
            'companyId': COMPANY, 'applicationId': self.application, 'customerProjectId': None,
            'serviceKey': 'marketing', 'purpose':'browse',
        }
        now=int(time.time())
        parts={
            'contractVersion': relay.CONTRACT_VERSION, 'transport':'native_workspace_relay',
            'ticket':TICKET, 'ticketHash':relay.ticket_hash(TICKET),
            'nonce':relay.workspace_nonce(TICKET),
            'actor':{'userId':ACTOR}, 'expected':expected,
            'nativeDatabaseRef':self.database_ref, 'iat':now, 'nbf':now,'exp':now+60,
        }
        return relay.sign_assertion(parts, SECRET)

    def call(self):
        self.opener.cookies.clear()
        return self.url_open('/layi/v1/workspace/browser-entry/' + relay.ticket_hash(TICKET),
                             headers={'X-Layi-Workspace-Assertion':self.assertion()}, allow_redirects=False)

    def test_browser_form_post_creates_actual_current_employee_session(self):
        self.opener.cookies.clear()
        self.session = None
        response = self.opener.post(self.base_url() + '/layi/v1/workspace/browser-entry/' + relay.ticket_hash(TICKET),
            data={'assertion': self.assertion()}, allow_redirects=False)
        self.assertEqual(response.status_code, 303, response.text[:400])
        self.assertEqual(response.headers.get('Location'), '/layi/marketing')
        self.assertTrue(any(cookie.name == 'session_id' for cookie in self.opener.cookies))
        self.assertEqual(self.url_open('/layi/marketing', allow_redirects=False).status_code, 200)

        with patch.dict(config.options.maps[0]):
            config.get('layi_workspace_auth.fixture_authority')
            self.assertEqual(response.status_code,303)
        self.assertTrue(any(cookie.name == 'session_id' for cookie in self.opener.cookies))
        marketing_response = self.url_open('/layi/marketing', allow_redirects=False)
        self.assertEqual(marketing_response.status_code, 200, marketing_response.text[:256])
        self.assertIn('<title>layi — marketing</title>', marketing_response.text.lower())
        self.assertIn('campaigns', marketing_response.text.lower())
        self.assertIn('draft', marketing_response.text.lower())
        self.member_active=False
        self.assertNotEqual(self.url_open('/layi/marketing',allow_redirects=False).status_code,200)
        self.assertEqual(self.call().status_code,401)

    def test_header_proof_real_mapped_session_and_replay_revocation(self):
        response = self.call()
        self.assertEqual(response.status_code, 303, response.text[:400])
        self.assertEqual(response.headers.get('Location'), '/layi/marketing')
        self.assertTrue(any(cookie.name == 'session_id' for cookie in self.opener.cookies))

        marketing_response = self.url_open('/layi/marketing', allow_redirects=False)
        self.assertEqual(marketing_response.status_code, 200, marketing_response.text[:256])
        self.assertIn('<title>layi — marketing</title>', marketing_response.text.lower())
        self.assertIn('campaigns', marketing_response.text.lower())
        self.assertIn('draft', marketing_response.text.lower())
        self.member_active = False
        self.assertNotEqual(self.url_open('/layi/marketing', allow_redirects=False).status_code, 200)
        self.assertEqual(self.call().status_code, 401)

    def tearDown(self):
        for key, value in self.old_config.items():
            config.options.maps[0].pop(key, None)
            if value is not None:
                config[key] = value
        super().tearDown()