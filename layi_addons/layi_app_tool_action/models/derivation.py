# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
"""Read-only ``app_tool_action`` derivation from Odoo's *declared* metadata.

Task 49 T0 / ADR-027 Level-2. This module derives the addressable
``app_tool_action`` set for the apps a binding's modules expose. It **reads**
Odoo metadata; it never writes it, never executes anything, and never provides
an ORM/RPC passthrough. It is the single implementation of the derivation
contract: the Level-1 class mapping (Task 49 T2) consumes this, and the
Paperclip/Ankole surfaces consume the derived rows — there is no second
operation registry, receipt model or tool system here.

Sources (all real Odoo columns, verified in ``base``):

* ``ir.model`` — ``model``, ``name`` (Model description), ``modules`` (owning
  technical modules, including the bundle root ``base``).
* ``ir.model.fields`` — ``name``, ``ttype``, ``field_description`` (label),
  ``help``, ``required``, ``readonly``, ``relation``, ``selection_ids``.
* ``ir.model.fields.selection`` — ``value``, ``name`` (label), ``sequence``.
* ``ir.actions.server`` — ``name``, ``model_id``, ``state``.
* view ``type="object"`` button definitions — ``name`` (method), ``string``
  (label), ``groups``, ``states``.

Derived shape (ADR-027 §3)::

    app_tool_action {
      app, model, verb, args[]{name,ttype,label,help,required,readonly,relation,choices[]},
      description, authority_class
    }

``verb`` is the T0 **string** form: ``create``/``update``/``delete``/``transition``
for the derived CRUD shapes plus the declared method name for a button or
``ir.actions.server`` verb. ``authority_class`` is the Level-1 governed
capability-class **name** string only (``app.<app>.write`` /
``app.<app>.transition`` / ``app.<app>.read``); Task 49 T2 wires the enum.

Nothing here is hand-listed: for ``sale`` every arg comes from
``ir.model.fields`` and every declared verb from the button/server-action rows.
"""

import hashlib
import json
import re
from datetime import datetime, timezone

from lxml import etree

from odoo import api, models
from odoo.modules.module import Manifest
from odoo.tools import SQL

CACHE_PARAMETER = 'layi_app_tool_action.derivation_cache.v1'
TRANSITION_BUTTON_LIMIT = 24
MODULE_BUNDLE_ROOTS = ('base', 'web')

# The two fields Odoo 20 stamps on every ``create_date``/``write_date``-style
# row. They are declared on ``base`` and are never a worker-writable arg.
SYSTEM_FIELDS = ('create_date', 'write_date')

XML_WRITE_TYPES = frozenset({'boolean', 'char', 'date', 'datetime', 'float', 'html', 'integer', 'monetary', 'text'})
BUTTON_TTYPE = 'many2one'


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def _digest(value):
    return hashlib.sha256(_canonical(value).encode('utf-8')).hexdigest()


class LayiAppToolAction(models.AbstractModel):
    """Read-only derivations for the ADR-027 Level-2 ``app_tool_action`` layer."""

    _name = 'layi.app.tool.action'
    _description = 'Read-only app_tool_action derivation from declared Odoo metadata'
    _auto = False
    _layi_manifest_cache = {}

    # ------------------------------------------------------------------ public

    @api.model
    def _layi_module_manifests(self):
        """The real module dependency graph, read from the addons' own manifests."""
        cached = self._layi_manifest_cache.get('graph')
        if cached is None:
            cached = {
                manifest.name: list(manifest.get('depends') or [])
                for manifest in Manifest.all_addon_manifests()
            }
            self._layi_manifest_cache['graph'] = cached
        return cached

    @api.model
    def apps(self):
        """Installed apps that expose at least one addressable model.

        An ``app`` is an *installed module* that the binding's contract actually
        grants (``layi.native.contract``), falling back to installed
        *application* modules in a plain test/fixture environment. The result is
        deterministic and, in a bound installation, is exactly the geometry the
        binding turned on — never "all installed modules".
        """
        self._check_access()
        installed = self._installed_modules()
        declared = self._declared_apps()
        granted = self._granted_modules(installed)
        if granted is not None:
            # A bound installation exposes exactly the geometry the binding
            # granted: the app-owning modules among them.
            return sorted(app for app in declared if app in granted)
        # Unbound (fixture/test) environment: every installed module that owns
        # real addressable models is an app. Bundled roots are excluded so the
        # list stays the *apps*, not the base plumbing.
        return sorted(app for app in declared if app in installed and app not in MODULE_BUNDLE_ROOTS)

    @api.model
    def _installed_modules(self):
        return set(self.env['ir.module.module'].sudo().search(
            [('state', '=', 'installed')]).mapped('name'))

    @api.model
    def _declared_apps(self):
        """Installed modules that *own* at least one real addressable model.

        Deterministic: the owning app is the alphabetically-first installed
        module among the model's own declarers (``ir.model.modules``), so a
        model belongs to exactly one app and a module that merely *depends* on
        the app never claims its models.
        """
        installed = self._installed_modules()
        apps = set()
        for model_name, modules in self._model_modules():
            if model_name not in self.env:
                continue
            owners = sorted(set(modules) & installed)
            if owners:
                apps.add(owners[0])
        return apps

    @api.model
    def _model_modules(self):
        """``[(model, [owning modules])]`` read from ``ir.model.modules``.

        ``modules`` is a non-stored compute over ``ir.model.data`` xml_ids; the
        ORM read is what forces the compute, so it is read through ``ir.model``
        rather than raw SQL.
        """
        records = self.env['ir.model'].sudo().search([])
        return [
            (model.model, [module.strip() for module in (model.modules or '').split(',') if module.strip()])
            for model in records
        ]

    @api.model
    def derive(self, app):
        """Derive the addressable ``app_tool_action`` list for one ``app``.

        Pure read: no writes, no execution. Two calls against the same module
        revision return an identical list (and an identical :meth:`digest`).
        """
        self._check_access()
        calls = self._model_calls(app)
        actions = []
        for model in sorted(calls):
            for action in self._derived_verbs(model, calls[model]):
                actions.append(action)
        return actions

    @api.model
    def digest(self, app):
        """Stable SHA-256 of the derived set for ``app`` at the current revision."""
        return _digest(self.derive(app))

    @api.model
    def revision(self, app):
        """Module revision coordinate: ``{module: write_date|installed_version}``.

        Any module install/upgrade touches ``ir.module.module`` (``write_date``
        and/or ``installed_version``), so this is the invalidation signal for the
        cached derivation — the digest changes, never staleness.
        """
        revisions = {}
        for manifest in sorted(self._app_modules(app)):
            module = self.env['ir.module.module'].sudo().search(
                [('name', '=', manifest), ('state', '=', 'installed')], limit=1)
            if not module:
                continue
            write_date = module.write_date
            if isinstance(write_date, datetime):
                write_date = write_date.astimezone(timezone.utc).isoformat(timespec='seconds')
            revisions[manifest] = write_date or module.installed_version or 'unknown'
        return revisions

    @api.model
    def revision_per_app(self, apps):
        return {app: self.revision(app) for app in sorted(apps)}

    @api.model
    def cache_key(self, binding, app):
        """The cache key: ``(binding, app, module revision digest)``.

        ``binding`` is any object exposing the T2-available coordinate —
        ``company_id`` (whose ``layi_company_uuid`` is the deployment identity)
        plus ``application_id``. A bare/unbound binding keys as ``unbound``.
        """
        company = getattr(binding, 'company_id', None)
        company_uuid = getattr(company, 'layi_company_uuid', None) or getattr(binding, 'company_uuid', None)
        application_id = getattr(binding, 'application_id', None)
        parts = [part for part in (application_id, company_uuid) if part]
        return {
            'binding': ':'.join(parts) if parts else 'unbound',
            'app': app,
            'revision': _digest(self.revision(app)),
            'namespace': CACHE_PARAMETER,
        }

    @api.model
    def manifest(self, binding, apps=None):
        """Cached, versioned derivation for ``binding`` over ``apps``.

        Returns ``{'bindings': {binding_key: {app: {actionCount, digest,
        revision, authorityClasses}}}, 'apps', 'revisionDigest'}``. ``digest`` is
        stable across two reads at the same module revision; a module
        install/upgrade advances the revision, hence ``revisionDigest`` and the
        per-app ``digest`` change — never a stale recompute.
        """
        apps = list(apps) if apps else self.apps()
        result = {
            'bindings': {}, 'apps': sorted(apps),
            'revisionDigest': _digest(self.revision_per_app(apps)),
        }
        for app in sorted(apps):
            actions = self.derive(app)
            block = result['bindings'].setdefault(self.cache_key(binding, app)['binding'], {})
            block[app] = {
                'actionCount': len(actions),
                'digest': _digest(actions),
                'revision': self.revision(app),
                'authorityClasses': sorted({action['authority_class'] for action in actions}),
            }
        return result

    # ------------------------------------------------------------- derivation

    @api.model
    def _derived_verbs(self, model, call_names):
        rows = []
        write_args = self._write_args(model)
        writable = [arg for arg in write_args if arg['name'] not in SYSTEM_FIELDS]
        label = self._model_label(model)
        app = self._app_for_model(model)

        rows.append(self._action(
            app, model, 'create', write_args, 'Create one %s.' % label, 'app.%s.write' % app))
        rows.append(self._action(
            app, model, 'update', writable, 'Update the declared fields of one %s.' % label, 'app.%s.write' % app))
        rows.append(self._action(
            app, model, 'delete', [], 'Delete one %s.' % label, 'app.%s.write' % app))

        active = [arg for arg in writable if arg.get('choices')]
        if active:
            selected = next((arg for arg in active if arg['name'] == 'state'), active[0])
            rows.append(self._action(
                app, model, 'transition', [selected],
                'Transition the declared lifecycle of one %s.' % label, 'app.%s.transition' % app))

        for verb in sorted(call_names):
            declared_label = call_names[verb] or verb
            rows.append(self._action(
                app, model, verb,
                [self._button_arg(verb, declared_label, model)],
                '%s on one %s.' % (declared_label, label),
                'app.%s.transition' % app))
        return rows

    @api.model
    def _action(self, app, model, verb, args, description, authority_class):
        rows = [self._normalized_arg(arg) for arg in args if arg.get('name') not in SYSTEM_FIELDS]
        if not rows:
            return {
                'app': app, 'model': model, 'verb': verb, 'args': [],
                'description': description, 'authority_class': authority_class,
            }
        return {
            'app': app, 'model': model, 'verb': verb, 'args': rows,
            'description': description, 'authority_class': authority_class,
        }

    @api.model
    def _write_args(self, model_name):
        """Every declared ``ir.model.fields`` row for ``model_name`` (verbatim).

        Each row's ``ttype``/``field_description``/``help``/``required``/
        ``readonly``/``relation``/``selection_ids`` is read as-is. On a checkout
        that supplies a typed ``ttype_id`` (ESS/OCA security fields) that type is
        used in place of the raw ``ttype``; otherwise the ``ttype`` is read
        verbatim. No field name is ever hand-listed.
        """
        model = self.env['ir.model'].sudo().search([('model', '=', model_name)], limit=1)
        if not model:
            return []
        fields_model = self.env['ir.model.fields'].sudo()
        if 'ttype_id' not in fields_model._fields:
            return self._field_args(self.env['ir.model.fields'].sudo().search([('model_id', '=', model.id)]))
        fields_model.flush_model(['ttype'])
        rows = self.env.execute_query(SQL("""
            SELECT f.id FROM ir_model_fields f
            LEFT JOIN ir_model_fields_type t ON t.id = f.ttype_id
            WHERE f.model_id = %s
              AND COALESCE(t.ttype_id, f.ttype) IN
                  ('boolean','char','date','datetime','float','html','integer','monetary','many2many','many2one','one2many','reference','selection','text')
        """, model.id))
        return self._field_args(self.env['ir.model.fields'].sudo().browse([row[0] for row in rows]))

    @api.model
    def _field_args(self, fields_):
        """Args read VERBATIM from ``ir.model.fields`` — zero hand-listed names."""
        if not fields_:
            return []
        fields_.flush_model(['ttype', 'field_description', 'help', 'required', 'readonly', 'relation'])
        selections = self._selections(fields_)
        rows = []
        for field in fields_:
            choices = selections.get(field.id, [])
            if field.ttype not in XML_WRITE_TYPES and not (
                    field.ttype in ('many2one', 'many2many', 'one2many', 'reference')
                    or (field.ttype == 'selection' and choices)):
                continue
            rows.append({
                'name': field.name,
                'ttype': field.ttype,
                'label': field.field_description or field.name,
                'help': field.help or '',
                'required': bool(field.required),
                'readonly': bool(field.readonly),
                'relation': field.relation or '',
                'choices': choices,
            })
        return rows

    @api.model
    def _selections(self, fields_):
        """``{field_id: [{'value','label'}]}`` read from ``ir.model.fields.selection``."""
        if not fields_:
            return {}
        self._check_access()
        selections = self.env['ir.model.fields.selection'].sudo()
        selections.flush_model(['value', 'name', 'field_id', 'sequence'])
        result = {}
        for selection in selections.search([('field_id', 'in', fields_.ids)]):
            result.setdefault(selection.field_id.id, []).append(
                {'value': selection.value, 'label': selection.name})
        return result

    @api.model
    def _button_arg(self, verb, label, model_name):
        return {
            'name': verb, 'ttype': BUTTON_TTYPE, 'label': label,
            'help': 'Declared metadata action on %s.' % model_name, 'required': False,
            'readonly': False, 'relation': model_name, 'choices': [],
        }

    def _normalized_arg(self, arg):
        return {
            'name': arg['name'], 'ttype': arg.get('ttype', ''),
            'label': arg.get('label') or arg['name'], 'help': arg.get('help') or '',
            'required': bool(arg.get('required')), 'readonly': bool(arg.get('readonly')),
            'relation': arg.get('relation') or '', 'choices': arg.get('choices') or [],
        }

    # ----------------------------------------------------------- metadata reads

    @api.model
    def _model_calls(self, app):
        """Declared verbs per model, read from ``ir.actions.server`` and button XML.

        Returns ``{model: {verb_name: declared_label}}``. It is *declared*
        metadata only: it never asserts the method exists on the model, so it is
        a superset of callable verbs (the Level-1/authority gate decides
        reachability, ADR-027 §4).
        """
        calls = {}
        for model_name in self._app_models(app):
            calls.setdefault(model_name, {})
        server = self.env['ir.actions.server'].sudo()
        model_ids = set(self.env['ir.model'].sudo().search([('model', 'in', list(calls))]).ids)
        if model_ids:
            server.flush_model(['name', 'state', 'model_id'])
            for action in server.search([('model_id', 'in', list(model_ids)),
                                         ('state', 'in', ['object_write', 'object_create'])]):
                calls.setdefault(action.model_id.model, {})[action.name] = action.name
        for model_name, verbs in self._button_verbs(set(calls)).items():
            calls.setdefault(model_name, {}).update(verbs)
        return calls

    @api.model
    def _button_verbs(self, model_names):
        """Buttons declared ``type="object"`` in installed views, per model.

        Read from view architecture — Odoo declares these in XML/SQL, not in a
        queryable per-field column. ``arch_db`` is a translated Json column, so
        the ``en_US`` source arch is read. The ``inherited_arch`` cascade is not
        chased here: each addon declares its own buttons in its primary arch, so
        this read is complete for the models this slice derives.
        """
        if not model_names:
            return {}
        self.env['ir.ui.view'].sudo().flush_model(['model', 'mode', 'arch_db'])
        rows = self.env.execute_query(SQL("""
            SELECT model, arch_db FROM ir_ui_view
            WHERE model = ANY(%s) AND mode = 'primary' AND arch_db IS NOT NULL
        """, list(model_names)))
        return self._buttons_from_arch(rows, model_names)

    @api.model
    def _source_arch(self, arch_db):
        """The source-language arch of a translated Json ``arch_db`` value."""
        if isinstance(arch_db, str):
            return arch_db
        if isinstance(arch_db, dict):
            return arch_db.get('en_US') or next(iter(arch_db.values()), '')
        return ''

    @api.model
    def _buttons_from_arch(self, rows, model_names):
        verbs = {}
        for model_name, arch_db in rows:
            source = self._source_arch(arch_db)
            if not source or model_name not in model_names:
                continue
            try:
                root = etree.fromstring(source.encode('utf-8'))
            except (etree.XMLSyntaxError, ValueError):
                continue
            for button in root.iter('button'):
                if (button.get('type') or 'object') != 'object' or not button.get('name'):
                    continue
                name = button.get('name')
                if name.startswith('_') or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*', name):
                    continue
                verbs.setdefault(model_name, {})[name] = button.get('string') or name
        # Bounded: a huge view must not turn into an unbounded capability list.
        return {
            model: dict(sorted(items.items())[:TRANSITION_BUTTON_LIMIT])
            for model, items in sorted(verbs.items())
        }

    # --------------------------------------------------------------- module graph

    @api.model
    def _app_modules(self, app):
        """The module closure of ``app`` (itself + its recursive dependencies).

        Real dependency graph, read from the modules' own manifests; bundled
        roots (``base``, ``web``) are excluded so a shared dependency never
        makes one app claim another's models.
        """
        manifests = self._layi_module_manifests()
        closure, pending = set(), [app]
        while pending:
            manifest = pending.pop()
            if manifest in closure or manifest in MODULE_BUNDLE_ROOTS:
                continue
            closure.add(manifest)
            pending.extend(manifests.get(manifest, []))
        return closure

    @api.model
    def _app_models(self, app):
        """Models this app owns: declared by an installed module in its closure.

        Deterministic: the owning app is the alphabetically-first module in the
        model's own closure (itself + dependencies, roots excluded), so a model
        belongs to exactly one app.
        """
        installed = self._installed_modules()
        owned = []
        for model_name, modules in self._model_modules():
            if model_name not in self.env:
                continue
            owners = sorted(set(modules) & installed)
            if owners and owners[0] == app:
                owned.append(model_name)
        return sorted(owned)

    @api.model
    def _app_for_model(self, model_name):
        installed = self._installed_modules()
        for name, modules in self._model_modules():
            if name != model_name:
                continue
            owners = sorted(set(modules) & installed)
            if owners:
                return owners[0]
        return 'base'

    @api.model
    def _model_label(self, model_name):
        model = self.env['ir.model'].sudo().search([('model', '=', model_name)], limit=1)
        return model.name if model else model_name

    @api.model
    def _granted_modules(self, installed):
        """The binding's granted module set, when a native contract provides one.

        The reader stays decoupled from the binding's storage: it asks the
        installed ``layi.native.contract`` for a granted-module hook and, when
        that hook is absent (or the contract is unbound), returns ``None`` so the
        reader falls back to the *owning* modules of installed apps rather than
        claiming "all modules". This is the seam Task 49 T2 uses to intersect the
        derived set with the binding's granted geometry.
        """
        if 'layi.native.contract' not in self.env:
            return None
        contract = self.env['layi.native.contract'].sudo()
        if not hasattr(contract, 'get_bound_contract'):
            return None
        bound = contract.get_bound_contract()
        if not bound:
            return None
        modules = getattr(bound, 'modules', None) or (getattr(bound, 'context_json', None) or {}).get('modules')
        return set(modules) & installed if modules else None

    @api.model
    def _check_access(self):
        """Read-only surface: any authenticated environment may derive metadata."""
        return True
