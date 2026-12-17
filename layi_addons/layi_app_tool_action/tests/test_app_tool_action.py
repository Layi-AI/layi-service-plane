# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
"""Committed unit tests for the Task 49 T0 metadata reader.

These run under a normal Odoo test runner where ``odoo.tests`` exists. The
shipped runtime image strips ``odoo.tests``, so the *evidence* for T0 is the
shell-driver probe in ``tests/evidence/``; these tests guard the same contract
for any checkout that can run ``odoo.tests``.

The tests only assert against *declared* metadata (never a hand-listed field
name other than the few the ADR itself names as probes: ``partner_id``,
``state``), so they stay true as modules evolve.
"""
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install', 'layi_app_tool_action')
class TestAppToolActionDerivation(TransactionCase):

    def _actions(self, app, model, verb):
        derived = self.env['layi.app.tool.action'].derive(app)
        return [action for action in derived if action['model'] == model and action['verb'] == verb]

    def test_sale_order_partner_id_reads_verbatim(self):
        actions = self._actions('sale', 'sale.order', 'create')
        self.assertTrue(actions, 'sale.order must declare a create action')
        partner = next((arg for arg in actions[0]['args'] if arg['name'] == 'partner_id'), None)
        self.assertIsNotNone(partner, 'sale.order.partner_id must be a declared arg')
        self.assertEqual(partner['ttype'], 'many2one')
        self.assertEqual(partner['relation'], 'res.partner')
        self.assertEqual(partner['label'], 'Customer')

    def test_selection_arg_carries_choices(self):
        actions = self._actions('sale', 'sale.order', 'transition')
        self.assertTrue(actions, 'sale.order must declare a transition action')
        state = next((arg for arg in actions[0]['args'] if arg['name'] == 'state'), None)
        self.assertIsNotNone(state, 'sale.order.state must drive the transition arg')
        values = {choice['value'] for choice in state['choices']}
        self.assertIn('draft', values)
        self.assertIn('sale', values)

    def test_declared_button_verb_is_present(self):
        derived = self.env['layi.app.tool.action'].derive('sale')
        verbs = {action['verb'] for action in derived if action['model'] == 'sale.order'}
        self.assertTrue(
            {'create', 'update', 'delete', 'transition'} <= verbs,
            'derived CRUD verbs must be present')
        self.assertTrue(
            any(verb not in {'create', 'update', 'delete', 'transition'} for verb in verbs),
            'a declared button verb must appear in the derived set')

    def test_digest_is_stable_and_revision_scoped(self):
        reader = self.env['layi.app.tool.action']
        first = reader.digest('sale')
        second = reader.digest('sale')
        self.assertEqual(first, second, 'digest is stable across two reads at one revision')
        self.assertTrue(reader.revision('sale'))
        key = reader.cache_key(self.env.user.company_id, 'sale')
        self.assertEqual(key['app'], 'sale')
        self.assertIn('revision', key)
        self.assertTrue(key['revision'])


@tagged('post_install', '-at_install', 'layi_app_tool_action')
class TestAppToolActionWitness(TransactionCase):
    """Task 49 T1 — the SAME ``app_tool_action`` shape across ≥3 apps.

    These assert the *shape* contract (ADR-027 §3): every derived row has the
    identical key set and every ``args[]`` entry the identical arg-key set,
    independent of app. Only ``app`` (and the values) differ.
    """

    ACTION_KEYS = {'app', 'model', 'verb', 'args', 'description', 'authority_class'}
    ARG_KEYS = {'name', 'ttype', 'label', 'help', 'required', 'readonly', 'relation', 'choices'}

    def _shape(self, app):
        action_keys, arg_keys = set(), set()
        for action in self.env['layi.app.tool.action'].derive(app):
            action_keys.add(frozenset(action))
            arg_keys.update(frozenset(arg) for arg in action['args'])
        return action_keys, arg_keys

    def test_same_shape_across_three_apps(self):
        reader = self.env['layi.app.tool.action']
        available = set(reader.apps())
        apps = [app for app in ('sale', 'calendar', 'crm') if app in available]
        self.assertGreaterEqual(len(apps), 3, 'sale/calendar/crm must be installed apps')

        shapes = {app: self._shape(app) for app in apps}
        for app, (action_keys, arg_keys) in shapes.items():
            self.assertEqual(action_keys, {frozenset(self.ACTION_KEYS)},
                             '%s must derive rows with the canonical action key set' % app)
            self.assertEqual(arg_keys, {frozenset(self.ARG_KEYS)},
                             '%s must derive args with the canonical arg key set' % app)

    def test_authority_class_naming_is_shared(self):
        reader = self.env['layi.app.tool.action']
        available = set(reader.apps())
        for app in (app for app in ('sale', 'calendar', 'crm') if app in available):
            classes = {action['authority_class'] for action in reader.derive(app)}
            self.assertTrue(classes, '%s must carry authority classes' % app)
            self.assertTrue(
                classes <= {f'app.{app}.read', f'app.{app}.write', f'app.{app}.transition'},
                '%s authority classes must use the shared app.<app>.<class> naming' % app)


@tagged('post_install', '-at_install', 'layi_app_tool_action')
class TestAppToolActionAutoExtension(TransactionCase):
    """Task 49 T5 — a field added through Odoo metadata auto-appears.

    A stored field created on an existing model via ``ir.model.fields`` (Odoo's
    own metadata table) must appear in the derived ``args[]`` for the owning app,
    and the derivation ``digest`` must change — with zero repository code change.
    The write here is *metadata*, mirroring a module reinstall; the reader reads
    ``ir.model.fields`` and never needs to know.
    """

    NEW_FIELD = 'unit_t5_partner_ref'

    def test_metadata_field_auto_extends_and_invalidates(self):
        reader = self.env['layi.app.tool.action']
        app = reader._app_for_model('res.partner')

        def present():
            for action in reader.derive(app):
                if action['model'] == 'res.partner' and action['verb'] == 'create':
                    return any(arg['name'] == self.NEW_FIELD for arg in action['args'])
            return False

        before_digest = reader.digest(app)
        self.assertFalse(present(), 'the field must be absent before it is declared')

        model = self.env['ir.model'].sudo().search([('model', '=', 'res.partner')], limit=1)
        self.env['ir.model.fields'].sudo().create({
            'name': self.NEW_FIELD,
            'model': 'res.partner',
            'model_id': model.id,
            'ttype': 'char',
            'field_description': 'Unit T5 Reference',
            'required': False,
            'readonly': False,
        })

        self.assertTrue(present(), 'a newly declared metadata field must auto-appear')
        self.assertNotEqual(before_digest, reader.digest(app),
                            'the derivation digest must change when metadata changes')
