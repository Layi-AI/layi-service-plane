# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
"""Task 49 T3 — authored governed verbs stay authored, never derived.

These run under a normal Odoo test runner where ``odoo.tests`` exists. The
shipped runtime image strips ``odoo.tests``, so the *evidence* is the shell
probe in ``layi_native_workspace/tests/evidence/tenant_isolation_probe.py``
(cases D1/A1/A2/F2/F3); these tests guard the same contract for any checkout
that can run ``odoo.tests``. They assert only against declared metadata and the
finite registries, never a hand-listed field name.
"""
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install', 'layi_app_tool_action_separation')
class TestAuthoredSeparation(TransactionCase):
    """T3/T4 — authored governed verbs stay authored, never derived."""

    def _apps(self):
        apps = self.env['layi.app.tool.action'].apps()
        return list(apps) if apps else ['sale', 'crm', 'calendar']

    def test_derived_kind_is_only_the_four_crud_shapes(self):
        reader = self.env['layi.app.tool.action']
        for app in self._apps():
            for action in reader.derive(app):
                if reader.classify(action) == 'derived':
                    self.assertIn(action['verb'], ('create', 'update', 'delete', 'transition'))
                else:
                    self.assertNotIn(action['verb'], ('create', 'update', 'delete', 'transition'))

    def test_no_derived_verb_aliases_an_authored_operation(self):
        reader = self.env['layi.app.tool.action']
        self.assertEqual(reader.authored_alias_violations(self._apps()), [])

    def test_authored_operations_include_the_bounded_release_verbs(self):
        authored = set(self.env['layi.app.tool.action'].authored_operations())
        self.assertIn('crm.results.release', authored)
        self.assertIn('crm.attachments.read', authored)

    def test_release_is_authored_not_derived(self):
        reader = self.env['layi.app.tool.action']
        verbs = {action['verb'] for app in self._apps() for action in reader.derive(app)}
        self.assertNotIn('crm.results.release', verbs)
        self.assertNotIn('crm.attachments.read', verbs)
        self.assertNotIn('_read_attachment', verbs)
        self.assertNotIn('_release_result', verbs)

    def test_no_telephony_effect_verb_is_derived(self):
        reader = self.env['layi.app.tool.action']
        self.assertEqual(reader.telephony_violations(self._apps()), [])
        self.assertIn('pattern', reader.telephony_markers())

    def test_finite_op_surfaces_are_not_generic(self):
        surfaces = self.env['layi.app.tool.action'].finite_op_surfaces()
        self.assertTrue(surfaces)
        self.assertTrue(all(not surface['generic'] for surface in surfaces.values()))

    def test_witness_reports_separation_holds(self):
        witness = self.env['layi.app.tool.action'].witness_authored_separation()
        self.assertEqual(witness['aliasViolations'], [])
        self.assertEqual(witness['telephonyViolations'], [])
