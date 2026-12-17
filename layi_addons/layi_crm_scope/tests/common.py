# SPDX-License-Identifier: LGPL-3.0-or-later
import base64
import hashlib
import hmac
import json
import uuid

from odoo import Command
from odoo.http import request
from odoo.tools import config
from ..models.binding import trusted_claim
from odoo.tests import TransactionCase


REGISTRY_ID = '2b40f727-f1f3-4006-b8d0-278950e06581'
REGISTRY_ID_B = '7800c259-a0ed-4f45-8558-c4479a18c257'
DB_ID = '0fda8033-2a3c-41a8-b432-293546495dc8'
COMPANY_ID = '41b4e461-32d9-4385-89c3-95524ae5cd31'
PROJECT_A = '8274c9a9-81c4-48ba-9264-3f09ad1526eb'
PROJECT_B = '82998fde-d55f-4b7f-9f77-706ea1c765ad'
AGENT_ID = 'aaba57b7-f21a-4742-8035-152177506154'


class ScopedCrmState:
    fixture_secret = b'layi:test-only:key:not-for-live:registry:12345'

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.ref('base.main_company')
        cls.company.layi_company_uuid = COMPANY_ID
        cls.user = cls.env['res.users'].create({
            'name': 'Fixture confined service', 'login': 'layi-test-confined-service',
            'company_id': cls.company.id, 'company_ids': [Command.link(cls.company.id)],
            'group_ids': [Command.link(cls.env.ref('base.group_user').id), Command.unlink(cls.env.ref('base.group_public').id), Command.link(cls.env.ref('layi_crm_scope.group_layi_crm_service').id)],
            'active': True,
        })
        cls.facade = cls.env['layi.crm.operations'].with_user(cls.user)
        cls.binding_registry = cls.env['layi.scope.registry']
        cls.env['ir.config_parameter'].set_str(
            'layi_crm_scope.binding_verification_key',
            base64.b64encode(cls.fixture_secret).decode(),
        )
        config['layi_crm_scope_fixture_registry'] = True
        config['layi_crm_scope.binding_verification_key'] = base64.b64encode(cls.fixture_secret).decode()
        for registry_ref, revision, project in (
            (REGISTRY_ID, 1, PROJECT_A), (REGISTRY_ID_B, 1, PROJECT_B),
            ('b935a5a9-269f-4f53-a0cd-7d0affb91e65', 2, PROJECT_A),
        ):
            cls.binding_registry.create({
                'registry_ref': registry_ref, 'db_uuid': DB_ID, 'company_uuid': COMPANY_ID,
                'project_uuid': project, 'actor_id': AGENT_ID,
                'application_id': 'afbe3ba4-4161-4a4e-821b-4bfbf52a92a1',
                'service_id': 'dd65f491-eea8-43b9-b776-3f8bc0c1a104', 'service_key': 'sales',
                'actor_class': 'worker', 'actor_agent_id': AGENT_ID,
                'authority_revision': revision, 'revoked': revision == 2,
                'operation': 'crm.opportunities.create', 'binding_type': 'reseller_project',
            })
                # The synthetic v1 contract requires one trusted registry+project
        # lineage. Test the read-mandate-keyed grant; replay still re-resolves
        # that exact current binding before reading any cached receipt.
        cls.read_registry = cls.binding_registry.create({
            'registry_ref': REGISTRY_ID,
            'db_uuid': DB_ID, 'company_uuid': COMPANY_ID, 'project_uuid': PROJECT_A,
            'actor_id': AGENT_ID, 'operation': 'crm.contacts.read', 'authority_revision': 1,
            'application_id': 'afbe3ba4-4161-4a4e-821b-4bfbf52a92a1',
            'service_id': 'dd65f491-eea8-43b9-b776-3f8bc0c1a104', 'service_key': 'sales',
            'actor_class': 'worker', 'actor_agent_id': AGENT_ID,
            'binding_type': 'reseller_project',
        })

    @classmethod
    def tearDownClass(cls):
        config['layi_crm_scope_fixture_registry'] = False
        super().tearDownClass()

    def command(self, command='crm.opportunities.create', project=PROJECT_A, revision=1, **overrides):
        values = {
            'contract_version': 'layi.odoo.command.v1', 'contract_revision': 1,
            'id': str(uuid.uuid4()), 'operation_id': str(uuid.uuid4()), 'request_id': str(uuid.uuid4()),
            'database_ref': DB_ID, 'command': command, 'company_id': COMPANY_ID,
            'project_id': project, 'agent_id': AGENT_ID, 'task_id': str(uuid.uuid4()),
            'expected_authority_revision': revision,
            'body': {'search': 'Shared Name'},
        }
        values.update(overrides)
        return values

    def extended_command(self, **overrides):
        command = self.command()
        command.update({
            'application_binding_id': 'afbe3ba4-4161-4a4e-821b-4bfbf52a92a1',
            'service_binding_id': 'dd65f491-eea8-43b9-b776-3f8bc0c1a104',
            'actor': {'actor_class': 'worker', 'actor_id': 'fixture-worker', 'agent_id': AGENT_ID},
            'origin': {'task_id': command['task_id'], 'run_id': str(uuid.uuid4()), 'job_id': str(uuid.uuid4())},
            'requested_operation': {'name': command['command'], 'operator_company_id': COMPANY_ID, 'project_id': PROJECT_A},
        })
        del command['agent_id'], command['task_id']
        command.update(overrides)
        return command

    def token(self, command, registry=REGISTRY_ID):
        data = trusted_claim(command, registry)
        return data.decode() + '.' + base64.urlsafe_b64encode(
            hmac.new(self.fixture_secret, data, hashlib.sha256).digest(),
        ).decode().rstrip('=')

    def prepare_http_registry(self, command, registry=None):
        from ..models.binding import operation_envelope
        normalized = operation_envelope(command, command['command'])
        if normalized['legacy_v1']:
            self.binding_registry.search([
                ('registry_ref', '=', registry or self.read_registry.registry_ref),
                ('operation', '=', command['command']),
            ]).write({'application_id': False, 'service_id': False})
        registry = self.binding_registry.search([
            ('registry_ref', '=', registry or self.read_registry.registry_ref),
            ('operation', '=', command['command']),
        ], limit=1)
        registry.write({
            'application_id': False if normalized['legacy_v1'] else normalized['application_binding_id'],
            'service_id': False if normalized['legacy_v1'] else normalized['service_binding_id'],
            'service_key': 'sales',
            'raw_command': normalized['_external_command'],
            'origin': normalized['origin'], 'actor_class': normalized['actor']['actor_class'],
            'actor_agent_id': normalized['actor'].get('agent_id'),
            'actor_id': normalized['actor']['actor_id'],
        })
        return registry

    def execute(self, command, registry=REGISTRY_ID, prepare_registry=True):
        # Bootstrap admin is fixture setup only. Domain execution below always
        # uses the named non-superuser, noninteractive service identity.
        if prepare_registry:
            self.prepare_http_registry(command, registry)
        digest = hashlib.sha256(json.dumps(command, separators=(',', ':')).encode()).hexdigest()
        return self.facade._execute(
            command, command['command'], self.token(command, registry), digest,
        )


class ScopedCrmCommon(ScopedCrmState, TransactionCase):
    pass
