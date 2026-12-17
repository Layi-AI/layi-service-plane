# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later

import hashlib
from unittest.mock import patch
from odoo.exceptions import AccessDenied
from odoo.addons.layi_workspace_auth.tests.common import consume_provider

import psycopg2

from odoo import Command
from odoo.exceptions import ValidationError
from odoo.tools import mute_logger
from odoo.tests import tagged
from odoo.tools import config

from odoo.addons.layi_workspace_auth import relay
from odoo.addons.layi_workspace_auth.models import workspace
from .common import _proof_exchange
from odoo.addons.layi_workspace_auth.tests.common import ACTOR, APPLICATION, CHALLENGE, COMPANY, DATABASE_REF, PROJECT, SECRET, TICKET, WorkspaceFixture

from odoo.addons.layi_workspace_brand.models.config import DEFAULT_PATHS, PREFIX, text


@tagged('at_install', 'layi_workspace_brand')
class TestWorkspaceBrandResolver(WorkspaceFixture):
    def test_text_validation_and_inert_svg(self):
        for value in (' internal\nname ', '', 'Odoo'):
            self.assertFalse(text(value, 80, branded=True))
        for value in (
            b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
            b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"><image href="https://evil.invalid"/></svg>',
            b'<svg xmlns="http://www.w3.org/2000/svg"><style>@import url(https://evil.invalid)</style></svg>',
        ):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                self.env['layi.workspace.brand.config'].validate_image(value, 'image/svg+xml')
        for value in ('../../../etc/passwd', '//169.254.169.254/meta.svg', 'https://evil.invalid/img.png'):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                self.env['layi.workspace.brand.config']._asset('logo', value, self.company.id)

    def test_database_global_brand_can_share_mapped_services(self):
        record = self.env['layi.workspace.brand.config'].create({'reserved_company_id': self.company.id})
        self.env['ir.config_parameter'].set_str(PREFIX + 'logo', 'a' * 64)
        self.env['ir.config_parameter'].set_str(PREFIX + 'icon', 'b' * 64)
        with self.assertRaises(Exception):
            self.env['layi.workspace.brand.config'].create({
                'reserved_company_id': self.company.id,
                'display_name': 'Unsupported per-project consumer brand',
            })
        self.assertFalse(hasattr(record, 'customer_project_id'))
        self.assertTrue(record.database_singleton)


class TestBrandProvisioning(WorkspaceFixture):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user.write({'group_ids': [Command.link(cls.env.ref('layi_workspace_brand.group_brand_provisioner').id), Command.link(cls.env.ref('layi_workspace_auth.group_layi_workspace_configure').id)]})
        cls.mapping.write({'mapped_roles': ['browse', 'configure']})
        consume_provider.calls.clear()
        consume_provider.tickets.clear()
        consume_provider.context = relay.build_context(CHALLENGE, ACTOR, cls.user.id, ['browse', 'configure'], 'configure', PROJECT, 3)
        cls.consume_patch = patch.object(type(cls.env['layi.workspace.proof']), '_exchange', _proof_exchange)
        cls.consume_patch.start()

    @classmethod
    def tearDownClass(cls):
        cls.consume_patch.stop()
        super().tearDownClass()

    def assertion(self, **changes):
        ticket = changes.pop('ticket', TICKET)
        claims = relay.make_relay(ticket)
        claims['actor'] = {'userId': ACTOR}
        claims['expected'] = {'companyId': COMPANY, 'applicationId': APPLICATION, 'customerProjectId': PROJECT, 'serviceKey': 'sales', 'purpose': 'configure'}
        return relay.issue_assertion(ticket, claims['expected'], SECRET, **changes)

    def test_configure_authority_roundtrip(self):
        ticket_hash = relay.ticket_hash(TICKET)
        payload = {'tokenHash': ticket_hash, 'brand': {'display_name': 'Example reseller workspace', 'short_name': 'Example Reseller', 'support_message': 'Contact support@reseller.invalid.'}, 'assets': {'logo': DEFAULT_PATHS['logo'], 'icon': DEFAULT_PATHS['icon']}}
        with self.assertRaises(ValidationError):
            self.env['layi.workspace.brand.config'].provision(self.assertion(), payload)
        # Only the server's explicit provisioning context reaches private storage.
        record = self.env['layi.workspace.brand.config'].with_user(self.user).with_context(layi_brand_operator_provision=True, layi_brand_source_company_id=self.company.id).provision(self.assertion(), payload)
        self.assertEqual(record['scope'], 'database')
        rows = self.env['layi.workspace.brand.config'].sudo().search([])
        self.assertEqual(rows.name, 'Example reseller workspace')
        brand = self.env['layi.workspace.brand'].public()
        self.assertEqual(brand['display_name'], 'Example reseller workspace')
        for kind in ('logo', 'icon'):
            resolved = self.env['layi.workspace.brand'].asset(kind, brand[kind + '_version'])
            self.assertIsNotNone(resolved)
            self.assertEqual(hashlib.sha256(resolved[0]).hexdigest(), brand[kind + '_version'])
            self.assertEqual(brand[kind + '_mimetype'], resolved[1])

    def test_two_brands_same_shared_db_dual_project_is_explicitly_rejected(self):
        record = self.env['layi.workspace.brand.config'].create({'reserved_company_id': self.company.id})
        with self.assertRaises(psycopg2.IntegrityError), self.env.cr.savepoint(), mute_logger("odoo.sql_db"):
            self.env["layi.workspace.brand.config"].create({
                "reserved_company_id": self.company.id,
                "display_name": "Second alternate DB brand",
            })
        self.assertEqual(record.name, 'Layi')

