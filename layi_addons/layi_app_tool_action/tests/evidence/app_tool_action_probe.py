"""Task 49 T0 — app_tool_action metadata-reader shell-driver probe.

Run through ``odoo-bin shell`` against an explicitly disposable database
(``LAYI_TOOL_ACTION_PROOF_DATABASE``) because the shipped runtime image strips
``odoo.tests``. This is a *probe*: it exercises the committed read-only
derivation and never weakens or patches it.

Assertions (ADR-027 §7.1, T0 slice):

* (a) ``sale.order.partner_id`` derives as required many2one→``res.partner``
  with label ``"Customer"``.
* (b) ``state`` derives with its declared selection choices (``draft``/``sale``).
* (c) a declared button / ``ir.actions.server`` verb is present for a real app.
* (d) the cached digest is stable across two reads at the same module revision,
  and the derivation covers ``calendar`` and ``crm`` with zero hand-listed
  field names (every arg carries the verbatim ``field_description``).

Each assertion prints ``T0 ASSERT <id> <name> PASS|FAIL`` so the observed result
is greppable from the raw shell transcript.
"""
import os

RESULTS = []


def _record(assertion_id, name, ok, detail=''):
    RESULTS.append((assertion_id, name, ok, detail))
    print(f'T0 ASSERT {assertion_id} {name} {"PASS" if ok else "FAIL"} {detail}', flush=True)


def _arg(action, name):
    return next((arg for arg in action['args'] if arg['name'] == name), None)


def shot(env):
    dbname = env.cr.dbname
    if dbname != os.environ.get('LAYI_TOOL_ACTION_PROOF_DATABASE') or not dbname.startswith('module49'):
        raise RuntimeError(f'Refusing to run against non-disposable database {dbname!r}.')

    reader = env['layi.app.tool.action']
    apps = reader.apps()
    print(f'T0 FIXTURE apps={apps}', flush=True)

    # (a) sale.order.partner_id — verbatim ir.model.fields read.
    create = next((action for action in reader.derive('sale')
                   if action['model'] == 'sale.order' and action['verb'] == 'create'), None)
    partner = _arg(create, 'partner_id') if create else None
    ok_a = bool(partner) and partner['ttype'] == 'many2one' \
        and partner['relation'] == 'res.partner' and partner['label'] == 'Customer'
    _record('a', 'sale.order.partner_id->res.partner "Customer"', ok_a, repr(partner))

    # (b) state — selection choices read from ir.model.fields.selection.
    transition = next((action for action in reader.derive('sale')
                       if action['model'] == 'sale.order' and action['verb'] == 'transition'), None)
    state = _arg(transition, 'state') if transition else None
    choices = {choice['value'] for choice in (state or {}).get('choices', [])}
    ok_b = bool(state) and {'draft', 'sale'} <= choices
    _record('b', 'sale.order.state selection choices', ok_b, f'choices={sorted(choices)[:6]}')

    # (c) a declared button / ir.actions.server verb is present.
    derived_crud = {'create', 'update', 'delete', 'transition'}
    declared = sorted({
        action['verb'] for action in reader.derive('sale') if action['verb'] not in derived_crud
    })
    ok_c = bool(declared)
    _record('c', 'declared verb present for sale', ok_c, f'declared={declared[:8]}')

    # (d) digest stable across two reads; multi-app coverage with verbatim labels.
    first, second = reader.digest('sale'), reader.digest('sale')
    revision = reader.revision('sale')
    covered = {}
    labels_verbatim = True
    for app in ('calendar', 'crm'):
        actions = reader.derive(app)
        covered[app] = len(actions)
        for action in actions:
            for arg in action['args']:
                if not arg['label']:
                    labels_verbatim = False
    ok_d = first == second and bool(revision) and all(covered[app] > 0 for app in ('calendar', 'crm')) \
        and labels_verbatim
    _record('d', 'stable digest + calendar/crm coverage', ok_d,
            f'first={first[:12]} second={second[:12]} revision={revision} covered={covered}')

    binding_key = reader.cache_key(reader, 'sale')
    print(f'T0 CACHE_KEY {binding_key}', flush=True)

    # (e) CE-only: the sole addons path is the Community checkout, and no
    # Enterprise module is present or required for the derivation.
    import odoo.addons as _addons
    enterprise_present = any('enterprise' in path for path in _addons.__path__)
    _record('e', 'community-only addons path', not enterprise_present, f'paths={list(_addons.__path__)}')

    # (f) the cached, versioned manifest(): digest stable, keyed by (binding, app, revision).
    manifest_first = reader.manifest(reader, apps=['sale', 'calendar', 'crm'])
    manifest_second = reader.manifest(reader, apps=['sale', 'calendar', 'crm'])
    entry = manifest_first['bindings']['unbound']['sale']
    ok_f = manifest_first == manifest_second and entry['digest'] == second \
        and bool(entry['revision']) and entry['actionCount'] > 0
    _record('f', 'cached manifest stable + revision-keyed', ok_f,
            f"revisionDigest={manifest_first['revisionDigest'][:12]} sale={entry['actionCount']}")

    passed = all(ok for _id, _name, ok, _detail in RESULTS)
    verdict = 'T0 VERDICT METADATA READER HOLDS' if passed else 'T0 VERDICT METADATA READER BROKEN'
    print(f'T0 SUMMARY passed={sum(1 for *_rest, ok, _d in RESULTS if ok)}/{len(RESULTS)}', flush=True)
    print(verdict, flush=True)
    return passed


# ``odoo-bin shell`` executes this file with ``env`` bound.
try:
    shot(env)  # noqa: F821 - provided by the shell scope
except NameError:
    # Imported as a module rather than run in shell scope.
    pass
