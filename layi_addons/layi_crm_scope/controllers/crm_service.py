# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later

import hashlib
import json
import logging

from odoo import _, http
from odoo.exceptions import AccessDenied, AccessError, MissingError, ValidationError
from odoo.http import request
from werkzeug.exceptions import BadRequest, Forbidden, NotFound, UnprocessableEntity


_logger = logging.getLogger(__name__)
BINDING_HEADER = 'X-Layi-Trust-Binding'
LIMIT = 65536


class LayiCrmServiceController(http.Controller):

    @http.route('/layi/internal/odoo/workspace/employee', type='http', auth='public', methods=['POST'], csrf=False, save_session=False, readonly=True)
    def registered_employee(self):
        return self._private_read(lambda payload: request.env['layi_crm_scope.native_registry_read'].inspect_employee(payload))

    @http.route('/layi/internal/odoo/workspace/registry', type='http', auth='public', methods=['POST'], csrf=False, save_session=False, readonly=True)
    def registered_registry(self):
        return self._private_read(lambda payload: request.env['layi_crm_scope.native_registry_read'].resolve_scope(payload))

    @http.route('/layi/internal/odoo/workspace/record-identity', type='http', auth='public', methods=['POST'], csrf=False, save_session=False, readonly=True)
    def registered_record_identity(self):
        from ..models.native_registry import bounded_scope
        payload = self._private_payload({'version', 'scope', 'record'})
        bounded_scope(payload)
        return self._private_response(request.env['layi_crm_scope.native_registry_read'].record_uid(payload, payload['record']))

    def _private_read(self, action):
        return self._private_response(action(self._private_payload()))

    def _private_response(self, value):
        from odoo.tools import config
        from ..models.native_registry import SIGNATURE_CONTEXT
        body = json.dumps(value, separators=(',', ':'), ensure_ascii=False)
        signature = hashlib.sha256(SIGNATURE_CONTEXT + config['layi_crm_scope.private_interaction_hs256_key'].encode() + body.encode()).hexdigest()
        response = request.make_json_response(json.loads(body), headers={'Cache-Control': 'no-store', 'Pragma': 'no-cache', 'Content-Type': 'application/json'})
        response.headers['X-Layi-Native-Registry-Signature'] = signature
        response.set_data(body.encode())
        return response

    def _private_payload(self, keys=None):
        from ..models.native_registry import MAX_BODY_BYTES, verify_private_body
        raw = request.httprequest.get_data(cache=True)
        if len(raw) > MAX_BODY_BYTES or request.httprequest.mimetype != 'application/json':
            raise BadRequest(_('A bounded native registry request is required.'))
        try:
            verify_private_body(raw, request.httprequest.headers.get('X-Layi-Native-Registry-Signature'))
            payload = json.loads(raw)
            if not isinstance(payload, dict) or (keys is not None and set(payload) != keys):
                raise AccessDenied(_('Invalid bounded native registry request.'))
            return payload
        except AccessDenied as error:
            raise Forbidden(_('Registered native lookup is unavailable.')) from error
        except (ValueError, TypeError, UnicodeDecodeError, json.JSONDecodeError) as error:
            raise UnprocessableEntity(_('Invalid bounded native registry request.')) from error

    @http.route('/layi/v1/crm/contacts/read', type='http', auth='layi_crm_service', methods=['POST'], csrf=False, save_session=False, readonly=False)
    def read_contacts(self):
        return self._invoke('crm.contacts.read')

    @http.route('/layi/v1/crm/opportunities/create', type='http', auth='layi_crm_service', methods=['POST'], csrf=False, save_session=False, readonly=False)
    def create_opportunity(self):
        return self._invoke('crm.opportunities.create')

    @http.route('/layi/v1/service/registry/operations', type='http', auth='layi_service_operation', methods=['POST'], csrf=False, save_session=False, readonly=False)
    def layi_service_operation(self):
        command, _raw = self._bounded_json()
        registry_ref, body_digest = request.layi_operation_authority
        return self._call(lambda: request.env['layi.crm.operations']._execute(
            command, command['command'], None, body_digest, registry_ref=registry_ref,
        ))

    @http.route('/layi/v1/registry/operations', type='http', auth='layi_crm_service', methods=['POST'], csrf=False, save_session=False, readonly=False)
    def registry_operation(self):
        command, raw = self._bounded_json()
        return self._call(lambda: request.env['layi.crm.operations']._execute(
            command, command['command'], request.httprequest.headers.get(BINDING_HEADER),
            hashlib.sha256(raw).hexdigest(),
        ))

    @http.route('/layi/v1/registry/operations/<string:command_id>', type='http', auth='layi_crm_service', methods=['GET'], csrf=False, save_session=False, readonly=True)
    def registry_receipt(self, command_id):
        from ..models.binding import uuid_string
        try:
            uuid_string(command_id, 'command_id')
        except ValidationError as error:
            raise UnprocessableEntity(_('Command ID must be a UUID4.')) from error
        if request.httprequest.get_data(cache=True):
            raise BadRequest(_('Receipt lookup does not accept a body.'))
        return self._call(lambda: request.env['layi.crm.operations']._get_receipt(request.httprequest.headers.get(BINDING_HEADER)))

    def _bounded_json(self):
        raw = request.httprequest.get_data(cache=True)
        if len(raw) > LIMIT or request.httprequest.mimetype != 'application/json':
            raise BadRequest(_('A bounded JSON command is required.'))
        try:
            command = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise BadRequest(_('Invalid bounded JSON.')) from error
        if not isinstance(command, dict):
            raise BadRequest(_('A JSON object command is required.'))
        try:
            operation = command.get('command')
            from odoo.addons.layi_service_operation_registry.registry import supported
            if not supported(operation):
                raise ValueError('unsupported operation')
        except ValueError as error:
            raise UnprocessableEntity(_('Only the two native CRM operations are accepted.')) from error
        return command, raw

    def _invoke(self, operation):
        command, raw = self._bounded_json()
        return self._call(lambda: request.env['layi.crm.operations']._execute(
            command, operation, request.httprequest.headers.get(BINDING_HEADER),
            hashlib.sha256(raw).hexdigest(),
        ))

    def _call(self, action):
        try:
            return request.make_json_response(action(), headers={'Cache-Control': 'no-store', 'Pragma': 'no-cache'})
        except ValidationError as error:
            raise UnprocessableEntity(str(error)) from error
        except MissingError as error:
            raise NotFound(_('No operation receipt for this binding.')) from error
        except (AccessDenied, AccessError) as error:
            raise Forbidden(_('Confined CRM access denied.')) from error

