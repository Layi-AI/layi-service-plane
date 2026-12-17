# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
"""Only exact integration tokens select an installed native service identity."""
import base64
import hashlib
import hmac
import json
import time

from odoo import _, api, fields, models
from odoo.exceptions import AccessDenied
from odoo.tools import config

from .binding import uuid_string

VERSION = 'layi.odoo.operation-authority.v1'
EXPIRY = 60


class LayiOperationRegistration(models.Model):
    _name = 'layi_crm_scope.operation_registration'
    _description = 'Installed native UID for an exact integration service scope'
    _scope_unique = models.Constraint(
        'UNIQUE(registry_ref, database_ref, application_binding_id, service_binding_id, company_uuid, project_uuid)',
        'One native integration service identity per exact installed scope.',
    )

    registry_ref = fields.Char(required=True, index=True, readonly=True)
    database_ref = fields.Char(required=True, index=True, readonly=True)
    application_binding_id = fields.Char(required=True, index=True, readonly=True)
    service_binding_id = fields.Char(required=True, index=True, readonly=True)
    company_uuid = fields.Char(required=True, index=True, readonly=True)
    project_uuid = fields.Char(index=True, readonly=True)
    native_user_id = fields.Many2one('res.users', required=True, index=True, readonly=True, ondelete='restrict')
    active = fields.Boolean(default=True, required=True, readonly=True)

    @api.model
    def _native_uid(self, command, registry_ref):
        """Resolve a registered UID, never a public/admin/user-selected fallback."""
        values = {field: uuid_string(command[field], field) for field in (
            'database_ref', 'application_binding_id', 'service_binding_id', 'company_id',
        )}
        registration = self.search([
            ('registry_ref', '=', uuid_string(registry_ref, 'registry_ref')),
            ('database_ref', '=', values['database_ref']),
            ('application_binding_id', '=', values['application_binding_id']),
            ('service_binding_id', '=', values['service_binding_id']),
            ('company_uuid', '=', values['company_id']),
            ('project_uuid', '=', command['project_id']),
            ('active', '=', True),
            ('native_user_id.active', '=', True),
            ('native_user_id.share', '=', False),
            ('native_user_id.company_id.layi_company_uuid', '=', values['company_id']),
        ], limit=2)
        if len(registration) != 1:
            raise AccessDenied(_('No exact native integration service registration.'))
        user = registration.native_user_id
        if user.id in self._public_and_superuser_ids() or not user.has_group('layi_crm_scope.group_layi_crm_service'):
            raise AccessDenied(_('Native integration service identity is not confined.'))
        return user

    def _public_and_superuser_ids(self):
        from odoo import SUPERUSER_ID
        public = self.env['ir.model.data']._xmlid_to_res_model_res_id('base.public_user')[1]
        return {SUPERUSER_ID, public}


class LayiOperationGatewayAuthority(models.AbstractModel):
    _name = 'layi_crm_scope.operation_authority'
    _description = 'Verified integration operation transport'

    def _verify_integration(self, token, command, now=None):
        key = config.get('layi_crm_scope.integration_hs256_key', '')
        if not isinstance(token, str) or len(token) > 4096 or not isinstance(key, str) or len(key.encode()) < 32:
            raise AccessDenied('Integration native operation authority is not configured')
        try:
            encoded_header, encoded_claims, supplied = token.split('.')
            expected = hmac.new(
                key.encode(), f'{encoded_header}.{encoded_claims}'.encode(), hashlib.sha256,
            ).digest()
            signature = base64.urlsafe_b64decode(supplied + '=' * (-len(supplied) % 4))
            if not hmac.compare_digest(signature, expected):
                raise AccessDenied('Invalid native operation token')

            def decode(segment):
                return json.loads(base64.b64decode(
                    segment + '=' * (-len(segment) % 4), altchars=b'-_', validate=True,
                ))

            if decode(encoded_header) != {'alg': 'HS256', 'typ': 'JWT'}:
                raise AccessDenied('Unsupported operation token algorithm')
            claims = decode(encoded_claims)
            if not isinstance(claims, dict):
                raise AccessDenied('Invalid native operation claims')
            now = int(time.time()) if now is None else now
            for field in ('iat', 'nbf', 'exp'):
                if type(claims.get(field)) is not int:
                    raise AccessDenied('Invalid native operation timestamps')
            if claims['iss'] != 'urn:layi:integration' or claims['sub'] != 'odoo-command-invoker' or claims['aud'] != 'urn:layi:registry:operations-api':
                raise AccessDenied('Wrong native operation identity')
            if claims['iat'] != now or claims['nbf'] != now or claims['exp'] != now + EXPIRY:
                raise AccessDenied('Expired or incorrectly issued operation token')
            return claims
        except (ValueError, TypeError, KeyError, UnicodeDecodeError) as error:
            raise AccessDenied('Invalid native operation token') from error

    def verify_operation_authority(self, command, signature, token, raw_body=None):
        """Verify the fully bound service JWT; an optional gateway adds body-digest proof."""
        encoded = raw_body if raw_body is not None else json.dumps(
            command, separators=(',', ':'), ensure_ascii=True, allow_nan=False,
        ).encode()
        body_digest = hashlib.sha256(encoded).hexdigest()
        now = int(time.time())
        token_claims = self._verify_integration(token, command, now)
        if command['database_ref'] != config.get('layi_crm_scope.native_database_ref', ''):
            raise AccessDenied('Command does not belong to this installed application/database')
        registry_ref = config.get('layi_crm_scope.registry_ref', '')
        if not registry_ref:
            raise AccessDenied('No application registry is installed')
        if signature is not None:
            registry_ref = self._verify_gateway(signature, registry_ref, body_digest, now)
        registry = self.env['layi.scope.registry']._resolve_admission(
            command, None, body_digest, registry_ref=registry_ref,
        )
        provision_mode = {
            'direct_company': 'direct', 'reseller_project': 'reseller',
        }[registry['binding_type']]
        expected = {
            'application_binding_id': registry['application_binding_id'],
            'service_binding_id': registry['service_binding_id'],
            'database_ref': command['database_ref'], 'command_id': command['id'],
            'request_id': command['request_id'], 'operation_id': command['operation_id'],
            'authority_revision': registry['authority_revision'],
            'company_id': registry['company_uuid'], 'project_id': registry['project_uuid'],
            'actor_class': registry['actor']['actor_class'], 'actor_id': registry['actor']['actor_id'],
            'origin': registry['origin'], 'provision_mode': provision_mode, 'service_key': registry['service_key'],
            'command': command['command'], 'requested_operation': command['requested_operation'],
        }
        if registry['actor'].get('agent_id'):
            expected['agent_id'] = registry['actor']['agent_id']
        standard = {
            'iss': 'urn:layi:integration', 'sub': 'odoo-command-invoker',
            'aud': 'urn:layi:registry:operations-api', 'iat': now, 'nbf': now,
            'exp': now + EXPIRY, 'jti': command['id'], 'token_use': 'service_access',
            'scope': 'odoo:commands:invoke',
        }
        if set(token_claims) != set(expected) | set(standard) or any(
            token_claims.get(field) != value for field, value in (expected | standard).items()
        ):
            raise AccessDenied('Operation authority does not match its signed service token')
        registration = self.env['layi_crm_scope.operation_registration'].sudo()
        registered_user = registration._native_uid(command, registry_ref)
        return {
            'registry_ref': registry_ref, 'body_digest': body_digest,
            'registered_user': registered_user,
        }

    def _verify_gateway(self, signature, registry_ref, body_digest, now):
        if not isinstance(signature, str) or len(signature) > 4096 or '.' not in signature:
            raise AccessDenied('Missing native operation gateway signature')
        key = config.get('layi_crm_scope.gateway_hs256_key', '')
        if not isinstance(key, str) or len(key.encode()) < 32:
            raise AccessDenied('Native operation gateway is not configured')
        data, supplied = signature.rsplit('.', 1)
        expected = base64.urlsafe_b64encode(hmac.new(
            key.encode(), data.encode(), hashlib.sha256,
        ).digest()).decode().rstrip('=')
        if not hmac.compare_digest(supplied, expected):
            raise AccessDenied('Invalid native operation signature')
        try:
            claims = json.loads(data)
        except (UnicodeDecodeError, ValueError) as error:
            raise AccessDenied('Invalid native operation signature') from error
        if not isinstance(claims, dict) or set(claims) != {'v', 'iat', 'digest', 'kid', 'registry_ref'}:
            raise AccessDenied('Invalid native operation claims')
        if claims['v'] != VERSION or claims['kid'] != config.get('layi_crm_scope.gateway_key_id', ''):
            raise AccessDenied('Wrong native gateway version or key')
        if type(claims['iat']) is not int or now < claims['iat'] or now - claims['iat'] > EXPIRY:
            raise AccessDenied('Expired or future native operation assertion')
        if claims['registry_ref'] != registry_ref:
            raise AccessDenied('Wrong installed application scope')
        if not hmac.compare_digest(claims['digest'], body_digest):
            raise AccessDenied('Operation changed after gateway signature')
        return registry_ref
