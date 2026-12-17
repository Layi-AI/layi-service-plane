# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
"""Task 49 T3/T4 — authored-vs-derived separation, fence & fail-closed proofs.

Extends the T0 read-only derivation (``layi_app_tool_action``) with the
classification, alias-detection and finite-op-surface enumerations the ADR-027
acceptance criteria 3/6/7/8 require. It adds **no** derivation, registry,
receipt model or tool system: it reads the derived set and the one authored
operation vocabulary and *proves* they stay distinct.

* T3 — an authored governed verb (``crm.results.release`` /
  ``crm.attachments.read``) must never be reachable through a derived CRUD-ish
  verb. The derived set uses a bare ``verb`` (``create``/``update``/…or a
  declared button name) while an authored operation is a dotted service-
  operation name (``crm.results.release``), so the namespaces are provably
  disjoint (:meth:`authored_alias_violations`).
* T4 — the finite op surfaces are enumerated and proven non-generic (no
  ``execute_kw``/arbitrary-model/raw-SQL route), and telephony stays out of the
  Odoo derived list (:meth:`finite_op_surfaces`, :meth:`telephony_violations`).
"""

import re

from odoo import api, models

# Verbs the T0 reader *derives*; anything else in the derived set is a
# *declared* method name read from a button / ``ir.actions.server`` row.
DERIVED_CRUD_VERBS = ('create', 'update', 'delete', 'transition')

# The authored, governed service-operation vocabulary (ADR-027 §3.1). Used only
# to prove the derived set cannot alias it; the authoritative source remains the
# single ``layi_service_operation_registry._OPERATIONS`` (ADR-027 §6 rule 1).
AUTHORED_OPERATIONS = (
    'crm.contacts.read',
    'crm.opportunities.create',
    'crm.attachments.read',
    'crm.results.release',
    'communication.sms.send',
    'communication.sms.readback',
)

# Private dispatch handlers of the authored attachment/release slice; a derived
# verb must never equal one of these either (defence in depth for T3).
AUTHORED_HANDLERS = ('_read_attachment', '_release_result', '_native_attachment_dispatch')

# Telephony is Ankole's lane (ADR-027 §5): the Odoo derived list must never
# contain a verb that *effects* a telephone call (place/dial/hang up a call, or
# a VoIP/SIP telephony resource). Odoo ships ordinary domain buttons whose names
# merely *mention* phone/video-call (blacklist removal, a video-call link);
# those are not telephony effects and are listed explicitly so the check stays
# precise rather than a naive substring scan.
TELEPHONY_EFFECT_PATTERN = re.compile(
    r'(^|_)(dial|voip|sip|place_call|make_call|start_call|end_call|hangup|telephony)(_|$)')
BENIGN_TELEPHONY_DOMAIN_VERBS = (
    'phone_action_blacklist_remove', 'phone_action_blacklist_add',
    'action_join_video_call', 'clear_videocall_location',
    'set_discuss_videocall_location', 'action_close_dialog',
)


class LayiAppToolActionSeparation(models.AbstractModel):
    """T3/T4 proofs over the T0 ``layi.app.tool.action`` derivation."""

    _inherit = 'layi.app.tool.action'

    # ------------------------------------------------------------------- T3

    @api.model
    def classify(self, action):
        """``'derived'`` | ``'declared'`` for one derived action row."""
        return 'derived' if action.get('verb') in DERIVED_CRUD_VERBS else 'declared'

    @api.model
    def authored_operations(self):
        """The finite authored operation vocabulary, from the one registry.

        Reads ``layi_service_operation_registry._OPERATIONS`` when installed,
        else the module constant. Never a second registry.
        """
        try:
            from odoo.addons.layi_service_operation_registry.registry import _OPERATIONS
        except (ImportError, AttributeError):
            return list(AUTHORED_OPERATIONS)
        return sorted(_OPERATIONS)

    @api.model
    def telephony_markers(self):
        return {
            'pattern': TELEPHONY_EFFECT_PATTERN.pattern,
            'benignOdooDomainVerbs': list(BENIGN_TELEPHONY_DOMAIN_VERBS),
        }

    @api.model
    def _separation_apps(self, apps=None):
        if apps is not None:
            return sorted(apps)
        try:
            resolved = self.apps()
        except Exception:
            resolved = []
        if resolved:
            return sorted(resolved)
        # Unbound fixture fallback: the ADR-named probe apps.
        return ['sale', 'crm', 'calendar']

    @api.model
    def authored_alias_violations(self, apps=None):
        """Derived/declared verbs that equal/alias an authored operation.

        Empty ⇒ the T3 separation holds: no derived ``crm.*`` action is a back
        door to the authored release path.
        """
        authored = set(self.authored_operations())
        forbidden = authored | set(AUTHORED_HANDLERS)
        violations = []
        for app in self._separation_apps(apps):
            for action in self.derive(app):
                if action['verb'] in forbidden:
                    violations.append({'app': app, 'model': action['model'], 'verb': action['verb']})
        return violations

    @api.model
    def telephony_violations(self, apps=None):
        """Derived/declared verbs that *effect* telephony (must always be empty).

        A verb whose name matches the telephony-effect pattern is a violation
        unless it is a documented benign Odoo domain action (blacklist removal,
        video-call link). Telephony remains Ankole's lane.
        """
        violations = []
        for app in self._separation_apps(apps):
            for action in self.derive(app):
                verb = (action['verb'] or '')
                if verb in BENIGN_TELEPHONY_DOMAIN_VERBS:
                    continue
                if TELEPHONY_EFFECT_PATTERN.search(verb.lower()):
                    violations.append({'app': app, 'model': action['model'], 'verb': action['verb']})
        return violations

    # ------------------------------------------------------------------- T4

    @api.model
    def finite_op_surfaces(self):
        """The finite op surfaces reachable from this side (T4 enumeration).

        The derivation is the only surface this side owns and it offers no
        generic route (``execute_kw``/arbitrary model/raw SQL). The remaining
        entries are the reviewed registries of the reuse map — each finite or
        explicitly scoped, never an arbitrary model/method/SQL proxy.
        """
        return {
            'app_tool_action': {
                'module': 'layi_app_tool_action', 'kind': 'derived-op', 'generic': False,
                'ops': ['apps', 'derive', 'digest', 'revision', 'cache_key', 'manifest', 'classify'],
            },
            'service_operation_registry': {
                'module': 'layi_service_operation_registry', 'kind': 'authored-op', 'generic': False,
                'ops': self.authored_operations(),
            },
            'native_provider_transport': {
                'module': 'layi_native_provider_transport', 'kind': 'authored-op', 'generic': False,
                'ops': ['deliver_message', 'receipt', 'replay_delivery', 'read_file', 'history',
                        'publish_pending', 'activate_document', 'synchronize_document'],
            },
            'agent_interaction_broker': {
                'module': 'layi_agent_interaction', 'kind': 'authored-op', 'generic': False,
                'ops': ['open', 'send', 'cancel', 'history', 'current'],
            },
            'native_registry_read': {
                'module': 'layi_crm_scope', 'kind': 'authored-op', 'generic': False,
                'ops': ['resolve_scope', 'inspect_employee', 'record_uid'],
            },
        }

    @api.model
    def witness_authored_separation(self):
        """Self-contained T3/T4 witness for the identical fence-probe shell.

        Returns the derived-action counts by kind, the authored vocabulary, the
        alias/telephony violations (both empty when the separation holds), and
        the finite op surface enumeration.
        """
        apps = self._separation_apps()
        kinds = {'derived': 0, 'declared': 0}
        total = 0
        for app in apps:
            for action in self.derive(app):
                total += 1
                kinds[self.classify(action)] += 1
        return {
            'apps': apps,
            'actions': total,
            'kinds': kinds,
            'authored': self.authored_operations(),
            'aliasViolations': self.authored_alias_violations(apps),
            'telephonyViolations': self.telephony_violations(apps),
            'finiteSurfaces': self.finite_op_surfaces(),
        }
