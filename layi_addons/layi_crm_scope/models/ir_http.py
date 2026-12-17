# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later

import re
import json

from odoo import models

from odoo.exceptions import AccessDenied, AccessError, ValidationError

from odoo.http import request
from werkzeug.exceptions import Unauthorized
from werkzeug.datastructures import WWWAuthenticate


class IrHttp(models.AbstractModel):
    _inherit = 'ir.http'

    @classmethod
    def _auth_method_layi_service_operation(cls, routing):
        request.update_env(su=True)
        headers = request.httprequest.headers
        authorization = headers.get('Authorization', '')
        if not re.fullmatch(r'[Bb][Ee][Aa][Rr][Ee][Rr] [^ ]+', authorization) or request.session.uid is not None:
            raise AccessDenied('Exactly one native operation Bearer token with no browser session is required')
        try:
            raw = request.httprequest.get_data(cache=True, as_text=False)
            if len(raw) > 65536 or request.httprequest.mimetype != 'application/json':
                raise AccessDenied('A bounded JSON native command is required')
            from .binding import operation_envelope
            payload = json.loads(raw.decode('utf-8'))
            command = operation_envelope(payload, payload.get('command'))
            from odoo.addons.layi_service_operation_registry.registry import supported
            if not supported(command['command']):
                raise AccessDenied('Unsupported native operation')
            token = authorization.split(' ', 1)[1]
            authority = request.env['layi_crm_scope.operation_authority']
            admission = authority.verify_operation_authority(
                command, headers.get('X-Layi-Operation-Authority'), token, raw_body=raw,
            )
            user = admission['registered_user']
            request.update_env(user=user, su=False)
            request.session.can_save = False
        except AccessDenied:
            raise
        except (AccessError, ValidationError, ValueError, AttributeError, TypeError, UnicodeError, json.JSONDecodeError) as error:
            raise AccessDenied('Invalid native operation request') from error

        request.layi_operation_authority = admission['registry_ref'], admission['body_digest']
        request.layi_controller_service_uid = user.id
        registered = request.env['layi_crm_scope.operation_registration'].sudo().search([
            ('registry_ref', '=', admission['registry_ref']),
            ('database_ref', '=', command['database_ref']),
            ('application_binding_id', '=', command['application_binding_id']),
            ('service_binding_id', '=', command['service_binding_id']),
            ('company_uuid', '=', command['company_id']),
            ('project_uuid', '=', command['project_id']),
            ('native_user_id', '=', user.id), ('active', '=', True),
        ], limit=1)
        request.layi_native_operation_registration_id = registered.id or None
        request.layi_native_registered_company_uuid = registered.company_uuid or None
        cls._auth_method_user(routing)

    @classmethod
    def _auth_method_layi_contact_note_event(cls, routing):
        if request.httprequest.mimetype != 'application/json' or request.session.uid is not None:
            raise AccessDenied('Only a stateless named native contact-note event is accepted')
        raw = request.httprequest.get_data(cache=True, as_text=False)
        try:
            receipt = request.env['layi.crm.note.admission'].admit(request.httprequest.headers, raw)
            request.layi_contact_note_event = {
                'event_id': receipt['native_event_id'], 'delivery_id': receipt['delivery_id'],
                'payload_digest': __import__('hashlib').sha256(raw).hexdigest(),
                'registration_confirmed': False,
            }
            request.session.can_save = False
        except (AccessDenied, ValidationError, ValueError, KeyError, UnicodeError, json.JSONDecodeError) as error:
            raise AccessDenied('Invalid named native contact-note transport admission') from error

    @classmethod
    def _auth_method_layi_crm_service(cls, routing):
        headers = request.httprequest.headers
        match = re.match(r'^Bearer (.+)$', headers.get('Authorization', ''))
        if not match:
            raise Unauthorized('Layi service API key required', www_authenticate=WWWAuthenticate('bearer'))
        if request.session.uid is not None:
            raise AccessDenied('Browser sessions cannot authorize Layi service operations')
        service_env = request.env['res.users.apikeys'].sudo().env
        uid = request.env['res.users.apikeys']._check_credentials(
            scope='layi_crm_scope', key=match[1],
        )
        user = uid and service_env['res.users'].browse(uid)
        if not uid or not user.active or user.share or not user.has_group('layi_crm_scope.group_layi_crm_service'):
            raise Unauthorized('Invalid confined CRM service credential', www_authenticate=WWWAuthenticate('bearer'))
        request.layi_controller_service_scope ='layi_crm_scope'
        request.layi_controller_service_uid = uid
        request.update_env(user=uid)
        request.session.can_save = False
        cls._auth_method_user(routing)
