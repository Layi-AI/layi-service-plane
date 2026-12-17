# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
"""Governed per-tenant record-event subscription registry (ADR-026 D2, Task 48 S0).

The attach model is **per-subscription**, never a global toggle and never "all
events in an app". One row binds
``(company_uuid, source_module, model_name, trigger, change_scope)`` to
``(binding_id, target_worker_ref, project_ref?, authority_ref, registry_revision,
active)``. Default is *nothing subscribed*: ``base.automation`` / ``ir.actions.server``
(Community) raises a change; a matching registry row is the **only** thing that
authorizes emitting a ``record.changed``. No row ⇒ no event.

This slice ships the registry, the resolution/readback surface and the raise hook
only. It never emits an event (that is S1) and never widens the closed event enum.
Every resolution path re-applies the B3 tenant fence (``enforce_company``); a row
whose ``company_uuid`` is not the active installation company is refused, and a row
whose ``source_module`` is absent/uninstalled is fail-closed ``unsupported``, never
a silent no-op (§7 CE/EE, §8 ACL fence).
"""
from odoo import _, api, fields, models
from odoo.exceptions import AccessDenied

from .contracts import digest
from .threads import installation_company_uuid

# Mirrors ``odoo.addons.base_automation.models.base_automation`` trigger values
# that raise a *record* change. ``on_time*`` (cron) and ``on_webhook`` are not a
# synchronous record-write change and are therefore not subscribable here.
RECORD_TRIGGERS = (
    'on_create', 'on_create_or_write', 'on_write',
    'on_stage_set', 'on_state_set', 'on_priority_set',
    'on_tag_set', 'on_user_set', 'on_archive', 'on_unarchive',
)

# A change_scope is a bounded, declarative descriptor. No callable, no SQL, no
# free-form domain outside the allowlisted keys.
CHANGE_SCOPE_SCHEMA = {'kind', 'fields', 'oldValue', 'newValue', 'matterKey', 'description'}
CHANGE_SCOPE_KINDS = ('any', 'fields', 'transition')

CURRENT_INSTALLATION = object()


class LayiNativeRecordSubscription(models.Model):
    _name = 'layi.native.record.subscription'
    _description = 'Governed per-tenant record-event subscription; the only authority to raise record.changed'
    _order = 'company_uuid, source_module, model_name, id'
    _scope_unique = models.Constraint(
        'UNIQUE(company_uuid, source_module, model_name, trigger, change_scope_digest)',
        'One registry row per (company, module, model, trigger, change scope).',
    )
    _revision_check = models.Constraint(
        'CHECK(registry_revision > 0)', 'Every subscription carries a positive registry revision.')
    _trigger_check = models.Constraint(
        "CHECK(trigger IN ('on_create','on_create_or_write','on_write','on_stage_set','on_state_set',"
        "'on_priority_set','on_tag_set','on_user_set','on_archive','on_unarchive'))",
        'Only base.automation record-change triggers are subscribable.',
    )

    company_uuid = fields.Char(required=True, index=True, readonly=True)
    source_module = fields.Char(required=True, index=True, readonly=True)
    model_name = fields.Char(required=True, index=True, readonly=True)
    model_id = fields.Many2one('ir.model', string='Model', ondelete='cascade', index=True,
        compute='_compute_model_id', store=True, compute_sudo=True)
    trigger = fields.Selection([(value, value) for value in RECORD_TRIGGERS], required=True, readonly=True)
    change_scope = fields.Json(required=True, readonly=True)
    change_scope_digest = fields.Char(required=True, readonly=True, index=True)
    binding_id = fields.Many2one('layi.native.binding', required=True, readonly=True, ondelete='restrict')
    target_worker_ref = fields.Char(required=True, readonly=True)
    project_ref = fields.Char(readonly=True)
    authority_ref = fields.Char(required=True, readonly=True)
    registry_revision = fields.Integer(required=True, default=1, readonly=True)
    active = fields.Boolean(required=True, default=False, readonly=True)
    provisioned_by = fields.Char(readonly=True)
    installation_scoped = fields.Boolean(
        compute='_compute_installation_scoped', store=True, readonly=True, compute_sudo=True,
        help='True only when this row is scoped to the active contract installation company.')

    @api.depends('company_uuid')
    def _compute_installation_scoped(self):
        company_uuid = installation_company_uuid(self.env)
        for row in self:
            row.installation_scoped = bool(company_uuid) and row.company_uuid == company_uuid

    @api.depends('model_name')
    def _compute_model_id(self):
        models_by_name = {record.model: record.id for record in self.env['ir.model'].search(
            [('model', 'in', self.mapped('model_name'))], limit=len(self))}
        for row in self:
            row.model_id = models_by_name.get(row.model_name, False)

    @api.model_create_multi
    def create(self, values_list):
        for values in values_list:
            self._validate_provisioning(values)
        values_list = [self._canonicalize(values) for values in values_list]
        rows = super().create(values_list)
        rows._assert_unique_scope()
        return rows

    def write(self, values):
        if values.keys() & {'company_uuid', 'source_module', 'binding_id', 'target_worker_ref', 'authority_ref'}:
            raise AccessDenied(_('A subscription cannot be rebound to another company, module, binding, worker or authority.'))
        allowed = {'change_scope', 'project_ref', 'registry_revision', 'active', 'trigger'}
        if values.keys() - allowed:
            raise AccessDenied(_('Only the governed declarative subscription fields may change.'))
        for row in self:
            self._validate_company(row.company_uuid)
            if 'registry_revision' in values and (type(values['registry_revision']) is not int
                    or values['registry_revision'] <= row.registry_revision):
                raise AccessDenied(_('A registry revision strictly advances; it never rewinds.'))
        writes = dict(values)
        if 'change_scope' in writes:
            writes['change_scope_digest'] = self._scope_digest(writes['change_scope'])
            writes['change_scope'] = self._validated_scope(writes['change_scope'])
        return super().write(writes)

    def unlink(self):
        raise AccessDenied(_('Registry rows are retired with active=false and a new revision; they are never hard-deleted.'))

    @api.model
    def _validate_provisioning(self, values):
        required = {'company_uuid', 'source_module', 'model_name', 'trigger', 'change_scope',
                    'binding_id', 'target_worker_ref', 'authority_ref'}
        if not isinstance(values, dict) or not required <= set(values):
            raise AccessDenied(_('A subscription requires company, module, model, trigger, scope, binding, worker and authority.'))
        self._validate_company(values['company_uuid'])
        if values['trigger'] not in RECORD_TRIGGERS:
            raise AccessDenied(_('Only base.automation record-change triggers are subscribable.'))
        for field in ('source_module', 'model_name', 'target_worker_ref', 'authority_ref'):
            if not isinstance(values[field], str) or not values[field].strip():
                raise AccessDenied(_('Subscription identifiers must be bounded non-empty strings.'))
        binding = self.env['layi.native.binding'].browse(values['binding_id']).exists()
        if len(binding) != 1 or not binding.active:
            raise AccessDenied(_('A subscription must bind one existing active native binding.'))
        self.env['layi.native.thread'].enforce_company(binding)

    @api.model
    def _validate_company(self, company_uuid):
        # Never trust a request-supplied company: compare against the single
        # active contract installation (fail closed on mismatch).
        if not isinstance(company_uuid, str):
            raise AccessDenied(_('The subscription company identity is required.'))
        if company_uuid != installation_company_uuid(self.env):
            raise AccessDenied(_('A subscription row must be scoped to the active native installation company.'))

    @api.model
    def _validated_scope(self, scope):
        if not isinstance(scope, dict) or set(scope) - CHANGE_SCOPE_SCHEMA or 'kind' not in scope:
            raise AccessDenied(_('A change scope is a bounded descriptor with a kind and optional fields/transition.'))
        kind = scope['kind']
        if kind not in CHANGE_SCOPE_KINDS:
            raise AccessDenied(_('A change scope kind must be any, fields or transition.'))
        fields_changed = scope.get('fields')
        if fields_changed is not None and (not isinstance(fields_changed, list)
                or not all(isinstance(name, str) and name.strip() for name in fields_changed)):
            raise AccessDenied(_('Change-scope fields must be a list of bounded field names.'))
        return {
            'kind': kind,
            'fields': sorted(set(fields_changed)) if fields_changed else [],
            'oldValue': scope.get('oldValue'),
            'newValue': scope.get('newValue'),
            'matterKey': scope.get('matterKey') or None,
            'description': scope.get('description') or None,
        }

    @api.model
    def _scope_digest(self, scope):
        return digest(self._validated_scope(scope))

    @api.model
    def _canonicalize(self, values):
        scope = self._validated_scope(values['change_scope'])
        row = {key: value for key, value in values.items() if key != 'change_scope'}
        row['change_scope'] = scope
        row['change_scope_digest'] = digest(scope)
        row['registry_revision'] = values.get('registry_revision') or 1
        row['active'] = bool(values.get('active', False))
        return row

    def _assert_unique_scope(self):
        for row in self:
            clash = self.search_count([
                ('id', '!=', row.id), ('company_uuid', '=', row.company_uuid),
                ('source_module', '=', row.source_module), ('model_name', '=', row.model_name),
                ('trigger', '=', row.trigger), ('change_scope_digest', '=', row.change_scope_digest),
            ])
            if clash:
                raise AccessDenied(_('One registry row per (company, module, model, trigger, change scope).'))

    def _module_installed(self):
        self.ensure_one()
        if self.source_module in {'base', 'mail'}:
            return True
        return bool(self.env['ir.module.module'].sudo().search_count(
            [('name', '=', self.source_module), ('state', '=', 'installed')]))

    def _scope_matches(self, fields_changed, transition=None):
        self.ensure_one()
        scope = self.change_scope or {}
        kind = scope.get('kind')
        if kind == 'any':
            return True
        if kind == 'fields':
            allowed = set(scope.get('fields') or [])
            changed = set(fields_changed or [])
            return bool(allowed & changed) if allowed else bool(changed)
        if kind == 'transition':
            if not transition:
                return False
            wanted = (scope.get('oldValue'), scope.get('newValue'))
            if wanted == (None, None):
                return True
            actual = (transition.get('oldValue'), transition.get('newValue'))
            return (wanted[0] is None or wanted[0] == actual[0]) and (
                wanted[1] is None or wanted[1] == actual[1])
        return False

    @api.model
    def resolve(self, model_name, trigger, *, fields_changed=None, transition=None):
        """Resolve a raised change to exactly one bounded subscription, or refuse.

        Subjects the raise to the active installation company and the B3 fence,
        then returns the ``(binding, worker, project?, authority)`` mapping S1
        (producer) and S3 (authority binding) consume. Raises ``AccessDenied``
        when there is no authorizing row (fail closed — the default is
        nothing-subscribed), when a row is foreign-company, or when a row's
        module is absent/uninstalled (``unsupported``).
        """
        company_uuid = installation_company_uuid(self.env)
        rows = self.sudo().search([
            ('company_uuid', '=', company_uuid), ('model_name', '=', model_name),
            ('trigger', '=', trigger), ('active', '=', True),
        ], order='registry_revision desc, id desc')
        matched = self.browse()
        for row in rows:
            if row._scope_matches(fields_changed, transition):
                matched |= row
        if not matched:
            raise AccessDenied(_('No active record-event subscription authorizes this change.'))
        row = matched[0]
        try:
            self.env['layi.native.thread'].enforce_company(row.binding_id)
        except AccessDenied as error:
            raise AccessDenied(_('The subscription binding belongs to a different native company.')) from error
        if not row._module_installed():
            raise AccessDenied(_('unsupported: the subscription source module is not installed and governed.'))
        return row._manifest()

    @api.model
    def is_subscribed(self, model_name, trigger, **scope):
        """Boolean predicate for the producer hook: no row ⇒ no event (default)."""
        try:
            self.resolve(model_name, trigger, **scope)
        except AccessDenied:
            return False
        return True

    def _manifest(self):
        self.ensure_one()
        return {
            'subscriptionId': self.id,
            'companyId': self.company_uuid,
            'sourceApp': self.source_module,
            'sourceModel': self.model_name,
            'trigger': self.trigger,
            'changeScope': self.change_scope,
            'changeScopeDigest': self.change_scope_digest,
            'bindingId': self.binding_id.id,
            'threadId': self.binding_id.thread_id,
            'recordRef': f'odoo://{self.binding_id.record_model}/{self.binding_id.record_id}',
            'targetWorkerRef': self.target_worker_ref,
            'projectRef': self.project_ref or None,
            'authorityRef': self.authority_ref,
            'registryRevision': self.registry_revision,
            'active': self.active,
        }

    @api.model
    def _registry_manifest(self, model_name=None):
        """Readback for S1 (producer) / S3 (authority binding): active rows for
        the active installation company, each expanded to its resolve mapping."""
        company_uuid = installation_company_uuid(self.env)
        domain = [('company_uuid', '=', company_uuid), ('active', '=', True)]
        if model_name:
            domain.append(('model_name', '=', model_name))
        return {
            'companyId': company_uuid,
            'revision': max(self.sudo().search(domain).mapped('registry_revision'), default=0),
            'subscriptions': [row._manifest() for row in self.sudo().search(domain, order='id')],
        }

    @api.model
    def raise_change(self, model_name, trigger, *, fields_changed=None, transition=None, record_ref=None):
        """Producer raise hook (S0 surface; emission is S1).

        Returns the resolved manifest when a row authorizes the change, or
        ``None`` when nothing is subscribed. This is the single seam through
        which a ``base.automation``/``ir.actions.server`` change is admitted.
        It never emits an event here.
        """
        resolved = self.resolve(model_name, trigger, fields_changed=fields_changed, transition=transition)
        return resolved
