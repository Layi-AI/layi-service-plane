"""Standalone evidence probe for the bounded Email Marketing operation logic.

Exercises the *production* readiness payload, the fail-closed bounded effect
validator and the idempotency/uncertainty projection of models/operations.py
under a minimal Odoo stub, so the three required behaviours are demonstrated
without a runnable Odoo server (the shared tree is edited concurrently by other
workstreams and cannot be relied on for an isolated run).

Run:  python layi_addons/layi_email_marketing_workspace/tests/evidence/operations_probe.py
"""
import os
import sys
import types
import uuid


def _install_stub():
    odoo = types.ModuleType('odoo')
    odoo._ = lambda s: s
    odoo.models = types.SimpleNamespace(
        Model=type('Model', (), {}), AbstractModel=type('AbstractModel', (), {}),
        Constraint=lambda *a, **k: None,
    )
    odoo.fields = types.SimpleNamespace(
        Char=lambda **k: None, Json=lambda **k: None, Many2one=lambda *a, **k: None,
        Selection=lambda *a, **k: None, Boolean=lambda **k: None,
    )
    odoo.api = types.SimpleNamespace(model=lambda f: f)
    exceptions = types.ModuleType('odoo.exceptions')

    class AccessDenied(Exception):
        pass

    class AccessError(Exception):
        pass

    class UserError(Exception):
        pass

    exceptions.AccessDenied = AccessDenied
    exceptions.AccessError = AccessError
    exceptions.UserError = UserError
    tools = types.ModuleType('odoo.tools')
    tools.config = {}
    odoo.exceptions = exceptions
    odoo.tools = tools
    registry_mod = types.ModuleType('odoo.addons.layi_service_operation_registry')
    registry_mod.registry = types.SimpleNamespace(register=lambda *a, **k: None)
    odoo.addons = types.ModuleType('odoo.addons')
    sys.modules.update({
        'odoo': odoo, 'odoo.exceptions': exceptions, 'odoo.tools': tools,
        'odoo.addons': odoo.addons,
        'odoo.addons.layi_service_operation_registry': registry_mod,
    })
    return AccessDenied


ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, ROOT)


class _FakeIntent:
    def __init__(self, outcome, native_state, mailing_id_ref, failure_reason=None):
        self.outcome = outcome
        self.native_state = native_state
        self.mailing_id_ref = mailing_id_ref
        self.effect_reference = 'e'
        self.mailing_uuid = 'm'
        self.failure_reason = failure_reason

    def sudo(self):
        return self

    def __len__(self):
        return 1


class _FakeMailing:
    state = 'sending'
    company_id = None


class _Empty:
    def __len__(self):
        return 0

    def __bool__(self):
        return False


class _OperationsProxy:
    """Bind the production methods to a proxy exposing only what they read."""

    def __init__(self, module, mailing=None):
        self._module = module
        self._mailing = mailing

    def _native_mailing(self, intent):
        return self._mailing or _Empty()

    def __getattr__(self, item):
        return getattr(self._module.LayiEmailMarketingOperations, item).__get__(self)


def main():
    AccessDenied = _install_stub()
    import importlib.util as util

    def load(name, path, source_transform=None):
        source = open(path).read()
        if source_transform:
            source = source_transform(source)
        module = types.ModuleType(name)
        sys.modules[name] = module
        exec(compile(source, path, 'exec'), module.__dict__)
        return module

    config = load('probe_configuration', os.path.join(ROOT, 'models', 'configuration.py'))
    ops = load(
        'probe_operations', os.path.join(ROOT, 'models', 'operations.py'),
        source_transform=lambda s: s.replace(
            'from .configuration import NATIVE_TRANSPORT_MODEL, NATIVE_TRANSPORT_MODULE',
            'from probe_configuration import NATIVE_TRANSPORT_MODEL, NATIVE_TRANSPORT_MODULE',
        ),
    )

    failures = []

    # (a) readiness payload is explicit unsupported and carries the refusals.
    cls = config.LayiEmailMarketingConfiguration
    payload = cls._readiness_payload(
        object.__new__(cls), config.UNSUPPORTED, 'native_email_marketing_module_absent', 'absent',
    )
    if payload['state'] != 'unsupported':
        failures.append('payload state must be unsupported')
    if any(stage['state'] != 'unsupported' for stage in payload['stages']):
        failures.append('all stages must be unsupported when transport is absent')
    for refusal in ('arbitrary-gmail-token-reuse', 'generic-orm', 'second-scheduler'):
        if refusal not in payload['unsupported']:
            failures.append(f'missing refusal {refusal}')
    if payload['transport']['owner'] is not None:
        failures.append('unsupported payload must not name a transport owner')

    # (b) bounded effect validator (production) rejects markup/oversize/non-uuid.
    proxy = _OperationsProxy(ops)
    good = {
        'contract_version': ops.EFFECT_CONTRACT, 'partner_ref': str(uuid.uuid4()),
        'sender_resource': str(uuid.uuid4()), 'subject': 'Approved newsletter',
        'body_text': 'Plain text body.', 'effect_reference': str(uuid.uuid4()),
        'policy_reference': str(uuid.uuid4()), 'consent_reference': str(uuid.uuid4()),
    }
    refs = proxy._bounded_effect(good)
    if refs['partner_ref'] != good['partner_ref']:
        failures.append('bounded effect must return the exact reference set')
    for bad, label in (
        (dict(good, subject='x' * 300), 'oversized subject'),
        (dict(good, body_text='a <b>x</b>'), 'markup body'),
        (dict(good, partner_ref='not-a-uuid'), 'non-uuid reference'),
        (dict(good, body_text='   '), 'empty body'),
    ):
        try:
            proxy._bounded_effect(bad)
            failures.append(f'bounded effect accepted {label}')
        except AccessDenied:
            pass

    # (c) projection: pending stays pending, unknown stays unknown, sending -> succeeded.
    result = proxy._projection(_FakeIntent('pending', 'in_queue', '7'), from_receipt=False)
    if result['outcome'] != 'pending':
        failures.append(f'pending enqueue must stay pending, got {result["outcome"]}')

    result = proxy._projection(_FakeIntent('unknown', 'error', '', 'native_outcome_unconfirmed'))
    if result['outcome'] != 'unknown':
        failures.append(f'uncertain must stay unknown, got {result["outcome"]}')
    if 'mailing_id' in result['records']:
        failures.append('unknown outcome must not fabricate a mailing reference')

    result = _OperationsProxy(ops, mailing=_FakeMailing())._projection(
        _FakeIntent('pending', 'sending', '9'), from_receipt=False,
    )
    if result['outcome'] != 'succeeded':
        failures.append('native sending state must reconcile to succeeded')
    if result['records'].get('mailing_id') != 9:
        failures.append('succeeded projection must carry the native mailing id')

    if failures:
        print('FAIL')
        for item in failures:
            print(' -', item)
        return 1
    print('PASS: (a) unsupported readiness, (b) bounded idempotent effect, (c) retained unknown')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
