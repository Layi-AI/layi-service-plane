# SPDX-License-Identifier: LGPL-3.0-or-later
from odoo import http
from odoo.exceptions import AccessDenied, UserError
from odoo.http import request
from odoo.addons.layi_workspace_auth import authority, relay


def _command(form, widgets):
    action = form.get('action')
    if action == 'roster' and set(form) == {'action'}:
        return form
    if action == 'progress' and set(form) == {'action', 'taskId'} and relay._uuid(form['taskId']):
        return form
    if (action != 'ask' or set(form) != {'action', 'widget', 'goalId', 'workerId', 'question', 'requestId'}
            or not all(relay._uuid(form[key]) for key in ('workerId', 'goalId', 'requestId'))
            or form['widget'] not in widgets and form['widget'] != 'layout'
            or not 1 <= len(form['question'].strip()) <= 2000):
        raise ValueError
    return {**form, 'widgets': list(widgets)}


class WorkbenchManager(http.Controller):
    @http.route('/layi/workbench/manager', type='http', auth='user', methods=['POST'],
                csrf=True, readonly=True, max_content_length=16384)
    def manager(self, **params):
        headers = [('Cache-Control', 'private, no-store')]
        incoming = request.httprequest
        try:
            if (incoming.args or incoming.files or incoming.mimetype != 'application/x-www-form-urlencoded'
                    or any(len(values) != 1 for _, values in incoming.form.lists())):
                raise ValueError
            mapping = request.env['layi.workspace.browser.session'].verify_current_person()
            selection = mapping._workbench_selection()
            form = incoming.form.to_dict()
            form.pop('csrf_token', None)
            if mapping.customer_project_id or form.pop('binding', None) != selection['bindingId']:
                raise AccessDenied()
            command = _command(form, mapping._workbench_widgets())
            result = authority.workbench_manager(selection, command)
            return request.make_json_response(result, headers=headers)
        except (AccessDenied, UserError):
            return request.make_json_response({'error': 'manager_unavailable'}, status=403, headers=headers)
        except (KeyError, TypeError, ValueError):
            return request.make_json_response({'error': 'invalid_request'}, status=400, headers=headers)
