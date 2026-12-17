# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
"""Bounded installed-scope lookups for the registered native worker transport."""
import hashlib
import hmac
import uuid

from odoo import _, api, models
from odoo.exceptions import AccessDenied
from odoo.tools import config


MAX_BODY_BYTES = 16_384
SIGNATURE_CONTEXT = b'layi.native-workspace.registry.v1\0'


def uuid4_string(value):
    try:
        parsed = uuid.UUID(value)
    except (ValueError, TypeError, AttributeError) as error:
        raise AccessDenied('Invalid native registry UUID') from error
    if parsed.version != 4 or str(parsed) != str(value).lower():
        raise AccessDenied('Invalid native registry UUID')
    return str(parsed)


def verify_private_body(raw, supplied):
    """Authenticate only the configured service hop; scope is resolved below."""
    key = config.get('layi_crm_scope.private_interaction_hs256_key', '')
    if not isinstance(supplied, str) or len(supplied) > 128 or not isinstance(key, str) or len(key.encode()) < 32:
        raise AccessDenied('Private native registry authentication is unavailable')
    expected = hashlib.sha256(SIGNATURE_CONTEXT + key.encode() + raw).hexdigest()
    if not hmac.compare_digest(expected, supplied.lower()):
        raise AccessDenied('Invalid private native registry authentication')


def bounded_scope(value):
    if not isinstance(value, dict) or set(value) != {'version', 'scope'} or value['version'] != 1:
        raise AccessDenied('Invalid bounded native registry scope')
    scope = value['scope']
    if not isinstance(scope, dict) or set(scope) != {
        'serviceBindingId', 'companyId', 'applicationId', 'customerProjectId', 'nativeDatabaseRef', 'odooNativeUserId',
    }:
        raise AccessDenied('Invalid bounded native registry scope')
    try:
        result = {
            **scope,
            'serviceBindingId': uuid4_string(scope['serviceBindingId']),
            'companyId': uuid4_string(scope['companyId']),
            'applicationId': uuid4_string(scope['applicationId']),
            'nativeDatabaseRef': uuid4_string(scope['nativeDatabaseRef']),
            'customerProjectId': None if scope['customerProjectId'] is None else uuid4_string(scope['customerProjectId']),
        }
    except (ValueError, TypeError, AttributeError) as error:
        raise AccessDenied('Invalid bounded native registry identity') from error
    if type(scope['odooNativeUserId']) is not int or not 1 <= scope['odooNativeUserId'] <= 2_147_483_647:
        raise AccessDenied('Invalid native employee identity')
    return result


def record_ref(registry_ref, partner_id):
    return str(uuid.uuid5(uuid.UUID(registry_ref), f'res.partner:{partner_id}'))


class LayiNativeRegistryRead(models.AbstractModel):
    _name = 'layi_crm_scope.native_registry_read'
    _description = 'Installed native registry authority, without generic model access'

    @api.model
    def _registration(self, scope):
        registration = self.env['layi_crm_scope.operation_registration'].sudo().search([
            ('registry_ref', '=', scope['serviceBindingId']),
            ('database_ref', '=', scope['nativeDatabaseRef']),
            ('application_binding_id', '=', scope['applicationId']),
            ('company_uuid', '=', scope['companyId']),
            ('project_uuid', '=', scope['customerProjectId']),
            ('active', '=', True),
            ('native_user_id', '=', scope['odooNativeUserId']),
        ], limit=2)
        if len(registration) != 1:
            raise AccessDenied('Installed native registry membership is unavailable')
        user = registration.native_user_id
        # Reuse the exact installed operation guard; no fallback to public or superuser.
        self.env['layi_crm_scope.operation_registration'].with_user(user).sudo()._native_uid({
            'database_ref': scope['nativeDatabaseRef'],
            'application_binding_id': scope['applicationId'],
            'service_binding_id': registration.service_binding_id,
            'company_id': scope['companyId'], 'project_id': scope['customerProjectId'],
        }, registration.registry_ref)
        return registration

    @api.model
    def inspect_employee(self, raw_scope):
        scope = bounded_scope(raw_scope)
        registration = self._registration(scope)
        return {
            'employee': True, 'active': True, 'administrator': False, 'superuser': False,
            'companyId': scope['companyId'], 'applicationId': scope['applicationId'],
            'nativeDatabaseRef': scope['nativeDatabaseRef'],
            'odooNativeUserId': registration.native_user_id.id,
        }

    @api.model
    def resolve_scope(self, raw_scope):
        scope = bounded_scope(raw_scope)
        registration = self._registration(scope)
        for field in ('database_ref', 'application_binding_id', 'service_binding_id', 'company_uuid'):
            if not registration[field]:
                raise AccessDenied('Incomplete installed native registry authority')
        return {
            'version': 1,
            'registryRef': registration.registry_ref,
            'serviceBindingId': registration.service_binding_id,
            'databaseRef': registration.database_ref,
            'companyId': registration.company_uuid,
            'customerProjectId': registration.project_uuid or None,
            'bindingType': 'reseller_project' if registration.project_uuid else 'direct_company',
        }

    @api.model
    def record_uid(self, raw_scope, raw_record):
        scope = bounded_scope(raw_scope)
        registration = self._registration(scope)
        if (not isinstance(raw_record, dict) or set(raw_record) != {'model', 'id'}
                or raw_record['model'] != 'res.partner' or type(raw_record['id']) is not int
                or not 1 <= raw_record['id'] <= 2_147_483_647):
            raise AccessDenied('Invalid bounded native record selection')
        # Check membership of the actual native row, not merely its display name.
        binding = self.env['layi.scope.registry'].sudo().search([
            ('registry_ref', '=', registration.registry_ref),
            ('operation', '=', 'crm.contacts.read'),
            ('revoked', '=', False),
        ], limit=2)
        if (len(binding) != 1
                or binding.db_uuid != registration.database_ref
                or binding.application_id != registration.application_binding_id
                or binding.service_id != registration.service_binding_id
                or binding.company_uuid != registration.company_uuid
                or (binding.project_uuid or None) != (registration.project_uuid or None)
                or binding.binding_type not in {'direct_company', 'reseller_project'}
                or binding.authority_revision < 1):
            raise AccessDenied('Native record registry has no current read authority')
        partner = self.env['res.partner'].browse(raw_record['id']).exists()
        if (len(partner) != 1 or not partner.active
                or partner.layi_registry_ref != registration.registry_ref
                or partner.layi_company_uuid != registration.company_uuid
                or (partner.layi_customer_project_id or None) != (registration.project_uuid or None)
                or partner.layi_binding_type != binding.binding_type
                or partner.company_id != registration.native_user_id.company_id):
            raise AccessDenied('Selected native record is outside the installed scope')
        return {'version': 1, 'recordUid': str(uuid.uuid5(uuid.UUID(registration.registry_ref), f'res.partner:{partner.id}'))}
