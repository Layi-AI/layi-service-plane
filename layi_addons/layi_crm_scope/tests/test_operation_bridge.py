# SPDX-License-Identifier: LGPL-3.0-or-later
import base64
import hashlib
import hmac
import json
import uuid

from odoo.exceptions import AccessDenied, AccessError, MissingError, ValidationError
from odoo.tests import HttpCase

from .common import AGENT_ID, COMPANY_ID, PROJECT_A, PROJECT_B, REGISTRY_ID_B, ScopedCrmCommon
from ..models.binding import RECEIPT_BINDING_VERSION


class OperationBridgeAssertions:
    def receipt_token(self, command, registry=None):
        data = json.dumps({'v': RECEIPT_BINDING_VERSION, 'registry_ref': registry or self.read_registry.registry_ref, 'command': command}, separators=(',', ':')).encode()
        return data.decode() + '.' + base64.urlsafe_b64encode(
            hmac.new(self.fixture_secret, data, hashlib.sha256).digest(),
        ).decode().rstrip('=')

    def fetch(self, command, registry=None):
        return self.facade._get_receipt(self.receipt_token(command, registry))

    def _assert_operation_receipt(self, receipt, command):
        self.assertEqual(receipt['contract_version'], 'layi.odoo.receipt.v1')
        str(uuid.UUID(receipt['receipt_id']))
        self.assertEqual(receipt['command_id'], command['id'])
        self.assertEqual(receipt['request_id'], command['request_id'])
        self.assertEqual(receipt['operation_id'], command['operation_id'])
        self.assertEqual(receipt['application_binding_id'], command['application_binding_id'])
        self.assertEqual(receipt['service_binding_id'], command['service_binding_id'])
        self.assertEqual(receipt['service_key'], 'sales')
        self.assertEqual(receipt['database_ref'], command['database_ref'])
        self.assertEqual(receipt['command'], command['command'])
        self.assertEqual(receipt['requested_operation'], command['requested_operation'])
        self.assertEqual(receipt['actor'], command['actor'])
        self.assertEqual(receipt['origin'], command['origin'])
        self.assertEqual(receipt['authority_revision'], 1)
        self.assertEqual(receipt['status'], 'succeeded')

    def model_extended_create_is_immutable_and_registry_originated(self):
        command = self.extended_command(body={
            'name': 'Operation bridge', 'contact_name': 'Bridge contact',
            'email': 'bridge@example.test', 'expected_revenue': 75,
        })
        receipt = self.execute(command)
        self._assert_operation_receipt(receipt, command)
        self.assertEqual(self.execute(command), receipt)
        stored = self.env['layi.crm.operation.receipt'].search([('command_id', '=', command['id'])])
        self.assertEqual(stored.receipt_id, receipt['receipt_id'])
        self.assertEqual(self.fetch(command), receipt)

        self.binding_registry.search([('registry_ref', '=', self.read_registry.registry_ref)]).write({'revoked': True})
        with self.assertRaises(AccessDenied), self.env.cr.savepoint():
            self.execute(command)
        with self.assertRaises(AccessDenied), self.env.cr.savepoint():
            self.fetch(command)

    def model_extended_actor_and_trusted_metadata_cannot_be_altered(self):
        command = self.extended_command()
        for override in (
            {'actor': {'actor_class': 'human', 'actor_id': 'fixture-worker'}},
            {'actor_class': 'worker'},
            {'origin': None}, {'requested_operation': dict(command['requested_operation'], project_id=PROJECT_B)},
            {'application_binding_id': str(uuid.uuid4())},
        ):
            with self.subTest(override=override):
                altered = self.extended_command(**override)
                with self.assertRaises((AccessDenied, ValidationError)), self.env.cr.savepoint():
                    self.execute(altered, prepare_registry=False)

    def test_get_denies_foreign_project_without_leaking(self):
        foreign = self.extended_command(
            command='crm.contacts.read', project_id=PROJECT_B,
            requested_operation={'name': 'crm.contacts.read', 'operator_company_id': COMPANY_ID, 'project_id': PROJECT_B},
        )
        self.binding_registry.create({
            'registry_ref': REGISTRY_ID_B, 'db_uuid': foreign['database_ref'],
            'company_uuid': COMPANY_ID, 'project_uuid': PROJECT_B,
            'application_id': foreign['application_binding_id'], 'service_id': foreign['service_binding_id'],
            'actor_id': foreign['actor']['actor_id'], 'actor_class': 'worker', 'actor_agent_id': AGENT_ID,
            'operation': 'crm.contacts.read', 'binding_type': 'reseller_project',
        })
        self.execute(foreign, REGISTRY_ID_B)
        command = self.extended_command(body={
            'name': 'Private operation', 'contact_name': 'Private contact',
            'email': 'private@example.test', 'expected_revenue': 10,
        })
        self.execute(command)
        with self.assertRaises((AccessDenied, AccessError)):
            self.fetch(command, REGISTRY_ID_B)
        stored = self.env['layi.crm.operation.receipt'].search([('command_id', '=', command['id'])])
        self.assertEqual(stored.stored_command['actor']['agent_id'], AGENT_ID)

    def model_extended_normalization_rejects_inexact_shapes(self):
        with self.assertRaises(ValidationError):
            self.facade._normalize_envelope(self.extended_command(agent_id=AGENT_ID), 'crm.opportunities.create')
        with self.assertRaises(ValidationError):
            self.facade._normalize_envelope(self.extended_command(actor='fixture-worker'), 'crm.opportunities.create')

    def test_legacy_receipt_remains_compatible(self):
        command = self.command('crm.contacts.read', body={'search': 'nobody@example.test'})
        receipt = self.execute(command, self.read_registry.registry_ref)
        self.assertEqual(set(receipt), {
            'contract_version', 'id', 'request_id', 'operation_id', 'status', 'records', 'source_revision',
        })

        human = self.extended_command(
            command='crm.contacts.read', body={'search': 'nobody@example.test'},
            actor={'actor_class': 'human', 'actor_id': 'staff-fixture'}, origin=None,
            requested_operation={'name': 'crm.contacts.read', 'operator_company_id': COMPANY_ID, 'project_id': PROJECT_A},
        )
        human_registry = self.binding_registry.create({
            'registry_ref': str(uuid.uuid4()), 'db_uuid': human['database_ref'], 'company_uuid': COMPANY_ID,
            'project_uuid': PROJECT_A, 'actor_id': 'staff-fixture', 'actor_class': 'human',
            'application_id': human['application_binding_id'], 'service_id': human['service_binding_id'],
            'service_key': 'sales', 'operation': human['command'], 'binding_type': 'reseller_project',
        })
        human_receipt = self.execute(human, human_registry.registry_ref)
        self.assertEqual(human_receipt['actor'], {'actor_class': 'human', 'actor_id': 'staff-fixture'})
        self.assertIsNone(human_receipt['origin'])
        self.assertEqual(self.fetch(human, human_registry.registry_ref), human_receipt)
        self.assertEqual(set(receipt), {
            'contract_version', 'id', 'request_id', 'operation_id', 'status', 'records', 'source_revision',
        })


class TestOperationBridge(OperationBridgeAssertions, ScopedCrmCommon):
    test_extended_create_is_immutable_and_registry_originated = OperationBridgeAssertions.model_extended_create_is_immutable_and_registry_originated
    test_extended_actor_and_trusted_metadata_cannot_be_altered = OperationBridgeAssertions.model_extended_actor_and_trusted_metadata_cannot_be_altered
    test_get_denies_foreign_project_without_leaking = OperationBridgeAssertions.test_get_denies_foreign_project_without_leaking
    test_extended_normalization_rejects_inexact_shapes = OperationBridgeAssertions.model_extended_normalization_rejects_inexact_shapes
    test_legacy_receipt_remains_compatible = OperationBridgeAssertions.test_legacy_receipt_remains_compatible
