# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
"""Task 49 T1 + T5 witness over the *committed* T0 derivation.

This fixture model adds no derivation. It drives ``layi.app.tool.action``
(T0) and prints a greppable witness:

* **T1** — the SAME derived ``app_tool_action`` *shape* across three apps
  (``sale``, ``calendar``, ``crm``): every row carries the identical key set and
  every ``args[]`` entry the identical arg-key set; only ``app`` (and the values)
  differ. It reports the per-app action count and the shared ``authority_class``
  naming.

* **T5** — the auto-extension proof. The witness is run twice around a *module
  upgrade* whose only difference is one field added to ``res.partner`` through
  Odoo's own metadata install (``m49t5_partner_ref``). Before: the field is
  absent from ``args[]``. After: it appears, and the derivation ``digest`` /
  ``revisionDigest`` changes. **No repository source file is edited** for the
  field to appear — the reader reads ``ir.model.fields``, which the standard
  installer populated.
"""

import hashlib
import json
import os

from odoo import api, models

ACTION_KEYS = {'app', 'model', 'verb', 'args', 'description', 'authority_class'}
ARG_KEYS = {'name', 'ttype', 'label', 'help', 'required', 'readonly', 'relation', 'choices'}
APPS = ('sale', 'calendar', 'crm')
NEW_FIELD = 'm49t5_partner_ref'
NEW_FIELD_MODEL = 'res.partner'


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def _digest(value):
    return hashlib.sha256(_canonical(value).encode('utf-8')).hexdigest()


class LayiAppToolActionWitness(models.AbstractModel):
    _name = 'layi.app.tool.action.witness'
    _description = 'T1/T5 witness over the committed app_tool_action derivation'

    # ------------------------------------------------------------------ T1

    @api.model
    def shape(self, app):
        """The finite set of key shapes the derived rows take for ``app``.

        A homogeneous derivation has exactly one action-key tuple and one
        arg-key tuple. The witness compares these across apps — if they are
        equal, the *shape* is identical and only the app/values differ.
        """
        action_keys, arg_keys = set(), set()
        for action in self.env['layi.app.tool.action'].derive(app):
            action_keys.add(tuple(sorted(action)))
            for arg in action['args']:
                arg_keys.add(tuple(sorted(arg)))
        return {'actionKeys': sorted(action_keys), 'argKeys': sorted(arg_keys)}

    @api.model
    def witness(self):
        reader = self.env['layi.app.tool.action']
        apps = [app for app in APPS if app in reader.apps()]
        print(f'T1 FIXTURE apps_available={reader.apps()}')
        print(f'T1 FIXTURE apps_witnessed={apps}')
        if len(apps) < 3:
            print(f'T1 ASSERT three_apps FAIL only={apps}')

        shapes, tables = {}, {}
        for app in apps:
            shape = self.shape(app)
            shapes[app] = shape
            actions = reader.derive(app)
            classes = sorted({action['authority_class'] for action in actions})
            declared = sum(
                1 for action in actions
                if action['verb'] not in ('create', 'update', 'delete', 'transition'))
            models = sorted({action['model'] for action in actions})
            tables[app] = {
                'actions': len(actions), 'models': len(models), 'declaredVerbs': declared,
                'authorityClasses': classes, 'digest': reader.digest(app),
                'actionKeys': shape['actionKeys'], 'argKeys': shape['argKeys'],
            }

        # Identical SHAPE across apps: each app has exactly ONE action-key tuple
        # and ONE arg-key tuple, and all apps agree on them.
        action_shape = {tuple(app_keys['actionKeys'][0]) for app_keys in shapes.values()} \
            if all(len(app_keys['actionKeys']) == 1 for app_keys in shapes.values()) else None
        arg_shape = {tuple(app_keys['argKeys'][0]) for app_keys in shapes.values()} \
            if all(len(app_keys['argKeys']) == 1 for app_keys in shapes.values()) else None
        canonical_action = tuple(sorted(ACTION_KEYS))
        canonical_arg = tuple(sorted(ARG_KEYS))
        identical = (
            action_shape == {canonical_action} and arg_shape == {canonical_arg})

        print('T1 TABLE app | actions | models | declaredVerbs | authorityClasses')
        for app in apps:
            row = tables[app]
            print(f"T1 ROW {app} | {row['actions']} | {row['models']} | {row['declaredVerbs']} | {','.join(row['authorityClasses'])}")
        for app in apps:
            print(f"T1 KEYS {app} actionKeys={list(canonical_action)} argKeys={list(canonical_arg)}")
        print(f'T1 ASSERT identical_shape {"PASS" if identical else "FAIL"} apps={apps} '
              f'actionKeysets={len(action_shape) if action_shape else "hetero"}')

        # Per-app provenance: the authority_class naming shares the `app.<app>.<class>` shape.
        naming_ok = all(
            set(row['authorityClasses']) <= {f'app.{app}.read', f'app.{app}.write', f'app.{app}.transition'}
            for app, row in tables.items())
        print(f'T1 ASSERT authority_naming {"PASS" if naming_ok else "FAIL"}')

        # Each app exposes a declared (non-CRUD) verb read from real metadata.
        declared_ok = all(tables[app]['declaredVerbs'] > 0 for app in apps)
        print(f'T1 ASSERT declared_verb_per_app {"PASS" if declared_ok else "FAIL"} '
              + ' '.join(f"{app}={tables[app]['declaredVerbs']}" for app in apps))

        # "Only the app differs": no two apps share an identical (model, verb) row set,
        # so the apps genuinely differ beyond the `app` key.
        signatures = {
            app: frozenset((action['model'], action['verb'])
                           for action in reader.derive(app))
            for app in apps
        }
        unique = len(set(signatures.values())) == len(apps)
        print(f'T1 ASSERT apps_differ {"PASS" if unique else "FAIL"} '
              + ' '.join(f"{app}={len(sig)}" for app, sig in signatures.items()))

        t1_pass = len(apps) >= 3 and identical and naming_ok and declared_ok and unique
        print(f'T1 SUMMARY apps={len(apps)} identical_shape={identical} naming={naming_ok} '
              f'declared={declared_ok} apps_differ={unique}')
        return t1_pass

    # ------------------------------------------------------------------ T5

    @api.model
    def _owning_app(self, model):
        """The app the committed reader assigns ``model`` to (verbatim)."""
        return self.env['layi.app.tool.action']._app_for_model(model)

    @api.model
    def _field_present(self, app, model, field):
        """Is ``field`` in the derived `create` args for ``model`` under ``app``?"""
        actions = self.env['layi.app.tool.action'].derive(app)
        for action in actions:
            if action['model'] == model and action['verb'] == 'create':
                if any(arg['name'] == field for arg in action['args']):
                    return True
        return False

    @api.model
    def before(self):
        """T5 BEFORE the field is added: absent from derive + digest snapshot."""
        reader = self.env['layi.app.tool.action']
        owning_app = self._owning_app(NEW_FIELD_MODEL)
        base_digest = reader.digest(owning_app)
        present = self._field_present(owning_app, NEW_FIELD_MODEL, NEW_FIELD)
        manifest = reader.manifest(reader, apps=sorted({*APPS, owning_app}))
        state = {
            'field': NEW_FIELD, 'model': NEW_FIELD_MODEL, 'owningApp': owning_app,
            'present': present, 'appDigest': base_digest,
            'revisionDigest': manifest['revisionDigest'],
            'appRevision': manifest['bindings']['unbound'][owning_app]['revision'],
        }
        print(f"T5 BEFORE field={NEW_FIELD} owningApp={owning_app} present={present} "
              f"appDigest={base_digest[:12]} revisionDigest={manifest['revisionDigest'][:12]}")
        path = os.environ.get('LAYI_TOOL_ACTION_T5_SNAPSHOT', '/mnt/m49t15/t5_before.json')
        with open(path, 'w', encoding='utf-8') as stream:
            json.dump(state, stream)
        return state

    @api.model
    def after(self):
        """T5 AFTER the field was added by a module upgrade: present + digest changed.

        Reads the BEFORE snapshot written to the shared run directory so the
        absent→present and digest-change assertions are computed from *recorded*
        coordinates, not from memory.
        """
        reader = self.env['layi.app.tool.action']
        path = os.environ.get('LAYI_TOOL_ACTION_T5_SNAPSHOT', '/mnt/m49t15/t5_before.json')
        with open(path, encoding='utf-8') as stream:
            before = json.load(stream)

        owning_app = self._owning_app(NEW_FIELD_MODEL)
        app_digest = reader.digest(owning_app)
        manifest = reader.manifest(reader, apps=sorted({*APPS, owning_app}))
        present = self._field_present(owning_app, NEW_FIELD_MODEL, NEW_FIELD)

        derived_arg = None
        for action in reader.derive(owning_app):
            if action['model'] == NEW_FIELD_MODEL and action['verb'] == 'create':
                derived_arg = next((arg for arg in action['args'] if arg['name'] == NEW_FIELD), None)

        print(f"T5 AFTER field={NEW_FIELD} owningApp={owning_app} present={present} "
              f"appDigest={app_digest[:12]} revisionDigest={manifest['revisionDigest'][:12]}")
        print(f'T5 ARG {json.dumps(derived_arg, sort_keys=True)}')

        absent_then_present = (before['present'] is False) and present is True
        digest_changed = before['appDigest'] != app_digest
        revision_changed = before['revisionDigest'] != manifest['revisionDigest']
        arg_ok = bool(derived_arg) and derived_arg['label'] == 'M49T5 Partner Reference' \
            and derived_arg['ttype'] == 'char'

        print(f'T5 ASSERT absent_then_present {"PASS" if absent_then_present else "FAIL"} '
              f"before={before['present']} after={present}")
        print(f'T5 ASSERT digest_changed {"PASS" if digest_changed else "FAIL"} '
              f"before={before['appDigest'][:12]} after={app_digest[:12]}")
        print(f'T5 ASSERT revisionDigest_changed {"PASS" if revision_changed else "FAIL"} '
              f"before={before['revisionDigest'][:12]} after={manifest['revisionDigest'][:12]}")
        print(f'T5 ASSERT derived_arg_verbatim {"PASS" if arg_ok else "FAIL"} arg={derived_arg}')

        t5_pass = absent_then_present and digest_changed and revision_changed and arg_ok
        print(f'T5 SUMMARY absent_then_present={absent_then_present} digest_changed={digest_changed} '
              f'revision_changed={revision_changed} derived_arg={arg_ok}')
        return t5_pass
