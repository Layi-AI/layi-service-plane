import time
import uuid
from unittest.mock import patch
from odoo.tests import HttpCase
from odoo import Command
from odoo.exceptions import AccessDenied
from odoo.tests import TransactionCase
from odoo.tools import config
from odoo.addons.layi_workspace_auth import relay
from .common import ACTOR, CHALLENGE, COMPANY, SECRET


class TestDirectProvisioning(HttpCase):
    def setUp(self):
        super().setUp()
        self.company_id = str(uuid.uuid4())
        self.application = str(uuid.uuid4())
        self.binding = str(uuid.uuid4())
        self.database_ref = str(uuid.uuid4())
        self.evidence = str(uuid.uuid4())
        self.worker_id = str(uuid.uuid4())
        self.registry_ref = str(uuid.uuid4())
        self.company = self.env.ref('base.main_company')
        if self.company.layi_company_uuid != self.company_id:
            self.company.write({'layi_company_uuid': self.company_id})
            self.company.invalidate_recordset()
        self.brand = self.env['layi.workspace.brand.config'].search([])
        if not self.brand:
            self.brand = self.env['layi.workspace.brand.config'].create({'reserved_company_id':self.company.id, 'name': 'Actual configured reseller brand'})
        self.current_actor = 'actual-current-owner'
        self.old = {key:config.get(key) for key in [
            'layi_workspace_auth.native_database_ref', 'layi_workspace_auth.provisioning_transport_registered',
            'layi_workspace_auth.provisioning_actor_user_id', 'layi_workspace_auth.provisioning_secret',
            'layi_workspace_auth.human_oidc_issuers', 'layi_workspace_auth.allow_local_human_provisioning',
            'layi_workspace_auth.worker_secret_registrar', 'layi_workspace_auth.scope_registry_ref',
            'layi_workspace_auth.service_binding_id', 'layi_workspace_auth.fixture_authority',
            'layi_workspace_auth.local_human_member_provider',
        ]}
        for key,value in {
            'layi_workspace_auth.provisioning_secret':relay.encode_key(SECRET),
            'layi_workspace_auth.provisioning_actor_user_id':self.current_actor,
            'layi_workspace_auth.scope_registry_ref':self.registry_ref,
            'layi_workspace_auth.native_database_ref':self.database_ref,
            'layi_workspace_auth.provisioning_transport_registered':True,
            'layi_workspace_auth.human_oidc_issuers':'local:credential',
            'layi_workspace_auth.allow_local_human_provisioning':True,
            'layi_workspace_auth.scope_registry_ref':self.registry_ref,
            'layi_workspace_auth.service_binding_id':self.binding,
            'layi_workspace_auth.fixture_authority':True,
        }.items():
            config[key]=value
        config['layi_workspace_auth.local_human_member_provider'] = self.member_provider

    def member_provider(self, selection):
        return {'accepted': selection['actorUserId'] == self.current_actor, 'roles': ['browse', 'operate'],
            'issuer':'local:credential', 'subject':self.current_actor, 'identityClaimType':'configured_local_credential',
            'provisionedByUserId':self.current_actor, 'mappingEvidenceRef':self.evidence}

    def tearDown(self):
        for key, value in self.old.items():
            config[key] = value
        config.options.maps[0].pop('layi_workspace_auth.local_human_member_provider', None)
        super().tearDown()

    def command(self, operation, extra=None):
        return {'contract':'layi.workspace.pilot.v1', 'operation':operation,
            'issued_at':int(time.time()), 'idempotency_id':str(uuid.uuid4()),
            'actor_user_id':self.current_actor,
            'body':{'company_id':self.company_id, 'application_id':self.application,
                    'binding_id':self.binding, 'database_ref':self.database_ref, **(extra or {})}}

    def execute(self, command, acceptDenial=False):
        from odoo.addons.layi_workspace_auth.models import service_provisioner
        self.opener.cookies.clear()
        response = self.opener.post(self.base_url() + '/layi/internal/provisioning/operations',
            data=service_provisioner._canonical(command),
            headers={'Content-Type':'application/json', 'X-Layi-Workspace-Operator-Signature':service_provisioner.operator_assertion(command)})
        if not acceptDenial:
            self.assertEqual(response.status_code, 200, response.text[:1000])
        else:
            self.assertEqual(response.status_code, 403, response.text[:1000])
            self.assertNotIn('credential', response.text)
            return {}
        return response.json().get('result', response.json())

    def test_real_nonadmin_human_and_distinct_registered_worker(self):
        roots=['crm','mass_mailing','layi_crm_scope','layi_workspace_auth','layi_workspace_brand','layi_marketing_workspace']
        install={}
        self.assertTrue(self.execute(self.command('install_roots',{'roots':roots})))
        readback=self.execute(self.command('read_pilot'))
        human=self.execute(self.command('provision_human',{'actor_user_id':self.current_actor,'display_name':'Real owner mapped human',
            'service_key':'marketing','roles':['browse', 'operate'], 'issuer':'local:credential','subject':self.current_actor,
            'identity_claim_type':'configured_local_credential','mapping_evidence_ref':self.evidence}))
        self.assertNotEqual(human['nativeUserId'],2)
        mapping=self.env['layi.workspace.mapping'].browse(human['id'])
        self.assertTrue(mapping.native_user_id.has_group('layi_marketing_workspace.group_layi_marketing_operator'))
        self.assertFalse(mapping.native_user_id.has_group('base.group_system'))
        self.assertEqual(mapping.proof_issuer,'local:credential')
        self.assertTrue(mapping.native_user_id.has_group('layi_workspace_auth.group_layi_workspace_operate'))
        current = self.execute(self.command('current_human', {'actor_user_id':human['actorUserId'], 'native_user_id':human['nativeUserId'], 'mapping_id':human['id'], 'service_key':'marketing'}))
        self.assertTrue(current['accepted'])
        self.env['layi.scope.registry'].create({'registry_ref':self.registry_ref,'operation':'crm.contacts.read','actor_id':'42','service_key':'sales','actor_class':'worker','actor_agent_id':self.worker_id,'company_uuid':self.company_id,'application_id':self.application,'service_id':self.binding,'db_uuid':self.database_ref,'project_uuid':None,'authority_revision':1,'binding_type':'direct_company','revoked':False})
        captured=[]
        def seal(reference,key,body):
            assert key and isinstance(key,str)
            captured.append((reference,body))
            return {'provider':'operator-sdk','reference':reference}
        config['layi_workspace_auth.worker_secret_registrar']=seal
        worker=self.execute(self.command('provision_worker',{'worker_id':self.worker_id,'service_key':'sales'}))
        self.assertNotEqual(worker['nativeUserId'],human['nativeUserId'])
        registration=self.env['layi_crm_scope.operation_registration'].search([('registry_ref','=',self.registry_ref)],limit=1)
        self.assertEqual(registration.native_user_id.id,worker['nativeUserId'])
        self.assertTrue(registration)
        self.assertEqual(captured[0][0],worker['identityRef'])
        self.assertNotIn('credential',repr(worker))

    def test_one_actor_two_direct_services(self):
        bindings = {key: str(uuid.uuid4()) for key in ('sales', 'marketing')}
        people = {}
        with patch.dict(config.options.maps[0], {
            f'layi_workspace_auth.{key}_service_binding_id': value for key, value in bindings.items()
        }):
            for key, binding in bindings.items():
                roles = ['browse'] if key == 'sales' else ['browse', 'operate']
                people[key] = self.execute(self.command('provision_human', {
                    'actor_user_id': self.current_actor, 'display_name': 'Direct member',
                    'service_key': key, 'binding_id': binding, 'roles': roles,
                    'issuer': 'local:credential', 'subject': self.current_actor,
                    'identity_claim_type': 'configured_local_credential', 'mapping_evidence_ref': str(uuid.uuid4()),
                }))
            self.assertNotEqual(people['sales']['nativeUserId'], people['marketing']['nativeUserId'])
            for key, binding in bindings.items():
                scope = {'binding_id': binding, 'service_key': key}
                self.assertEqual(self.execute(self.command('read_pilot', scope))['humanMappings'], [people[key]])
                other = 'marketing' if key == 'sales' else 'sales'
                self.execute(self.command('read_pilot', dict(scope, binding_id=bindings[other])), acceptDenial=True)

    def test_failed_install_does_not_return_success(self):
        response = self.execute(self.command('install_roots',{'roots':['wrong_module']}), acceptDenial=True)
        self.assertFalse(response.get('availableModules'))

    def test_list_applications_returns_the_installable_catalog(self):
        # The Layi Services surface reads the real Odoo application registry here
        # instead of a hardcoded list. The read must be scoped, must name the
        # applications Odoo flags as installable, and must grant nothing.
        result = self.execute(self.command('list_applications'))
        self.assertEqual(result.get('applicationId'), self.application)
        applications = result.get('applications', [])
        self.assertTrue(applications, 'the catalog must not be empty')
        by_name = {row['name']: row for row in applications}
        # `crm` is an installable Odoo application in this source tree.
        self.assertIn('crm', by_name)
        for row in applications:
            self.assertIsInstance(row.get('installed'), bool)
            self.assertIn(row.get('state'), ('installed', 'uninstalled', 'to upgrade', 'to install'))
