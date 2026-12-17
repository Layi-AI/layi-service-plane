# SPDX-License-Identifier: LGPL-3.0-or-later
import uuid
from odoo import Command
from odoo.tests import TransactionCase
from odoo.tools import config

COMPANY = 'd12d5f27-d018-463f-a5ce-f1a137520f78'
OTHER_COMPANY = '183baaff-5d3e-443b-967b-94ba26236338'
APPLICATION = 'a12a43a1-5445-4430-9a26-f8fe03674d36'
DATABASE = str(uuid.uuid4())

class MarketingFixture(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._prior_database_ref = config.get('layi_marketing_workspace.native_database_ref')
        config['layi_marketing_workspace.native_database_ref'] = DATABASE
        cls.company = cls.env.ref('base.main_company')
        cls.company.country_id = cls.env.ref('base.us')
        cls.company.write({'layi_company_uuid': COMPANY})
        other_partner = cls.env['res.partner'].create({
            'name': 'Other company', 'layi_company_uuid': OTHER_COMPANY,
            'layi_registry_ref': DATABASE, 'layi_binding_type': 'direct_company',
        })
        cls.other_company = cls.env['res.company'].create({
            'name': 'Other company', 'partner_id': other_partner.id,
            'country_id': cls.company.country_id.id, 'layi_company_uuid': OTHER_COMPANY,
        })
        cls.user = cls.env['res.users'].create({
            'name': 'Marketing operator', 'login': 'marketing-fixture-operator',
            'email': 'marketing-operator@example.test',
            'password': 'fixture-password-not-production',
            'company_id': cls.company.id, 'company_ids': [Command.link(cls.company.id)],
            'group_ids': [Command.set([
                cls.env.ref('base.group_user').id,
                cls.env.ref('layi_workspace_auth.group_layi_workspace_browse').id,
                cls.env.ref('layi_workspace_auth.group_layi_workspace_operate').id,
                cls.env.ref('layi_marketing_workspace.group_layi_marketing_operator').id,
            ])],
        })
        cls.mapping = cls.env['layi.workspace.mapping'].create({
            'native_user_id': cls.user.id, 'actor_user_id': 'staff-marketing',
            'native_database_ref': DATABASE, 'company_id': cls.company.id,
            'application_id': APPLICATION, 'service_key': 'marketing',
            'mapped_roles': ['browse', 'operate'],
        })
        assert not cls.mapping.customer_project_id

    @classmethod
    def tearDownClass(cls):
        config['layi_marketing_workspace.native_database_ref'] = cls._prior_database_ref
        super().tearDownClass()

    def scoped(self, model='layi.marketing.operations', **context):
        # Test harness uses superuser fixtures but operations must run as real
        # non-superuser native human. with_user alone preserves that admin SU.
        return self.env[model].with_user(self.user).sudo(False).with_context(allowed_company_ids=[self.company.id], layi_marketing_database_ref=DATABASE, **context)

    def contact(self, name, company=None):
        return self.env['mailing.contact'].with_context(layi_marketing_company_id=None).create({'name': name, 'email': f'{name.lower().replace(" ", "-")}@example.test', 'layi_company_id': None if company is None else company.id})

    def executed(self, operation, body):
        return self.scoped()._execute_browser(operation, body)
