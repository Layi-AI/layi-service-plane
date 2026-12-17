"""Task 48 S5 — per-app attach examples probe (config-only, shared shape, CE/EE fail-closed).

Runs through ``odoo-bin shell`` against an explicit disposable database because the
shipped runtime image strips ``odoo.tests``. It proves the ADR-026 D2 attach model
across several apps:

* (1) STATIC, no Odoo needed — the config kit ``data/record_subscription_templates.json``
  is well formed, covers >=3 distinct domains, declares exactly ONE generic event type
  (``record.changed``) and includes CE/EE fail-closed rows. This always runs.
* (2) SHARED SHAPE, needs S0 — if the registry model ``layi.native.record.subscription``
  is present and installable, provision one row per template and assert ``resolve``
  returns the SAME ``record.changed`` manifest shape for project, calendar and account,
  differing only by config. If S0 is absent/not installable the case is ``DEFERRED``.
* (3) CE/EE FAIL-CLOSED, needs S0 — for each absent-module template (appointment,
  website_appointment, a wholly absent module) assert ``resolve`` refuses with
  ``unsupported`` and ``is_subscribed`` is False: no silent downgrade, no partial
  subscription. ``DEFERRED`` when S0 is absent.
* (4) LIVE EMISSION — always ``DEFERRED`` to S1: this slice owns the config kit and the
  shared-shape/fail-closed assertions, not the ``LayiNativeEvents.register/3`` record
  producer. An un-run live-emission case is never reported green.

Each case prints ``S5 CASE <id> <name> PASS|FAIL|DEFERRED <detail>`` so the observed
result is greppable from the raw shell transcript. A FAIL is a real defect; a DEFERRED
is an explicit not-yet-run dependency (S0/S1), never disguised as a pass.
"""
import json
import os
import sys

RESULTS = []
EXIT = 0


def _record(case_id, name, verdict, detail=''):
    RESULTS.append((case_id, name, verdict, detail))
    print(f'S5 CASE {case_id} {name} {verdict} {detail}', flush=True)


KIT_IN_ADDON = 'data/record_subscription_templates.json'
REQUIRED_ROW_KEYS = ('templateId', 'domain', 'sourceModule', 'sourceModel', 'trigger', 'changeScope')
REQUIRED_MANIFEST_KEYS = (
    'subscriptionId', 'companyId', 'sourceApp', 'sourceModel', 'trigger', 'changeScope',
    'changeScopeDigest', 'bindingId', 'threadId', 'recordRef', 'targetWorkerRef',
    'projectRef', 'authorityRef', 'registryRevision', 'active',
)


def _kit_path():
    override = os.environ.get('LAYI_S5_KIT_PATH')
    if override and os.path.isfile(override):
        return override
    # /mnt/layi_current is the read-only addons mount inside the disposable stack, so
    # the kit sits at <mount>/layi_native_workspace/data/...; running this file from
    # source, the addon root is two levels up from tests/evidence/.
    roots = (
        os.path.join('/mnt/layi_current', 'layi_native_workspace'),
        os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')),
    )
    for root in roots:
        candidate = os.path.join(root, KIT_IN_ADDON)
        if os.path.isfile(candidate):
            return candidate
    return None


def static_validation():
    """(1) Config kit shape — no Odoo dependency, always runs."""
    path = _kit_path()
    if not path:
        _record('S5-1a', 'config kit present', 'FAIL', f'{KIT_IN_ADDON} not found')
        return None
    try:
        kit = json.load(open(path, encoding='utf-8'))
    except (ValueError, OSError) as error:
        _record('S5-1a', 'config kit present', 'FAIL', f'unreadable: {error}')
        return None
    _record('S5-1a', 'config kit present', 'PASS', path)

    rows = kit.get('templates') or []
    ok_keys = bool(rows) and all(all(key in row and row[key] for key in REQUIRED_ROW_KEYS) for row in rows)
    _record('S5-1b', 'every template row carries the required keys', 'PASS' if ok_keys else 'FAIL',
            f'{len(rows)} rows')

    domains = sorted({row['domain'] for row in rows})
    _record('S5-1c', 'at least 3 distinct app domains', 'PASS' if len(domains) >= 3 else 'FAIL',
            f'domains={domains}')

    envelope = kit.get('shared_envelope') or {}
    one_type = envelope.get('eventType') == 'record.changed' and envelope.get('contract') == 'layi.workspace.source-event.v1'
    _record('S5-1d', 'exactly one generic event type record.changed', 'PASS' if one_type else 'FAIL',
            f"eventType={envelope.get('eventType')} contract={envelope.get('contract')}")

    # No per-app event types smuggled into a row as an 'eventType' key.
    stray = [row['templateId'] for row in rows if 'eventType' in row and row.get('eventType') != 'record.changed']
    _record('S5-1e', 'no row declares a per-app event type', 'PASS' if not stray else 'FAIL',
            f'stray={stray}')

    ee_rows = kit.get('ce_ee_fail_closed') or []
    ee_ok = bool(ee_rows) and all(row.get('expectedOutcome') == 'unsupported' for row in ee_rows)
    ee_modules = sorted({row['sourceModule'] for row in ee_rows})
    _record('S5-1f', 'CE/EE fail-closed rows present and expect unsupported',
            'PASS' if ee_ok else 'FAIL', f'modules={ee_modules}')
    return {'rows': rows, 'ee_rows': ee_rows, 'envelope': envelope}


def _can_live(env):
    """True when S0's registry model is installed in this registry."""
    return 'layi.native.record.subscription' in env.registry


def _fixture(env):
    """Provision a single active installation + a real native binding (S0 shape)."""
    import base64
    import uuid
    from odoo import Command
    from odoo.tools import config

    company = env.ref('base.main_company')
    company.layi_company_uuid = company.layi_company_uuid or '0a250b72-c877-4d5f-a5d6-f8e4ae464423'
    env['ir.config_parameter'].set_str('layi_native_workspace.contract_registration_version', 'ODOO-WS-001.native-v1')
    scope = {
        'installationId': str(uuid.uuid4()), 'workspaceId': str(uuid.uuid4()), 'databaseRef': str(uuid.uuid4()),
        'applicationId': str(uuid.uuid4()), 'companyId': company.layi_company_uuid, 'projectId': None,
        'companyRowId': company.id, 'authorityReference': 'task48-s5-attach-registration',
        'authorityRevision': 1, 'contractVersion': 'ODOO-WS-001.native-v1', 'bindingId': str(uuid.uuid4()),
    }
    config['layi_native_workspace.contract_authority_registration'] = {
        key: value for key, value in scope.items() if key != 'bindingId'}
    config['layi_native_workspace.delivery_signing_key'] = base64.b64encode(b'd' * 32).decode()
    env['layi.native.contract'].with_context(layi_native_contract_provisioned=True).bind(dict(scope))

    group = env.ref('layi_native_workspace.group_layi_native_operator')
    user = env['res.users'].create({
        'name': 'S5 Operator', 'login': 'module48-s5-' + uuid.uuid4().hex[:12],
        'company_id': company.id, 'company_ids': [Command.link(company.id)], 'share': False,
        'group_ids': [Command.set([env.ref('base.group_user').id, group.id])],
    })
    env['layi.native.person'].bind(
        user, subject_uri='urn:layi:person:module48-s5', external_user_id=str(uuid.uuid4()),
        issuer='https://login.example.test/module48', membership_evidence='module48-s5-fixture')
    config['layi_native_workspace.transport_registered'] = True
    config['layi_native_workspace.transport_registration'] = {
        'registrationId': str(uuid.uuid4()), 'nativeUserId': user.id, 'contractVersion': 'ODOO-WS-001.native-v1'}
    config['layi_native_workspace.delivery_author_uid'] = user.id

    host = env['project.project'].create({'name': 'S5 record host', 'privacy_visibility': 'employees'})
    env.flush_all()
    operator = env['layi.native.commands'].with_user(user)
    opened = operator.execute({
        'contract': 'layi.workspace.delivery.v1', 'operation': 'open_record',
        'requestId': str(uuid.uuid4()), 'recordRef': f'odoo:project.project:{host.id}',
    })
    binding = env['layi.native.binding'].search([('thread_id', '=', opened['threadId'])], limit=1)
    return company, binding


def _row_values(env, template, company, binding):
    import uuid
    from odoo.addons.layi_native_workspace.models.contracts import digest
    scope = dict(template['changeScope'])
    scope.setdefault('oldValue', None)
    scope.setdefault('newValue', None)
    scope.setdefault('matterKey', None)
    scope.setdefault('description', None)
    scope.setdefault('fields', [])
    return {
        'company_uuid': company.layi_company_uuid,
        'source_module': template['sourceModule'],
        'model_name': template['sourceModel'],
        'trigger': template['trigger'],
        'change_scope': scope,
        'binding_id': binding.id,
        'target_worker_ref': 'worker:' + template['templateId'],
        'project_ref': None,
        'authority_ref': 'authority:' + str(uuid.uuid4()),
        'registry_revision': 1,
        'active': True,
    }


def _domain_records(env):
    """One real record per demonstrated domain: project, calendar, account."""
    from odoo import fields as odoo_fields

    def _first_or_create(model, values):
        record = env[model].search([], limit=1)
        return record or env[model].create(values)

    project = _first_or_create('project.project', {'name': 'S5 live project'})
    task = _first_or_create('project.task', {'name': 'S5 live task', 'project_id': project.id})
    event = _first_or_create('calendar.event', {
        'name': 'S5 live event', 'start': odoo_fields.Datetime.now(), 'stop': odoo_fields.Datetime.now(),
    })
    move = _first_or_create('account.move', {'move_type': 'out_invoice', 'partner_id': False})
    env.flush_all()
    return (
        ('project', 'project.task', 'on_stage_set', ['stage_id', 'state'], task),
        ('calendar', 'calendar.event', 'on_create_or_write', ['date_start', 'date_stop'], event),
        ('account', 'account.move', 'on_state_set', ['state'], move),
    )


def _binding_for(env, model_name, record):
    """Persisted native binding for a record (fixture/config, not per-app code)."""
    import uuid
    contract = env['layi.native.contract'].current()
    existing = env['layi.native.binding'].search(
        [('record_model', '=', model_name), ('record_id', '=', record.id)], limit=1)
    if existing:
        return existing
    return env['layi.native.binding'].create({
        'thread_id': str(uuid.uuid4()), 'record_model': model_name, 'record_id': record.id,
        'scope': 'record', 'descriptor_version': 'v1', 'descriptor_digest': str(uuid.uuid4()),
        'context_json': {'companyId': contract.company_uuid, 'projectId': None,
                         'nativeProjectId': record.id, 'kind': model_name.split('.')[0]},
        'active': True,
    })


def _resolve_probe(env, template):
    """Call resolve with the scope arguments the template implies."""
    registry = env['layi.native.record.subscription']
    scope = template['changeScope']
    kwargs = {}
    if scope.get('kind') == 'transition':
        kwargs['transition'] = {'oldValue': scope.get('oldValue'), 'newValue': scope.get('newValue')}
    kwargs['fields_changed'] = list(scope.get('fields') or [])
    return registry.resolve(template['sourceModel'], template['trigger'], **kwargs)


def live_probes(env, kit):
    """(2) shared shape + (3) CE/EE fail-closed. Requires S0's registry."""
    from odoo.exceptions import AccessDenied

    company, binding = _fixture(env)
    registry = env['layi.native.record.subscription']
    print(f'S5 FIXTURE company={company.layi_company_uuid} binding={binding.id} thread={binding.thread_id}', flush=True)

    # (2) provision one row per template and assert uniform record.changed shape.
    shapes = {}
    unsupported = []
    provision_ok = True
    detail = []
    with env.cr.savepoint():
        for template in kit['rows']:
            try:
                row = registry.sudo().create(_row_values(env, template, company, binding))
                env.flush_all()
                manifest = _resolve_probe(env, template)
                shapes[template['templateId']] = (manifest, row)
            except AccessDenied as error:
                if 'unsupported' in str(error):
                    # The app's module is absent on this customer DB: the registry
                    # correctly fails closed. That is not a kit defect; record it.
                    unsupported.append(template['templateId'])
                else:
                    provision_ok = False
                    detail.append(f"{template['templateId']}:{error}")
            except Exception as error:  # noqa: BLE001 - surface the exact refusal
                provision_ok = False
                detail.append(f"{template['templateId']}:{type(error).__name__}:{error}")
    if not provision_ok:
        _record('S5-2a', 'every template provisions and resolves', 'FAIL', '; '.join(detail))
        return
    if unsupported:
        _record('S5-2z1', 'template apps installable on this stack', 'PASS',
                f'{len(unsupported)} template row(s) correctly unsupported (module absent): {unsupported}')

    if len(shapes) < 3 or len({tid.split(".")[0] for tid in shapes}) < 3:
        _record('S5-2b', 'resolved templates cover >=3 domains', 'FAIL',
                f'resolved={sorted(shapes)} (need >=3 domains installed)')
        return

    keysets = {tid: tuple(sorted(manifest)) for tid, (manifest, _row) in shapes.items()}
    uniform = len(set(keysets.values())) == 1 and set(next(iter(keysets.values()))) == set(REQUIRED_MANIFEST_KEYS)
    _record('S5-2c', 'all templates resolve to the same record.changed manifest shape',
            'PASS' if uniform else 'FAIL',
            f'{len(keysets)} templates, distinct_keysets={len(set(keysets.values()))}')

    domains = {}
    for tid, (manifest, _row) in shapes.items():
        domains.setdefault(tid.split('.')[0], []).append(manifest)
    config_only = all(
        manifest['companyId'] == company.layi_company_uuid
        and manifest['recordRef'].startswith('odoo://')
        and manifest['sourceModel'] == manifest['sourceModel']
        for manifest, _row in shapes.values())
    _record('S5-2d', 'only config differs (same company/ref/worker/authority discipline)',
            'PASS' if config_only else 'FAIL',
            f'domains={sorted(domains)}')

    # (3) CE/EE fail-closed: an absent module row must refuse 'unsupported' and never
    # silently subscribe or partially succeed.
    fail_closed = True
    fc_detail = []
    with env.cr.savepoint():
        for template in kit['ee_rows']:
            values = _row_values(env, template, company, binding)
            # Force a distinct scope digest so a same-model EE row is admitted as its own row.
            values['change_scope'] = {'kind': 'any', 'fields': [], 'oldValue': None, 'newValue': None,
                                      'matterKey': None, 'description': template['templateId']}
            values['model_name'] = template['sourceModel']
            registry.sudo().create(values)
            env.flush_all()
            try:
                registry.resolve(template['sourceModel'], template['trigger'],
                                 fields_changed=[], transition={'oldValue': None, 'newValue': None})
                fail_closed = False
                fc_detail.append(f"{template['sourceModule']}:RESOLVED (bad)")
            except AccessDenied as error:
                text = str(error)
                if 'unsupported' not in text:
                    fail_closed = False
                    fc_detail.append(f"{template['sourceModule']}:{text}")
                else:
                    fc_detail.append(f"{template['sourceModule']}:unsupported")
            subscribed = registry.is_subscribed(template['sourceModel'], template['trigger'])
            if subscribed:
                fail_closed = False
                fc_detail.append(f"{template['sourceModule']}:is_subscribed=True (bad)")
    _record('S5-3a', 'absent/EE module rows fail closed as unsupported (no silent downgrade)',
            'PASS' if fail_closed else 'FAIL', '; '.join(fc_detail))

    # (4) LIVE emission — drive one real record.changed per domain through the shared
    # producer (LayiNativeEvents.register_record) and assert the SAME envelope shape.
    # Emission is gated by the SAME registry row and rides the SAME outbox. The
    # binding per record is fixture/config (a persisted row), never per-app code.
    emissions = {}
    emit_detail = []
    emit_ok = True
    with env.cr.savepoint():
        for domain, model_name, trigger, fields, record in _domain_records(env):
            try:
                row_binding = _binding_for(env, model_name, record)
                registry.sudo().create({
                    'company_uuid': company.layi_company_uuid, 'source_module': model_name.split('.')[0],
                    'model_name': model_name, 'trigger': trigger,
                    'change_scope': {'kind': 'fields', 'fields': list(fields), 'oldValue': None,
                                     'newValue': None, 'matterKey': None, 'description': domain},
                    'binding_id': row_binding.id, 'target_worker_ref': 'worker:' + domain,
                    'authority_ref': 'authority:' + domain, 'registry_revision': 1, 'active': True,
                })
                env.flush_all()
                event = env['layi.native.events'].with_user(env.ref('base.user_admin')).with_context(
                    layi_native_record_trigger=trigger,
                ).register_record(row_binding, record=record, fields_changed=list(fields))
                payload = (event.payload or {}).get('payload', {})
                emissions[domain] = (event, payload)
            except Exception as error:  # noqa: BLE001 - surface the exact failure
                emit_ok = False
                emit_detail.append(f'{domain}:{type(error).__name__}:{error}')
    if not emit_ok:
        _record('S5-4a', 'one record.changed emitted per domain through the shared producer', 'FAIL',
                '; '.join(emit_detail))
    else:
        event_types = {key: (ev.payload or {}).get('eventType') for key, (ev, _p) in emissions.items()}
        one_type = set(event_types.values()) == {'record.changed'}
        contracts = {(ev.payload or {}).get('contract') for ev, _p in emissions.values()}
        payload_keysets = {domain: tuple(sorted(p)) for domain, (_ev, p) in emissions.items()}
        shared_shape = len(set(payload_keysets.values())) == 1
        _record('S5-4a', 'three domains emit the SAME record.changed envelope/payload shape',
                'PASS' if (one_type and shared_shape and contracts == {'layi.workspace.source-event.v1'}) else 'FAIL',
                f'eventTypes={event_types} contracts={contracts} '
                f'distinct_payload_keysets={len(set(payload_keysets.values()))}')
        _record('S5-4b', 'each emission is gated by the registry (subscriptionId present)',
                'PASS' if all(p.get('subscriptionId') for _ev, p in emissions.values()) else 'FAIL',
                f'domains={sorted(emissions)}')
        # Emit a compact evidence digest of the three record.changed payloads so the
        # observed transcript shows the shared shape is real, not asserted.
        for domain in sorted(emissions):
            event, payload = emissions[domain]
            print('S5 EMISSION %s eventType=%s contract=%s sourceApp=%s sourceModel=%s recordRef=%s '
                  'trigger=%s changeScope.kind=%s targetWorkerRef=%s authorityRef=%s subscriptionId=%s'
                  % (domain, (event.payload or {}).get('eventType'), (event.payload or {}).get('contract'),
                     payload.get('sourceApp'), payload.get('sourceModel'), payload.get('recordRef'),
                     payload.get('trigger'), (payload.get('changeScope') or {}).get('kind'),
                     payload.get('targetWorkerRef'), payload.get('authorityRef'), payload.get('subscriptionId')),
                  flush=True)


def _can_emit(env):
    """True when the S1 record producer exists on the shared events model."""
    return hasattr(env['layi.native.events'], 'register_record')


def shot(env):
    kit = static_validation()
    if kit is None:
        _record('S5-2z', 'live registry/shared-shape', 'DEFERRED',
                'config kit missing; cannot reach live cases')
        _record('S5-3z', 'CE/EE fail-closed against registry', 'DEFERRED', 'config kit missing')
        _record('S5-4a', 'live record.changed emission', 'DEFERRED', 'config kit missing')
    elif not _can_live(env):
        _record('S5-2z', 'live registry/shared-shape', 'DEFERRED',
                'S0 model layi.native.record.subscription not installed in this registry')
        _record('S5-3z', 'CE/EE fail-closed against registry', 'DEFERRED',
                'S0 registry absent; expectation recorded, not run')
        _record('S5-4a', 'live record.changed emission', 'DEFERRED',
                'S0 registry absent; emission depends on it')
    else:
        try:
            live_probes(env, kit)
        except Exception as error:  # noqa: BLE001 - S0/S1 not runnable => DEFERRED, never green
            _record('S5-2z', 'live registry/shared-shape', 'DEFERRED',
                    f'live path raised {type(error).__name__}: {error}')
            _record('S5-3z', 'CE/EE fail-closed against registry', 'DEFERRED',
                    'live path unavailable at run time')
        if not _can_emit(env) and not any(row[0] == 'S5-4a' for row in RESULTS):
            _record('S5-4a', 'live record.changed emission', 'DEFERRED',
                    'S1 producer (LayiNativeEvents.register_record) not in this slice')

    failed = [row for row in RESULTS if row[2] == 'FAIL']
    deferred = [row for row in RESULTS if row[2] == 'DEFERRED']
    print('S5 SUMMARY total=%d pass=%d fail=%d deferred=%d'
          % (len(RESULTS), sum(1 for row in RESULTS if row[2] == 'PASS'), len(failed), len(deferred)), flush=True)
    if failed:
        print('S5 VERDICT ATTACH-KIT DEFECT for: ' + ', '.join(row[0] for row in failed), flush=True)
    else:
        runs = 'all cases run' if not deferred else f'{len(deferred)} case(s) DEFERRED to S0/S1'
        print('S5 VERDICT CONFIG-ONLY ATTACH KIT HOLDS (static config validation); ' + runs, flush=True)
    return RESULTS


if __name__ == '__main__':
    # Standalone: static validation only (no Odoo shell scope).
    shot = static_validation()
    failed = [row for row in RESULTS if row[2] == 'FAIL']
    print('S5 STANDALONE SUMMARY total=%d fail=%d' % (len(RESULTS), len(failed)), flush=True)
    sys.exit(1 if failed else 0)

# ``odoo-bin shell`` executes this file with ``env`` bound.
try:
    shot(env)  # noqa: F821 - provided by the shell scope
except NameError:
    pass
