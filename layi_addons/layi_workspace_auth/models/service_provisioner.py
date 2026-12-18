# SPDX-License-Identifier: LGPL-3.0-or-later
"""Native bounded service installer and distinct ordinary human/worker identities."""
import hashlib
import hmac
import secrets
import time
from datetime import datetime, timedelta, timezone
import uuid
from odoo import Command, _, api, fields, models
from odoo.exceptions import AccessDenied
from odoo.http import request
from odoo.tools import config

from .. import relay

CONTRACT = 'layi.workspace.pilot.v1'
OPERATIONS = {'read_pilot', 'install_roots', 'provision_human', 'provision_worker', 'current_human', 'list_applications'}


def _canonical(command):
    return relay._canonical(command)


def operator_assertion(command):
    raw = _canonical(command)
    signature = relay.sign_blob(raw, relay.decode_key('layi_workspace_auth.provisioning_secret'))
    return f'{raw.decode()}.{signature}'


def _bounded_body(command):
    if not isinstance(command, dict):
        raise AccessDenied(_('A command envelope is required.'))
    required = {'contract', 'operation', 'issued_at', 'idempotency_id', 'actor_user_id', 'body'}
    if set(command) != required or command['contract'] != CONTRACT or command['operation'] not in OPERATIONS:
        raise AccessDenied('Bounded native operation envelope required')
    if (not relay._uuid(command['idempotency_id']) or not relay._string(command['actor_user_id'])
            or command['actor_user_id'] != config.get('layi_workspace_auth.provisioning_actor_user_id')
            or not isinstance(command['body'], dict)
            or not request or request.session.uid
            or command['issued_at'] > time.time() + 5 or command['issued_at'] < time.time() - 120):
        raise AccessDenied(_('Registered current operator approval is required.'))
    return command['body']


def _company_scope(body):
    """Company/database scope for operations that are not binding-specific.

    `list_applications` reads the whole application registry for the bound
    company, so it has no binding to name; everything else still requires one.
    """
    fields = ('company_id', 'application_id', 'database_ref')
    if not all(relay._uuid(body.get(key)) for key in fields):
        raise AccessDenied(_('Exact opaque application reference required.'))
    if body['database_ref'] != config.get('layi_workspace_auth.native_database_ref'):
        raise AccessDenied(_('The native application has a different owned database.'))
    return {key: body[key] for key in fields}


def _scope(body):
    fields = ('company_id', 'application_id', 'binding_id', 'database_ref')
    if not all(relay._uuid(body.get(key)) for key in fields):
        raise AccessDenied(_('Exact opaque application reference required.'))
    if body['database_ref'] != config.get('layi_workspace_auth.native_database_ref'):
        raise AccessDenied(_('The native application has a different owned database.'))
    return {key: body[key] for key in fields}


class LayiPilotOperationLog(models.Model):
    _name = 'layi.workspace.pilot.operation'
    _description = 'Idempotence for ordinary nonsecret operator registration operations'
    command_id = fields.Char(required=True, readonly=True, index=True)
    command_digest = fields.Char(required=True, readonly=True)
    result = fields.Json(required=True, readonly=True)
    _unique = models.Constraint('UNIQUE(command_id)', 'A scoped operation result cannot be reinterpreted')


class LayiPilotServiceRegistration(models.Model):
    _name = 'layi.workspace.pilot.worker'
    _description = 'Distinct confined native worker, not a browser human'
    worker_id = fields.Char(required=True, readonly=True, index=True)
    application_id = fields.Char(required=True, readonly=True)
    binding_id = fields.Char(required=True, readonly=True)
    native_user_id = fields.Many2one('res.users', required=True, readonly=True)
    identity_ref = fields.Char(required=True, readonly=True)
    active = fields.Boolean(default=True, required=True, readonly=True)


class LayiNativeServicePilot(models.AbstractModel):
    _name = 'layi.workspace.native.pilot'
    _description = 'Deployer-scoped root installation, nonadmin humans and confined workers'

    @api.model
    def execute(self, command):
        body = _bounded_body(command)
        expected_op_sig = operator_assertion(command)
        if not hmac.compare_digest(request.httprequest.headers.get('X-Layi-Workspace-Operator-Signature', '').rsplit('.', 1)[-1], expected_op_sig.rsplit('.', 1)[-1]):
            raise AccessDenied(_('Native service operator signature is missing or untrusted.'))
        service = body.get('service_key')
        if service not in (None, 'sales', 'marketing'):
            raise AccessDenied(_('Only curated direct company Sales or Marketing services are supported.'))
        # Only configured operator signed operation command is used to perform writes.
        if command['operation'] in ('provision_human', 'provision_worker', 'install_roots') and not config.get('layi_workspace_auth.provisioning_transport_registered'):
            raise AccessDenied(_('This application has no registered operator module provisioner.'))
        prior = self.env['layi.workspace.pilot.operation'].search([('command_id', '=', command['idempotency_id'])])
        digest = hashlib.sha256(_canonical(command)).hexdigest()
        if prior:
            if prior.command_digest != digest:
                raise AccessDenied('Exact operator retry must not change payload scope')
            return prior.result
        table = {
            'read_pilot': self._read_pilot, 'install_roots': self._install_roots,
            'provision_human': self._provision_human, 'provision_worker': self._provision_worker,
            'current_human': self._current_human, 'list_applications': self._list_applications,
        }
        result = table[command['operation']](body)
        self.env['layi.workspace.pilot.operation'].create({'command_id': command['idempotency_id'], 'command_digest': digest, 'result': result})
        self.env.flush_all()
        return result

    @api.model
    def _register_company(self, body, scope=_scope):
        scope_body = scope(body)
        company = self.env['res.company'].sudo().search([('layi_company_uuid', '=', scope_body['company_id'])])
        if len(company) != 1:
            raise AccessDenied(_('Exactly one configured company is required.'))
        brands = self.env['layi.workspace.brand.config'].sudo().search([])
        if len(brands) > 1:
            raise AccessDenied(_('Multiple native presentation registrations cannot select a service company.'))
        if brands and brands.reserved_company_id != company:
            raise AccessDenied(_('The configured active brand/company is different from this application.'))
        return company

    @api.model
    def _read_pilot(self, body):
        self._register_company(body)
        installed = self.env['ir.module.module'].search([
            ('name', 'in', ['crm', 'mass_mailing', 'layi_crm_scope', 'layi_workspace_auth',
                            'layi_workspace_brand', 'layi_marketing_workspace']),
            ('state', '=', 'installed'),
        ])
        mappings = self.env['layi.workspace.mapping'].sudo().search([
            ('application_id', '=', body['application_id']), ('native_database_ref', '=', body['database_ref']),
            ('customer_project_id', '=', False), ('active', '=', True),
        ])
        workers = self.env['layi.workspace.pilot.worker'].sudo().search([
            ('application_id', '=', body['application_id']), ('binding_id', '=', body['binding_id']), ('active', '=', True),
        ])
        return {'contract': CONTRACT, 'applicationId': body['application_id'],
                'availableModules': sorted(installed.mapped('name')),
                'humanMappings': [self._person(row) for row in mappings],
                'workerMappings': [{'paperclipWorkerId': w.worker_id,
                                    'nativeUserId': w.native_user_id.id, 'identityRef': w.identity_ref,
                                    'active': w.active} for w in workers]}

    @api.model
    def _list_applications(self, body):
        """Every installable business application the registry can offer.

        Read-only: it reports `ir.module.module` rows flagged `application`, so
        the Layi Services surface lists the real catalog instead of a hardcoded
        set. It grants nothing — activation still goes through `install_roots`
        with the fixed reviewed roots — and it is scoped to the registered
        company like every other bounded operation.
        """
        self._register_company(body, scope=_company_scope)
        modules = self.env['ir.module.module'].sudo().search([
            ('application', '=', True),
            ('state', 'in', ('installed', 'uninstalled', 'to upgrade', 'to install')),
        ], order='shortdesc, name')
        applications = [{
            'name': module.name,
            'label': module.shortdesc or module.name,
            'summary': module.summary or '',
            'state': module.state,
            'installed': module.state == 'installed',
        } for module in modules]
        return {'contract': CONTRACT, 'applicationId': body['application_id'], 'applications': applications}

    @api.model
    def _person(self, mapping):
        return {'id': mapping.id, 'actorUserId': mapping.actor_user_id,
                'nativeUserId': mapping.native_user_id.id, 'serviceKey': mapping.service_key,
                'issuer': mapping.proof_issuer, 'subject': mapping.proof_subject,
                'identityClaimType': mapping.proof_claim_type,
                'provisionedByUserId': mapping.provisioned_by_user_id,
                'roles': list(mapping.mapped_roles), 'mappingEvidenceRef': mapping.registration_evidence}

    @api.model
    def _install_roots(self, body):
        self._register_company(body)
        expected = {
            'sales': ['crm', 'layi_crm_scope', 'layi_workspace_auth', 'layi_workspace_brand'],
            'marketing': ['crm', 'mass_mailing', 'layi_crm_scope', 'layi_workspace_auth',
                          'layi_workspace_brand', 'layi_marketing_workspace'],
        }
        if list(body.get('roots', [])) not in list(expected.values()):
            raise AccessDenied('Only fixed reviewed direct-service roots are accepted')
        tables = self.env['ir.module.module'].sudo()
        pending = tables.search([('name', 'in', body['roots']), ('state', '=', 'uninstalled')])
        if pending:
            pending.button_immediate_install()
        readback = tables.search([('name', 'in', body['roots']), ('state', '=', 'installed')]).mapped('name')
        if set(readback) != set(body['roots']):
            raise AccessDenied('Installed source-module readback did not confirm the entire selected set')
        return self._read_pilot(body)

    @api.model
    def _provision_human(self, body):
        company = self._register_company(body)
        if body['service_key'] not in ('sales', 'marketing') or not relay._roles(body['roles']) or 'browse' not in body['roles']:
            raise AccessDenied('Exact ordinary employee role ceiling required')
        if not relay._string(body['display_name']) or not relay._string(body['actor_user_id']) or not relay._string(body['subject']):
            raise AccessDenied('Real employee identity subject and display name required')
        if list(config.get('layi_workspace_auth.human_oidc_issuers', '').split()) and body['issuer'] not in config['layi_workspace_auth.human_oidc_issuers'].split():
            raise AccessDenied('Human issuer is not registered for native SSO')
        if body['identity_claim_type'] not in ('entra_oidc', 'configured_local_credential'):
            raise AccessDenied('Strict identity claim unknown')
        if body['identity_claim_type'] == 'configured_local_credential' and not config.get('layi_workspace_auth.allow_local_human_provisioning'):
            raise AccessDenied('Local test-only provisioning is not enabled')
        if not relay._uuid(body['mapping_evidence_ref']):
            raise AccessDenied('Current provisioner approval evidence is required')
        search = [
            ('actor_user_id', '=', body['actor_user_id']), ('application_id', '=', body['application_id']),
            ('service_key', '=', body['service_key']), ('native_database_ref', '=', body['database_ref']),
            ('customer_project_id', '=', False), ('active', '=', True),
        ]
        roles = body['roles']
        permitted_roles = {
            'marketing': (['browse'], ['browse', 'operate'], ['browse', 'operate', 'configure']),
            'sales': (['browse'],),
        }
        if roles not in permitted_roles[body['service_key']]:
            raise AccessDenied('Role list is not the exact permitted hierarchy for this service')
        previous = self.env['layi.workspace.mapping'].search(search, limit=2)
        if previous:
            if (len(previous) != 1 or previous.proof_issuer != body['issuer'] or previous.proof_subject != body['subject']
                    or previous.provisioned_by_user_id != config['layi_workspace_auth.provisioning_actor_user_id']
                    or previous.registration_evidence != body['mapping_evidence_ref'] or list(previous.mapped_roles) != roles):
                raise AccessDenied('Native identity cannot be silently rebound')
            previous.with_user(previous.native_user_id).sudo(False)._validate_grants('marketing', 'browse')
            return self._person(previous)
        if body['service_key'] != 'marketing':
            raise AccessDenied('Only curated direct Marketing browser workspace is currently implemented')
        groups = [
            self.env.ref('base.group_user'),
            self.env.ref('layi_marketing_workspace.group_layi_marketing_operator'),
        ]
        if 'browse' in roles:
            groups.append(self.env.ref('layi_workspace_auth.group_layi_workspace_browse'))
        if 'operate' in roles:
            groups.append(self.env.ref('layi_workspace_auth.group_layi_workspace_operate'))
        if 'configure' in roles:
            groups.append(self.env.ref('layi_workspace_auth.group_layi_workspace_configure'))
        user = self.env['res.users'].sudo().create({
            'name': body['display_name'], 'login': f"layi-employee-{uuid.uuid4().hex}@identity.invalid",
            'company_id': company.id, 'company_ids': [Command.set(company.ids)],
            'group_ids': [Command.set([group.id for group in groups])],
        })
        if user.share or user.id == self.env.ref('base.user_admin').id or user.has_group('base.group_system') or user.has_group('layi_crm_scope.group_layi_crm_service'):
            raise AccessDenied('Privileged service/superuser employee cannot be created')
        _roles = roles
        mapping = self.env['layi.workspace.mapping'].create({
            'native_user_id': user.id, 'actor_user_id': body['actor_user_id'],
            'native_database_ref': body['database_ref'], 'company_id': company.id,
            'application_id': body['application_id'], 'service_key': body['service_key'],
            'customer_project_id': False, 'mapped_roles': _roles, 'active': True,
            'proof_issuer': body['issuer'], 'proof_subject': body['subject'],
            'proof_claim_type': body['identity_claim_type'],
            'provisioned_by_user_id': config['layi_workspace_auth.provisioning_actor_user_id'],
            'registration_evidence': body['mapping_evidence_ref'],
        })
        mapping.with_user(user).sudo(False)._validate_grants('marketing', 'browse')
        return self._person(mapping)

    @api.model
    def _provision_worker(self, body):
        company = self._register_company(body)
        if not relay._uuid(body['worker_id']) or body['service_key'] != 'sales':
            raise AccessDenied('Worker is valid only for an actual assigned bounded Sales application')
        current = self.env['layi.workspace.pilot.worker'].search([
            ('worker_id', '=', body['worker_id']), ('application_id', '=', body['application_id']),
            ('binding_id', '=', body['binding_id']), ('active', '=', True),
        ])
        if current:
            if len(current) != 1 or current.native_user_id.id in self.env['layi.workspace.mapping'].search([]).mapped('native_user_id').ids:
                raise AccessDenied('Worker/human identity separation mismatch')
            return {'paperclipWorkerId': current.worker_id,
                    'nativeUserId': current.native_user_id.id, 'active': current.active,
                    'identityRef': current.identity_ref}
        registry_ref = config.get('layi_workspace_auth.scope_registry_ref', '')
        binding = self.env['layi.scope.registry'].search([('registry_ref', '=', registry_ref), ('operation', '=', 'crm.contacts.read')])
        expected = {
            'applicationBindingId': body['application_id'], 'serviceBindingId': body['binding_id'],
            'companyId': company.layi_company_uuid, 'projectId': None, 'workerId': body['worker_id'],
        }
        if (len(binding) != 1 or binding.revoked or binding.actor_class != 'worker'
                or binding.actor_agent_id != body['worker_id'] or binding.application_id != body['application_id']
                or binding.service_id != body['binding_id'] or binding.db_uuid != body['database_ref']
                or binding.company_uuid != company.layi_company_uuid or binding.project_uuid
                or binding.binding_type != 'direct_company'):
            raise AccessDenied('Actual assigned worker has no matching operational binding')
        user = self.env['res.users'].create({
            'name': 'Layi registered Sales worker', 'login': f"layi-worker-{uuid.uuid4().hex}@service.invalid",
            'company_id': company.id, 'company_ids': [Command.set(company.ids)],
            'group_ids': [Command.set([self.env.ref('base.group_user').id,
                                      self.env.ref('layi_crm_scope.group_layi_crm_service').id])],
        })
        if user.has_group('layi_marketing_workspace.group_layi_marketing_operator'):
            raise AccessDenied('Confined worker is not a human/browser service employee')
        self.env['layi_crm_scope.operation_registration'].create({
            'registry_ref': registry_ref, 'database_ref': body['database_ref'],
            'application_binding_id': body['application_id'], 'service_binding_id': body['binding_id'],
            'company_uuid': company.layi_company_uuid, 'project_uuid': False,
            'native_user_id': user.id, 'active': True,
        })
        key = self.env['res.users.apikeys'].with_user(user)._generate('layi_crm_scope', 'Layi worker service access', datetime.utcnow() + timedelta(hours=1))
        if not key:
            raise AccessDenied('Scoped worker API key could not be produced')
        identity_ref = str(uuid.uuid4())
        registrar = config.get('layi_workspace_auth.worker_secret_registrar')
        if not callable(registrar):
            raise AccessDenied('An actual configured operator secret registrar is required')
        # Seal once in memory, never return the key to browser/receipt records.
        sealed = registrar(identity_ref, key, body)
        if not isinstance(sealed, dict) or sealed.get('provider') != 'operator-sdk' or sealed.get('reference') != identity_ref:
            raise AccessDenied('Scoped worker secret sealing did not return its opaque operator reference')
        self.env['layi.workspace.pilot.worker'].create({
            'worker_id': body['worker_id'], 'application_id': body['application_id'],
            'binding_id': body['binding_id'], 'native_user_id': user.id,
            'identity_ref': identity_ref, 'active': True,
        })
        return {'paperclipWorkerId': body['worker_id'], 'nativeUserId': user.id,
                'identityRef': identity_ref, 'active': True}

    @api.model
    def _current_human(self, body):
        if not relay._uuid(body['service_binding_id'] if 'service_binding_id' in body else body['binding_id']):
            raise AccessDenied('Exact current service binding required')
        mapping = self.env['layi.workspace.mapping'].sudo().browse(body.get('mapping_id')).exists()
        if not mapping or mapping.native_user_id.id != body['native_user_id'] or mapping.actor_user_id != body['actor_user_id']:
            raise AccessDenied('Exact current mapping does not match the native employee')
        mapping.with_user(mapping.native_user_id).sudo(False)._validate_grants(mapping.service_key, 'browse')
        person = self._person(mapping)
        from .browser_pilot import LayiBrowserPerson
        member = LayiBrowserPerson._current_scope(mapping)[2]
        return {'accepted': True, **person, 'roles': list(mapping.mapped_roles), 'serviceKey': mapping.service_key}
