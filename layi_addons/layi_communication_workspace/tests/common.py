# SPDX-License-Identifier: LGPL-3.0-or-later
import base64
import hashlib
import hmac
import json
import uuid

from odoo import Command
from odoo.tests import HttpCase
from odoo.tools import config

from odoo.addons.layi_crm_scope.tests.common import (
    AGENT_ID, COMPANY_ID, DB_ID, ScopedCrmState,
)


REGISTRY_REF = 'fa973e12-1f7b-465f-8493-737875f5a07f'
APP_ID = '804f6849-6833-4f11-bfc2-a5ae040627a3'
SERVICE_ID = '5a3d9b9b-6214-4194-976c-223cf35a4d75'
ACTOR_ID = 'ordinary-native-communication-worker'


class CommunicationHttpCase(ScopedCrmState, HttpCase):
    integration_key = 'layi-integration-communication-test-only-key-0123456789'
    gateway_key = 'layi-gateway-communication-test-only-key-0123456789'
    gateway_kid = 'communication-test-key'

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.sudo().write({
            'sms_provider': 'twilio',
            'sms_twilio_account_sid': 'AC12345678987654321234567898765432',
            'sms_twilio_auth_token': 'synthetic-company-credential-only',
        })
        cls.sender = cls.env['sms.twilio.number'].sudo().create({
            'company_id': cls.company.id, 'number': '+15551230000',
            'country_id': cls.env.ref('base.us').id,
        })
        cls.partner = cls.env['res.partner'].create({
            'name': 'Consented direct partner', 'phone': '+15557654321',
            'company_id': cls.company.id, 'active': True,
            'layi_company_uuid': COMPANY_ID, 'layi_registry_ref': REGISTRY_REF,
            'layi_customer_project_id': False, 'layi_binding_type': 'direct_company',
        })
        cls.registration = cls.env['layi_crm_scope.operation_registration'].create({
            'registry_ref': REGISTRY_REF, 'database_ref': DB_ID,
            'application_binding_id': APP_ID, 'service_binding_id': SERVICE_ID,
            'company_uuid': COMPANY_ID, 'project_uuid': False, 'native_user_id': cls.user.id,
            'communication_enabled': True,
        })
        for key, value in {
            'layi_crm_scope.integration_hs256_key': cls.integration_key,
            'layi_crm_scope.gateway_hs256_key': cls.gateway_key,
            'layi_crm_scope.gateway_key_id': cls.gateway_kid,
            'layi_crm_scope.native_database_ref': DB_ID,
            'layi_crm_scope.registry_ref': REGISTRY_REF,
        }.items():
            config[key] = value

    @classmethod
    def tearDownClass(cls):
        for key in (
            'layi_crm_scope.integration_hs256_key', 'layi_crm_scope.gateway_hs256_key',
            'layi_crm_scope.gateway_key_id', 'layi_crm_scope.native_database_ref',
            'layi_crm_scope.registry_ref',
        ):
            config[key] = None
        super().tearDownClass()

    def command(self, operation='communication.sms.send', **overrides):
        task_id, run_id, command_id = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
        values = {
            'contract_version': 'layi.odoo.command.v1', 'contract_revision': 1,
            'id': command_id, 'request_id': str(uuid.uuid4()), 'operation_id': str(uuid.uuid4()),
            'database_ref': DB_ID, 'command': operation, 'company_id': COMPANY_ID,
            'project_id': None, 'application_binding_id': APP_ID,
            'service_binding_id': SERVICE_ID, 'expected_authority_revision': 1,
            'requested_operation': {'name': operation, 'operator_company_id': COMPANY_ID, 'project_id': None},
            'actor': {'actor_class': 'worker', 'actor_id': ACTOR_ID, 'agent_id': AGENT_ID},
            'origin': {'task_id': task_id, 'run_id': run_id, 'job_id': str(uuid.uuid4())},
            'body': self.effect_body() if operation == 'communication.sms.send' else self.readback_body(),
        }
        values.update(overrides)
        return values

    def effect_body(self, **overrides):
        values = {
            'contract_version': 'layi.communication.sms.v1',
            'partner_ref': str(uuid.uuid4()), 'sender_number_resource': str(uuid.uuid4()),
            'text': 'Approved synthetic appointment reminder', 'effect_reference': str(uuid.uuid4()),
            'policy_reference': str(uuid.uuid4()), 'consent_reference': str(uuid.uuid4()),
        }
        values.update(overrides)
        return values

    def readback_body(self, approval=None):
        return {'effect_reference': approval.effect_reference if approval else str(uuid.uuid4())}

    def approve(self, **overrides):
        effective = self.effect_body()
        values = {
            'company_id': self.company.id, 'native_company_uuid': COMPANY_ID,
            'registry_ref': REGISTRY_REF, 'operation_registration_id': self.registration.id,
            'partner_ref': effective['partner_ref'], 'partner_id': self.partner.id,
            'sender_number_resource': effective['sender_number_resource'],
            'sender_number_id': self.sender.id, 'recipient_number': self.partner.phone,
            'consent_reference': effective['consent_reference'], 'effect_reference': effective['effect_reference'],
            'policy_reference': effective['policy_reference'], 'active': True,
        }
        values.update(overrides)
        return self.env['layi.communication.sms.effect.approval'].create(values), self.command(body=effective)

    def prepare_registry(self, command):
        operation = command['command']
        binding = self.binding_registry.search([('registry_ref', '=', REGISTRY_REF), ('operation', '=', operation)])
        values = {
            'registry_ref': REGISTRY_REF, 'db_uuid': DB_ID, 'company_uuid': COMPANY_ID,
            'operation': operation,
            'project_uuid': False, 'binding_type': 'direct_company', 'authority_revision': 1,
            'actor_id': ACTOR_ID, 'actor_agent_id': AGENT_ID, 'actor_class': 'worker',
            'application_id': APP_ID, 'service_id': SERVICE_ID, 'service_key': 'communication',
            'origin': command['origin'], 'raw_command': command,
        }
        (binding if binding else self.binding_registry).create(values) if not binding else binding.write(values)
        binding = self.binding_registry.search([('registry_ref', '=', REGISTRY_REF), ('operation', '=', operation)])
        self.assertFalse(binding.revoked)
        return binding

    def token(self, command, service_key='communication'):
        now = 1760000000
        identity = {key: command[key] for key in (
            'application_binding_id', 'service_binding_id', 'database_ref', 'id',
            'request_id', 'operation_id', 'expected_authority_revision', 'company_id',
            'project_id', 'origin',
        )}
        identity.update({
            'command_id': identity.pop('id'), 'authority_revision': identity.pop('expected_authority_revision'),
            'actor_class': 'worker', 'actor_id': ACTOR_ID, 'agent_id': AGENT_ID,
            'provision_mode': 'direct', 'service_key': service_key,
            'command': command['command'], 'requested_operation': command['requested_operation'],
            'iss': 'urn:layi:integration', 'sub': 'odoo-command-invoker',
            'aud': 'urn:layi:registry:operations-api', 'iat': now, 'nbf': now,
            'exp': now + 60, 'jti': command['id'], 'token_use': 'service_access',
            'scope': 'odoo:commands:invoke',
        })
        parts = [
            base64.urlsafe_b64encode(json.dumps({'alg': 'HS256', 'typ': 'JWT'}, separators=(',', ':')).encode()).decode().rstrip('='),
            base64.urlsafe_b64encode(json.dumps(identity, separators=(',', ':')).encode()).decode().rstrip('='),
        ]
        return '.'.join([*parts, base64.urlsafe_b64encode(hmac.new(
            self.integration_key.encode(), '.'.join(parts).encode(), hashlib.sha256,
        ).digest()).decode().rstrip('=')])

    def gateway_signature(self, command):
        digest = hashlib.sha256(json.dumps(command, separators=(',', ':')).encode()).hexdigest()
        claims = json.dumps({
            'v': 'layi.odoo.operation-authority.v1', 'iat': 1760000000,
            'digest': digest, 'kid': self.gateway_kid, 'registry_ref': REGISTRY_REF,
        }, separators=(',', ':'))
        return claims + '.' + base64.urlsafe_b64encode(hmac.new(
            self.gateway_key.encode(), claims.encode(), hashlib.sha256,
        ).digest()).decode().rstrip('=')

    def post(self, command, token=None, prepare=True):
        from odoo.addons.layi_crm_scope.models import operation_gateway
        from types import SimpleNamespace
        from unittest.mock import patch
        if prepare:
            self.prepare_registry(command)
        self.assertFalse(self.env['res.users'].browse(self.user.id)._is_superuser())
        clock = SimpleNamespace(time=lambda: 1760000000)
        with patch.object(operation_gateway, 'time', clock):
            return self.url_open('/layi/v1/service/registry/operations',
                data=json.dumps(command, separators=(',', ':')), headers={
                    'Content-Type': 'application/json',
                    'Authorization': 'Bearer ' + (token or self.token(command)),
                    'X-Layi-Operation-Authority': self.gateway_signature(command),
                    'X-Odoo-Database': self.registry.db_name,
                },
            )
