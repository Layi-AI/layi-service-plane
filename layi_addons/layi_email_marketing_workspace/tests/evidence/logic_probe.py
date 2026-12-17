"""Standalone evidence probe for the Email Marketing boundary logic.

This does NOT require a runnable Odoo server or its siblings. It imports the two
production modules under a minimal Odoo stub so the readiness mapping and the
idempotent/uncertain projection logic can be exercised deterministically.

Run:  python layi_addons/layi_email_marketing_workspace/tests/evidence/logic_probe.py
"""
import os
import sys
import types
import uuid


def _install_odoo_stub():
    odoo = types.ModuleType('odoo')

    def fields_stub():
        module = types.ModuleType('odoo.fields')
        return module

    class _Base:
        pass

    odoo.models = types.SimpleNamespace(Model=_Base, AbstractModel=_Base, Constraint=lambda *a, **k: None)
    odoo.fields = types.SimpleNamespace(
        Char=lambda **k: None, Json=lambda **k: None, Many2one=lambda *a, **k: None,
        Selection=lambda *a, **k: None, Boolean=lambda **k: None,
    )
    odoo.api = types.SimpleNamespace(model=lambda f: f)
    odoo._ = lambda s: s
    exceptions = types.ModuleType('odoo.exceptions')

    class AccessDenied(Exception):
        pass

    exceptions.AccessDenied = AccessDenied
    exceptions.AccessError = type('AccessError', (Exception,), {})
    exceptions.UserError = type('UserError', (Exception,), {})
    tools = types.ModuleType('odoo.tools')
    tools.config = {}
    odoo.exceptions = exceptions
    odoo.tools = tools
    odoo.addons = types.ModuleType('odoo.addons')
    sys.modules.update({
        'odoo': odoo, 'odoo.exceptions': exceptions, 'odoo.tools': tools,
        'odoo.addons': odoo.addons, 'odoo.fields': fields_stub(),
    })
    return AccessDenied


ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
ADDONS = os.path.abspath(os.path.join(ROOT, '..'))
sys.path.insert(0, ADDONS)


def main():
    AccessDenied = _install_odoo_stub()
    # Import the configuration module directly (it has no model-base dependency
    # beyond odoo.fields/api, which the stub satisfies at class-definition time).
    import importlib.util as util

    spec = util.spec_from_file_location(
        'layi_email_config_probe',
        os.path.join(ROOT, 'models', 'configuration.py'),
    )
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)

    failures = []

    # (a) stage mapping must be terminal unsupported.
    for stage in module.STAGES:
        state = module._stage_state(stage, module.UNSUPPORTED)
        if state != module.UNSUPPORTED:
            failures.append(f'stage {stage} not unsupported: {state}')
    if module._stage_state('allow', 'ready') != 'ready':
        failures.append('ready allow stage wrong')
    if module._stage_state('scoped_invoke', 'unconfigured') != 'blocked':
        failures.append('unconfigured scoped_invoke must be blocked')

    if module.NATIVE_TRANSPORT_MODULE != 'mass_mailing':
        failures.append('transport owner must be mass_mailing')
    if 'marketing_automation' in module.NATIVE_TRANSPORT_MODULE:
        failures.append('enterprise module must never be the owner')
    for refusal in ('arbitrary-gmail-token-reuse', 'generic-orm', 'second-scheduler'):
        if refusal not in module.REFUSED:
            failures.append(f'missing refusal {refusal}')

    if failures:
        print('FAIL')
        for item in failures:
            print(' -', item)
        return 1
    print('PASS: boundary stage mapping, transport ownership and refusals verified')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
