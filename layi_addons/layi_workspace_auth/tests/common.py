import hashlib
import hmac
import threading
import uuid
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import AccessDenied
from odoo.tests import TransactionCase
from odoo.tools import config

from odoo.addons.layi_workspace_auth import relay
from odoo.addons.layi_workspace_auth.models import workspace

CONTRACT = 'layi.odoo-human-workspace.v1'
COMPANY = 'b140792c-521f-4c47-8779-0fb4d0464081'
APPLICATION = '27c43fa4-a37b-4c69-8ea9-4723ae8efc87'
PROJECT = '6e011ff5-f9c4-4867-8bfd-ea82dfbacbb1'
OTHER_PROJECT = 'cdae4af0-d5bb-40af-b1ea-c11ccc90b8d4'
DATABASE_REF = 'e828cf6f-ea00-4da4-915d-e0510509c726'
CHALLENGE = 'b3d2716b-a7a0-44d5-82de-1f8742dd6e1e'
ACTOR = 'fixture-staff-1'
TICKET = 'pcp_odoo_' + 'N' * 43
SECRET = b'fixture-only-workspace-secret-not-live'


class ConsumeProvider:
    def __init__(self):
        self.calls = []
        self.tickets = set()
        self.context = None
        self.lock = threading.Lock()
        self.enabled = False


consume_provider = ConsumeProvider()


def consume_challenge(command, body, signature, assertion):
    """An isolated synthetic broker; never attached without explicit fixture config."""
    relay.verify_callback_payload(command, body, signature, SECRET)
    relay.decode_and_verify(assertion, SECRET)
    with consume_provider.lock:
        assert consume_provider.enabled
        consume_provider.calls.append(command)
        assert set(command) == {'contractVersion', 'transport', 'nonce', 'ticket', 'actor', 'expected'}
        assert command['contractVersion'] == CONTRACT
        assert command['transport'] == 'native_workspace_consume'
        assert command['ticket'] == TICKET
        assert command['nonce'] == relay.workspace_nonce(TICKET)
        assert command['actor'] == {'userId': ACTOR}
        assert command['expected'] == relay.build_consume_command(relay.decode_and_verify(assertion, SECRET))['expected']
        if TICKET in consume_provider.tickets:
            raise AccessDenied('Fixture ticket already consumed')
        consume_provider.tickets.add(TICKET)
        return consume_provider.context or relay.build_context(CHALLENGE, ACTOR, 0, ['browse'], 'browse', PROJECT, 3)


class WorkspaceFixture(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        consume_provider.tickets.clear()
        consume_provider.calls.clear()
        consume_provider.context = None
        consume_provider.enabled = True
        cls.company = cls.env.ref('base.main_company')
        cls.company.sudo().write({'layi_company_uuid': COMPANY})
        cls.user = cls.env['res.users'].create({
            'name': 'Fixture only native staff',
            'login': 'fixture-native-staff',
            'company_id': cls.company.id,
            'company_ids': [Command.link(cls.company.id)],
            'group_ids': [Command.set([
                cls.env.ref('base.group_user').id,
                cls.env.ref('layi_workspace_auth.group_layi_workspace_browse').id,
            ])],
        })
        cls._fixture_config = {
            'layi.scope.handoff_adapter': 'odoo.addons.layi_workspace_auth.tests.common:consume_challenge',
            'layi_workspace_auth.fixture_authority': True,
            'layi_workspace_auth.relay_secret': relay.encode_key(SECRET),
            'layi_workspace_auth.native_database_ref': DATABASE_REF,
        }
        cls._fixture_config_prior = {key: config.get(key) for key in cls._fixture_config}
        for key, value in cls._fixture_config.items():
            config[key] = value
        cls.mapping = cls.env['layi.workspace.mapping'].create({
            'native_user_id': cls.user.id, 'actor_user_id': ACTOR,
            'native_database_ref': DATABASE_REF, 'company_id': cls.company.id,
            'application_id': APPLICATION, 'service_key': 'sales',
            'customer_project_id': PROJECT, 'mapped_roles': ['browse'],
        })
        consume_provider.context = relay.build_context(CHALLENGE, ACTOR, cls.user.id, ['browse'], 'browse', PROJECT, 3)

    @classmethod
    def tearDownClass(cls):
        for key, value in cls._fixture_config_prior.items():
            config[key] = value
        consume_provider.enabled = False
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        consume_provider.tickets.clear()
        purpose = 'configure' if 'configure' in self.mapping.mapped_roles else 'browse'
        consume_provider.context = relay.build_context(
            CHALLENGE, ACTOR, self.user.id, list(self.mapping.mapped_roles),
            purpose, self.mapping.customer_project_id or None, 3,
        )

    def assertion(self, **changes):
        return relay.issue_assertion(TICKET, workspace.selection(relay.make_relay(TICKET)), SECRET, **changes)

    def submit(self, token_hash=None, assertion=None, query=''):
        endpoint = workspace.consume_endpoint(token_hash or relay.ticket_hash(TICKET))
        assertion = assertion if assertion is not None else self.assertion()
        return workspace.consume_request(endpoint, assertion, query=query, native_user=self.user)

    def patch_broker_context(self, context):
        with patch.dict(consume_provider.__dict__, context=context):
            self.submit()

    def assert_denied(self, exception=None):
        return self.assertRaises(exception or (AssertionError, AccessDenied))
