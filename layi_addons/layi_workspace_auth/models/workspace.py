# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
import hashlib
import importlib
import json
import time
import uuid
from unittest.mock import patch

from odoo import Command, _, api, fields, models
from odoo.exceptions import AccessDenied
from odoo.http import request, request_var, session as native_session
from odoo.tools import config

from .. import authority, relay

TEST_ADAPTER = 'odoo.addons.layi_workspace_auth.tests.common:consume_challenge'


class LayiWorkspaceHandoff(models.AbstractModel):
    _name = 'layi.workspace.handoff'
    _description = 'Exact internal consumeWorkspaceHandoff authority boundary'

    def _adapter(self):
        path = config.get(relay.ADAPTER_PATH, '')
        if path == authority.HTTP_CALLBACK:
            return authority.consume_http
        # Server config only, never a browser choice. A local callback MUST still
        # call the parent consume atomically; inert local mappings are not proof.
        if path == TEST_ADAPTER and config.get('layi_workspace_auth.fixture_authority'):
            return self._fixture_adapter()
        raise AccessDenied(_('Configured workspace consume authority is unavailable.'))

    def _fixture_adapter(self):
        try:
            callback = getattr(importlib.import_module(TEST_ADAPTER.rsplit(':', 1)[0]), 'consume_challenge')
        except (ImportError, AttributeError) as error:
            raise AccessDenied(_('Fixture consume authority unavailable.')) from error
        # The explicit test callback still verifies the command HMAC and atomically
        # consumes each synthetic ticket exactly once before supplying a context.
        return lambda command, assertion, signature: callback(
            command, relay._canonical(command).decode(), f'{relay._canonical(command).decode()}.{signature}', assertion
        )

    def _consume(self, raw):
        if not isinstance(raw, dict) or set(raw) != {'command', 'assertion'}:
            raise AccessDenied(_('Invalid workspace consume request.'))
        command, assertion = raw['command'], raw['assertion']
        if not isinstance(command, dict) or set(command) != {
            'contractVersion', 'transport', 'nonce', 'ticket', 'actor', 'expected',
        }:
            raise AccessDenied(_('Invalid workspace consume envelope.'))
        if command['contractVersion'] != relay.CONTRACT_VERSION or command['transport'] != 'native_workspace_consume':
            raise AccessDenied(_('Invalid consume audience.'))
        selection = dict(command['expected'])
        database_ref = selection.pop('nativeDatabaseRef', None)
        if not relay.valid_selection(selection) or not relay._uuid(database_ref):
            raise AccessDenied(_('Invalid exact native selection.'))
        command_sign = relay.sign_blob(relay._canonical(command), relay.decode_key())
        return self._adapter()(command, assertion, command_sign)

    @api.model
    def _validate_response(self, consumed, command):
        # A genuine HTTP callback supplies signed context. Test callback's raw
        # returned data follows the same strict semantic schema and bindings.
        context = consumed
        expected = command['expected']
        expected_selection = relay.validate_context(
            context,
            {
                **{key: expected[key] for key in ('companyId', 'applicationId', 'customerProjectId', 'serviceKey', 'purpose')},
                'nativeDatabaseRef': expected['nativeDatabaseRef'],
            },
            command['actor']['userId'],
        )
        mapping = self.env['layi.workspace.mapping'].sudo().bind(
            command['actor']['userId'], expected['nativeDatabaseRef'], context['roles'],
            company_uuid=expected['companyId'], project_id=expected['customerProjectId'],
            application_id=expected['applicationId'], service_key=expected['serviceKey'],
        )
        if (mapping.application_id != expected['applicationId'] or mapping.service_key != expected['serviceKey']
                or len(mapping) != 1):
            raise AccessDenied(_('Native mapping application or service differs from the selection.'))
        if mapping.native_user_id.id != context['odooNativeUserId']:
            raise AccessDenied(_('Returned uid does not match exact actor/project registered mapping.'))
        user, company = mapping.with_user(mapping.native_user_id).sudo(False)._validate_grants(
            expected['serviceKey'], expected['purpose'],
        )
        if user.id != context['odooNativeUserId'] or user.company_id != company:
            raise AccessDenied(_('Mapped native company/uid mismatch.'))
        return context, mapping

    def _company_id(self, company_uuid):
        companies = self.env['res.company'].sudo().search([('layi_company_uuid', '=', company_uuid)])
        if len(companies) != 1:
            raise AccessDenied(_('Exact native company mapping is missing.'))
        return companies.id


class LayiWorkspaceMapping(models.Model):
    _name = 'layi.workspace.mapping'
    _description = 'Installed mirror of exact admin-provisioned native staff mapping'
    _rec_name = 'actor_user_id'
    _mapping_scope_unique = models.Constraint(
        'UNIQUE(actor_user_id, native_database_ref, application_id, service_key, scope_key)',
        'One actor may have one exact database/project native identity.',
    )
    _mapping_uid_unique = models.Constraint(
        'UNIQUE(native_user_id)',
        'A native human identity cannot be shared across staff mappings.',
    )

    native_user_id = fields.Many2one('res.users', required=True, readonly=True, index=True, ondelete='restrict')
    actor_user_id = fields.Char(required=True, readonly=True, index=True)
    native_database_ref = fields.Char(required=True, readonly=True, index=True)
    company_id = fields.Many2one('res.company', required=True, readonly=True, index=True, ondelete='restrict')
    application_id = fields.Char(required=True, readonly=True, index=True)
    service_key = fields.Selection([('sales', 'Sales'), ('marketing', 'Marketing')], required=True, readonly=True)
    customer_project_id = fields.Char(readonly=True, index=True)
    active = fields.Boolean(required=True, default=True, readonly=True)
    mapped_roles = fields.Json(required=True, readonly=True)
    scope_key = fields.Char(compute='_compute_scope_key', store=True, index=True)
    # Browser-native immutable IdP and operator evidence, valid only with
    # independent parent service/registration readback.
    proof_issuer = fields.Char(readonly=True)
    proof_subject = fields.Char(readonly=True)
    proof_claim_type = fields.Selection(
        [('entra_oidc', 'Entra OIDC'), ('configured_local_credential', 'Configured local credential')],
        readonly=True,
    )
    provisioned_by_user_id = fields.Char(readonly=True)
    registration_evidence = fields.Char(readonly=True)

    @api.depends('customer_project_id')
    def _compute_scope_key(self):
        for mapping in self:
            mapping.scope_key = mapping.customer_project_id or 'direct'
    @api.model
    def bind(self, actor_id, database_ref, roles, company_uuid=None, company_id=None, project_id=None,
             application_id=None, service_key=None):
        """Exact native mirror binding, not email/member/admin resolution.

        A native administrator mirrors approved Paperclip mapping after provisioning.
        This independent exact record must still exist for the returned parent
        mapping; absent/revoked/stale roles or project deliberately fail closed.
        """
        domain = [
            ('actor_user_id', '=', actor_id), ('native_database_ref', '=', database_ref),
            ('active', '=', True), ('customer_project_id', '=', project_id),
        ]
        if application_id is not None or service_key is not None:
            domain.extend([('application_id', '=', application_id), ('service_key', '=', service_key)])
        if bool(company_uuid is None) == bool(company_id is None):
            raise AccessDenied(_('Exact company identifier required.'))
        if company_uuid is None:
            domain.append(('company_id', '=', company_id))
        else:
            domain.append(('company_id.layi_company_uuid', '=', company_uuid))
        mapping = self.search(domain, limit=2)
        if len(mapping) != 1 or not relay._roles(roles) or sorted(mapping.mapped_roles) != sorted(roles):
            raise AccessDenied(_('Missing, stale or revoked exact actor/project native identity.'))
        return mapping

    @api.constrains('native_user_id', 'actor_user_id', 'native_database_ref', 'application_id', 'service_key', 'customer_project_id', 'mapped_roles', 'active', 'company_id')
    def _validate_registration(self):
        for mapping in self:
            if (not relay._string(mapping.actor_user_id) or not relay._uuid(mapping.native_database_ref)
                    or not relay._uuid(mapping.application_id) or not mapping.company_id.layi_company_uuid
                    or not relay._roles(mapping.mapped_roles)
                    or mapping.customer_project_id not in (False, None) and not relay._uuid(mapping.customer_project_id)):
                raise AccessDenied(_('Malformed or unscoped native registration.'))
            mapping.with_user(mapping.native_user_id).sudo(False)._validate_grants(mapping.service_key, 'browse')

    def write(self, values):
        if 'customer_project_id' in values:
            for mapping in self:
                if bool(mapping._origin.customer_project_id) != bool(values['customer_project_id']):
                    raise AccessDenied(_('Direct and project mappings cannot change scope type.'))
        return super().write(values)

    def _check_direct_service_user(self, user):
        self.ensure_one()
        sales = user.has_group('layi_workspace_auth.group_sales_overview')
        marketing_group = 'layi_marketing_workspace.group_layi_marketing_operator'
        marketing = bool(self.env.ref(marketing_group, raise_if_not_found=False)) and user.has_group(marketing_group)
        if (user != self.native_user_id or user.id in (1, self.env.ref('base.user_admin').id)
                or user.company_id != self.company_id or self.customer_project_id
                or sales != (self.service_key == 'sales') or marketing != (self.service_key == 'marketing')
                or sales and self.mapped_roles != ['browse']):
            raise AccessDenied(_('A distinct ordinary native user for this direct service is required.'))

    def _validate_company_grants(self, service_key, purpose, company_uuid=None):
        user, company = self._validate_grants(service_key, purpose)
        if company_uuid is not None and company.layi_company_uuid != company_uuid:
            raise AccessDenied(_('Native company does not match authorized company UUID.'))
        return user, company

    def _validate_grants(self, service_key, purpose):
        if len(self) != 1:
            raise AccessDenied(_('Exactly one current native human mapping is required.'))
        if self.env.su:
            # Provisioning must explicitly bound the privileged transaction. A
            # server admin may elevate to create the records, but the validator
            # must never run as that administrator nor mutate ordinary request
            # environment state to obtain a readable user record.
            raise AccessDenied(_('Native human authority cannot use ambient elevation.'))
        user = self.native_user_id
        if (not self.active or not user.active or user.share
                or not user.has_group('base.group_user')
                or user.has_group('base.group_system')
                or user.has_group('base.group_erp_manager')
                or self.company_id not in user.company_ids or len(user.company_ids) != 1
                or self.service_key != service_key or service_key not in ('sales', 'marketing')):
            raise AccessDenied(_('Native human requires an exclusive nonadmin company workspace.'))
        # Company staff cannot be the service-worker identity, public user or portal.
        if user.has_group('layi_crm_scope.group_layi_crm_service'):
            raise AccessDenied(_('The confined service worker cannot be a browser human mapping.'))
        ceilings = {
            'browse': 'layi_workspace_auth.group_layi_workspace_browse',
            'operate': 'layi_workspace_auth.group_layi_workspace_operate',
            'configure': 'layi_workspace_auth.group_layi_workspace_configure',
        }
        granted = {role for role in relay.ROLES if user.has_group(ceilings[role])}
        if granted != set(self.mapped_roles) or not granted.issuperset(self.mapped_roles):
            raise AccessDenied(_('Native role groups differ from registered role ceiling.'))
        if (purpose == 'configure' and 'configure' not in granted) or 'browse' not in granted:
            raise AccessDenied(_('This native human does not have the current purpose ceiling.'))
        return user, self.company_id


class LayiWorkspaceProof(models.AbstractModel):
    _name = 'layi.workspace.proof'
    _description = 'Exact mapped native human proof, interactive only by explicit native entry'

    @api.model
    def _build(self, context, mapping):
        if mapping.native_user_id.id != context['odooNativeUserId']:
            raise AccessDenied(_('Proof native UID does not match its mapping.'))
        if request_var.get(None) is not None and (self.env.uid != context['odooNativeUserId'] or self.env.su):
            raise AccessDenied(_('Native proof cannot use an elevated request environment.'))
        return {
            'contractVersion': relay.CONTRACT_VERSION,
            'kind': 'native_workspace_proof',
            'sessionIssued': False,
            'capabilities': {
                'nativeHumanWorkspace': True, 'interactiveSession': False, 'fullOdooUi': False,
                'nativeDatabaseUser': self.env.user.login, 'roles': list(context['roles']),
                'operations': [],  # No broader/model-level access is inferred from native identity.
            },
            'native': {'userId': self.env.uid, 'companyId': mapping.company_id.id},
            'context': dict(context),
        }

    @api.model
    def _exchange(self, assertion, token_hash):
        """One-time ticket authority check before any request-local user mapping."""
        claims = relay.decode_and_verify(assertion, relay.decode_key(), token_hash)
        command = relay.build_consume_command(claims)
        consumed = self.env['layi.workspace.handoff']._consume({'command': command, 'assertion': assertion})
        context, mapping = self.env['layi.workspace.handoff']._validate_response(consumed, command)
        company = mapping.company_id
        if request_var.get(None) is not None:
            request.update_env(user=context['odooNativeUserId'], context={
                'lang': mapping.native_user_id.lang or 'en_US',
                'tz': mapping.native_user_id.tz or False,
                'allowed_company_ids': company.ids,
            }, su=False)
            request.session.can_save = False
            # No session.uid/authenticate/finalize/cookie or redirect. The only
            # actual authenticated identity is this checked request-local environment;
            # the response is a context proof and does not extend authority into Odoo.
        proof_env = request.env if request_var.get(None) is not None else self.env
        return proof_env['layi.workspace.proof']._build(context, mapping)


def selection(claims):
    return dict(claims['expected'])


def consume_endpoint(token_hash):
    return f'/layi/v1/workspace/handoff/{token_hash}'


def consume_request(endpoint, assertion, query='', native_user=None):
    """In-process native binding test; use no fixture/browser password/cookie."""
    """Exercise exact callback/proof semantics without a live/browser session."""
    assert native_user is not None and isinstance(query, str)
    if query or len(endpoint.rsplit('/', 1)[-1]) != 64:
        raise AssertionError('Invalid endpoint scope')
    with patch('odoo.addons.layi_workspace_auth.models.workspace.request', None):
        return native_user.env['layi.workspace.proof'].with_user(native_user).sudo(False)._exchange(
            assertion, endpoint.rsplit('/', 1)[-1],
        )
