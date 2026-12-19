# SPDX-License-Identifier: LGPL-3.0-or-later
import json
import re

from psycopg2.errors import SerializationFailure, UniqueViolation

from odoo import fields, http, models
from odoo.exceptions import AccessDenied, LockError, UserError
from odoo.http import request
from odoo.addons.layi_workspace_auth import relay


class LayoutConflict(Exception):
    pass


def _revision(value):
    if not re.fullmatch(r'0|[1-9][0-9]{0,9}', value):
        raise ValueError
    return int(value)


def _validate_widgets(widgets, approved):
    if (not isinstance(widgets, list) or not widgets or len(widgets) > len(approved)
            or any(not isinstance(key, str) or key not in approved for key in widgets)
            or len(set(widgets)) != len(widgets)):
        raise ValueError


class WorkbenchLayout(models.Model):
    """Internal storage only. No ACL; only the verified controller elevates."""
    _name = 'layi.workbench.layout'
    _description = 'Direct workbench layout revisions'
    _rec_name = 'owner'
    _scope_unique = models.Constraint(
        'UNIQUE(company_id, company_uuid, native_database_ref, application_id, service_key, binding, owner)',
        'A workbench scope has only one current layout.',
    )

    company_id = fields.Many2one('res.company', required=True, ondelete='cascade')
    company_uuid = fields.Char(required=True)
    native_database_ref = fields.Char(required=True)
    application_id = fields.Char(required=True)
    service_key = fields.Char(required=True)
    binding = fields.Char(required=True)
    owner = fields.Char(required=True)  # team or personal:<Paperclip actor>
    revision = fields.Integer(required=True)
    widgets = fields.Json()
    history = fields.Json()

    def _state(self, scope, actor):
        owners = {'team': 'team', 'personal:' + actor: 'personal'}
        result = {key: {'revision': 0, 'widgets': None, 'history': []} for key in owners.values()}
        domain = [(key, '=', value) for key, value in scope.items()]
        for row in self.search(domain + [('owner', 'in', list(owners))]):
            result[owners[row.owner]] = {
                'revision': row.revision, 'widgets': row.widgets or None, 'history': row.history or [],
            }
        return result

    def _change(self, scope, actor, can_publish, approved, form):
        action = form.get('action')
        extra = {'save': {'widgets'}, 'reset': set(), 'restore': {'restore_revision'}}
        if (action not in extra or form.get('scope') not in ('personal', 'team')
                or set(form) != {'binding', 'scope', 'action', 'revision'} | extra[action]):
            raise ValueError
        if form['binding'] != scope['binding']:
            raise LayoutConflict
        team = form['scope'] == 'team'
        if team and not can_publish:
            raise AccessDenied()
        revision = _revision(form['revision'])
        key = dict(scope, owner='team' if team else 'personal:' + actor)
        row = self.search([(field, '=', value) for field, value in key.items()])
        # Serialize updates. The unique constraint arbitrates concurrent first saves.
        if row:
            row.lock_for_update()
        if revision != (row.revision if row else 0) or revision >= 2147483647:
            raise LayoutConflict
        history = (row.history or []) if row else []
        widgets = None
        if action == 'save':
            widgets = json.loads(form['widgets'])
            _validate_widgets(widgets, approved)
        elif action == 'restore':
            target = _revision(form['restore_revision'])
            snapshot = next((item for item in history if item['revision'] == target), None)
            if snapshot is None:
                raise LayoutConflict
            widgets = snapshot['widgets']
            if widgets is not None:
                _validate_widgets(widgets, approved)
        if row:
            history = [{'revision': revision, 'widgets': row.widgets or None}, *history[:9]]
        values = {'revision': revision + 1, 'widgets': widgets, 'history': history}
        if row:
            row.write(values)
        else:
            self.create(key | values)


class WorkbenchLayoutController(http.Controller):
    @http.route('/layi/workbench/layout', type='http', auth='user', methods=['GET', 'POST'],
                csrf=True, readonly=False, max_content_length=16384)
    def layout(self, **params):
        headers = [('Cache-Control', 'private, no-store')]
        incoming = request.httprequest
        try:
            with request.env.cr.savepoint():
                mapping = request.env['layi.workspace.browser.session'].verify_current_person()
                binding = request.session.context.get('layi_binding_id')
                if (not mapping.active or mapping.customer_project_id
                        or not relay._string(mapping.actor_user_id)
                        or not relay._uuid(mapping.company_id.layi_company_uuid)
                        or not relay._uuid(mapping.application_id) or not relay._uuid(mapping.native_database_ref)
                        or binding != relay.service_binding_id(mapping.service_key)):
                    raise AccessDenied()
                if (incoming.args or incoming.files or any(len(v) != 1 for _, v in incoming.form.lists())
                        or (incoming.method != 'POST' and incoming.form)):
                    raise ValueError
                scope = dict(company_id=mapping.company_id.id, company_uuid=mapping.company_id.layi_company_uuid,
                             native_database_ref=mapping.native_database_ref, application_id=mapping.application_id,
                             service_key=mapping.service_key, binding=binding)
                desk = mapping._workbench_context()
                can_publish = isinstance(desk, dict) and desk.get('canPublish') is True
                layouts = request.env['layi.workbench.layout'].sudo()
                if incoming.method == 'POST':
                    form = incoming.form.to_dict()
                    form.pop('csrf_token', None)  # already checked by Odoo's HTTP dispatcher
                    layouts._change(scope, mapping.actor_user_id, can_publish, mapping._workbench_widgets(), form)
                state = layouts._state(scope, mapping.actor_user_id)
                state.update(binding=binding, service=mapping.service_key, canPublish=can_publish)
        except (LayoutConflict, LockError, UniqueViolation, SerializationFailure):
            return request.make_json_response({'error': 'layout_conflict'}, status=409, headers=headers)
        except UserError:
            return request.make_json_response({'error': 'layout_denied'}, status=403, headers=headers)
        except (ValueError, TypeError, KeyError, RecursionError):
            return request.make_json_response({'error': 'invalid_layout'}, status=400, headers=headers)
        return request.make_json_response(state, headers=headers)
