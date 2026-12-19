# SPDX-License-Identifier: LGPL-3.0-or-later
"""Finite templates and bounded named operations, no generic model dispatch."""
import json
from odoo import _, http
from odoo.exceptions import AccessDenied, AccessError, UserError, ValidationError
from odoo.http import request
from odoo.tools import config
from werkzeug.exceptions import BadRequest, Forbidden, NotFound, UnprocessableEntity

LIMIT = 32768
OPERATIONS = {
    'marketing.campaigns.read', 'marketing.mailings.read', 'marketing.contacts.read',
    'marketing.leads.read', 'marketing.mailings.draft.create',
    'marketing.mailings.draft.prepare_from_source',
}

class LayiMarketingWorkspaceController(http.Controller):
    @http.route('/layi/marketing', type='http', auth='user', methods=['GET'], csrf=True, readonly=True)
    def workspace(self, page='campaigns', day=None, record=None):
        scope = self._scope()
        identity = self._identity(scope)
        if page == 'overview':
            if not request.session.context.get('layi_native_mapping_id'):
                raise Forbidden(_('Launch Marketing from the current workspace.'))
            if (set(request.httprequest.args) - {'page', 'day', 'record'} or day is not None and record is not None
                    or record is not None and (len(record) > 10 or not record.isascii() or not record.isdecimal())):
                raise NotFound()
            body = {'record': int(record)} if record is not None else {'day': day} if day is not None else {}
            overview = self._invoke('marketing.overview.read', body)['records']
            if record is not None and not overview['record']:
                raise NotFound()
            return request.render('layi_marketing_workspace.overview', {
                'workspace': identity, 'overview': overview, 'day': day,
                'activity': self._activity_view(scope, 'mailings', int(record)) if record else None,
            }, headers={'Cache-Control': 'no-store, private'})
        if page == 'campaigns':
            return request.render(
                'layi_marketing_workspace.workspace',
                {'workspace': identity, 'campaigns': self._invoke('marketing.campaigns.read', {})['records']['items']},
                headers={'Cache-Control': 'no-store'},
            )
        operations = {
            'mailings': ('marketing.mailings.read', ['Subject', 'Campaign', 'Status', 'Scheduled for', 'Responded']),
            'contacts': ('marketing.contacts.read', ['Name', 'Email']),
            'leads': ('marketing.leads.read', ['Name', 'Contact', 'Email', 'Stage', 'Type']),
        }
        if page not in operations:
            raise NotFound(_('No such Marketing page.'))
        operation, columns = operations[page]
        items = self._invoke(operation, {'limit': 50, 'offset': 0})['records']['items']
        def values(item):
            return {
                'id': item['id'], 'Subject': item.get('subject'), 'Campaign': (item.get('campaign') or {}).get('name',''),
                'Status': item.get('source_state'), 'Scheduled for': (item.get('schedule') or {}).get('date') or 'Not scheduled',
                'Responded': (item.get('outcome') or {}).get('delivered'),
                'Name': item.get('name'), 'Email': item.get('email'), 'Contact': item.get('contact_name'),
                'Stage': item.get('stage'), 'Type': item.get('source_state'),
            }
        return request.render(
            'layi_marketing_workspace.collection',
            {'workspace': identity, 'title': page.title(), 'columns': columns,
             'rows': [values(item) for item in items], 'prev_url': None, 'next_url': None, 'page_number': 1},
            headers={'Cache-Control': 'no-store'},
        )

    @http.route('/layi/marketing/campaigns/<int:campaign_id>', type='http', auth='user', methods=['GET'], csrf=True, readonly=True)
    def campaign(self, campaign_id, created=None):
        if campaign_id < 1:
            raise NotFound()
        scope = self._scope()
        result = self._invoke('marketing.campaigns.read', {'id': campaign_id})['records']['items']
        if not result:
            raise NotFound(_('Campaign not found in the current workspace.'))
        mailings = self._invoke('marketing.mailings.read', {'campaign_id': campaign_id, 'limit': 50, 'offset': 0})['records']
        return request.render('layi_marketing_workspace.campaign', {
            'workspace': self._identity(scope), 'campaign': result[0], 'mailings': mailings,
            'activity': self._activity_view(scope, 'campaigns', campaign_id),
        }, headers={'Cache-Control': 'no-store'})

    @http.route('/layi/marketing/mailings/<int:mailing_id>', type='http', auth='user', methods=['GET'], readonly=True)
    def mailing(self, mailing_id):
        if not request.session.context.get('layi_native_mapping_id'):
            raise Forbidden(_('Launch Marketing from the current workspace.'))
        scope = self._scope()
        try:
            mailing = request.env['mailing.mailing'].with_context(layi_marketing_company_id=scope.company_id.id).search([
                ('id', '=', mailing_id), ('mailing_type', '=', 'mail'), ('is_template', '=', False),
            ], limit=1)
            if not mailing or (mailing.campaign_id and mailing.campaign_id.layi_company_id != scope.company_id):
                raise NotFound()
            detail = {'subject': mailing.subject, 'source_state': mailing.state, 'preview': mailing.preview,
                      'campaign': {'id': mailing.campaign_id.id, 'name': mailing.campaign_id.title} if mailing.campaign_id else None}
        except (AccessDenied, AccessError) as error:
            raise NotFound() from error
        return request.render('layi_marketing_workspace.mailing', {
            'workspace': self._identity(scope), 'mailing': detail,
            'activity': self._activity_view(scope, 'mailings', mailing_id),
        }, headers={'Cache-Control': 'no-store, private'})

    def _activity_view(self, scope, kind, record_id):
        # Legacy summary access never confers permission to read native chatter.
        if not request.session.context.get('layi_native_mapping_id'):
            return None
        try:
            return request.env['layi.marketing.operations']._activity(scope, kind, record_id)
        except (AccessDenied, AccessError):
            return None

    @http.route('/layi/marketing/<any(campaigns,mailings):kind>/<int:record_id>/activity',
                type='http', auth='user', methods=['POST'], csrf=True, readonly=False)
    def post_activity(self, kind, record_id, **fields):
        if not request.session.context.get('layi_native_mapping_id'):
            raise Forbidden(_('Launch Marketing from the current workspace.'))
        form = request.httprequest.form
        if (request.httprequest.args or request.httprequest.mimetype != 'application/x-www-form-urlencoded'
                or set(form) != {'csrf_token', 'intent', 'body', 'revision'}
                or any(len(form.getlist(key)) != 1 for key in form)):
            raise BadRequest(_('Submit a single record request.'))
        try:
            scope = self._scope('operate')
            # Only the native postcommit observer may publish to registered transport.
            request.env['layi.marketing.operations'].with_context(layi_native_real_commit=True)._activity(
                scope, kind, record_id, fields,
            )
        except (AccessDenied, AccessError) as error:
            raise Forbidden(_('Record interaction is unavailable.')) from error
        except UserError as error:
            raise UnprocessableEntity(str(error)) from error
        return request.redirect(f'/layi/marketing/{kind}/{record_id}#activity', code=303)

    @http.route('/layi/marketing/mailings/draft', type='http', auth='user', methods=['POST'], csrf=True, readonly=False)
    def create_draft(self, **fields):
        self._scope('operate')
        if type(fields.get('campaign_id')) is not str or not fields['campaign_id'].isdigit():
            raise BadRequest(_('A campaign is required.'))
        result = self._invoke('marketing.mailings.draft.create', {
            'subject': fields.get('subject'), 'preview': fields.get('preview'),
            'body_text': fields.get('body_text'), 'campaign_id': int(fields['campaign_id']),
        })
        return request.redirect('/layi/marketing/campaigns/%s?created=%s' % (result['records']['campaign']['id'], result['records']['id']), code=303)

    @http.route('/layi/v1/marketing/operations', type='json2', auth='user', methods=['POST'], readonly=False)
    def native_operation(self, **envelope):
        if request.httprequest.mimetype != 'application/json' or len(request.httprequest.get_data(cache=True)) > LIMIT:
            raise BadRequest(_('A bounded JSON Marketing operation is required.'))
        try:
            if set(envelope) != {'operation', 'body'}:
                raise ValueError('exact operation')
            operation = envelope['operation']
            if operation not in OPERATIONS:
                raise ValueError('unsupported operation')
            body = envelope['body']
            if not isinstance(body, dict):
                raise ValueError('object body')
        except (ValueError, UnicodeError) as error:
            raise UnprocessableEntity(_('Invalid finite Marketing operation.')) from error
        operating = operation in {'marketing.mailings.draft.create', 'marketing.mailings.draft.prepare_from_source'}
        self._scope('operate' if operating else 'browse')
        result = self._invoke(operation, body)
        return request.make_json_response(result, headers={'Cache-Control': 'no-store'})

    def _scope(self, purpose='browse'):
        database_ref = config.get('layi_marketing_workspace.native_database_ref')
        if not database_ref or request.env.su or not request.env.user.active or request.env.user.share:
            raise AccessDenied(_('A current mapped native Marketing operator is required.'))
        mapping = request.env['layi.workspace.mapping'].sudo().search([
            ('native_user_id', '=', request.env.uid),
            ('native_database_ref', '=', database_ref),
            ('service_key', '=', 'marketing'), ('active', '=', True),
        ], limit=2)
        if (len(mapping) != 1 or bool(mapping.customer_project_id)
                or request.env.company != mapping.company_id or request.env.companies != mapping.company_id):
            raise AccessDenied(_('Only one exact direct-company native identity is accepted.'))
        mapping.sudo(False).with_user(request.env.user)._validate_grants('marketing', purpose)
        if not request.env.user.has_group('layi_marketing_workspace.group_layi_marketing_operator'):
            raise AccessDenied(_('The curated Marketing role is missing.'))
        # Existing exact current nonadmin hierarchy and brand company must still pass.
        # The native mapped-user proof is checked before any curated service operation.
        if request.session.context.get('layi_native_mapping_id'):
            current = request.env['layi.workspace.browser.session'].verify_current_person()
            if current != mapping or current.service_key != 'marketing':
                raise AccessDenied(_('The current service is not Marketing.'))
        return mapping

    def _identity(self, mapping):
        brand = request.env['layi.workspace.brand'].public()
        return {
            'workbench': mapping._workbench_shell(),
            'desk': mapping._workbench_context() if request.httprequest.args.get('page') == 'overview' else None,
            'display_name': brand['display_name'],
            'page_title': f"{brand['display_name']} — Marketing",
            'company_name': mapping.company_id.name,
            'support_message': brand['support_message'],
        }

    def _invoke(self, operation, body):
        if operation not in OPERATIONS and not (
            operation == 'marketing.overview.read' and request.session.context.get('layi_native_mapping_id')
        ):
            raise Forbidden(_('Unavailable finite Marketing operation.'))
        try:
            return request.env['layi.marketing.operations'].with_context(
                layi_marketing_database_ref=config.get('layi_marketing_workspace.native_database_ref'),
            )._execute_browser(operation, body)
        except (UserError, ValidationError) as error:
            raise UnprocessableEntity(str(error)) from error
        except (AccessDenied, AccessError) as error:
            raise Forbidden(_('This action is outside the current Marketing workspace authority.')) from error
