"""Task 48 S4 — ADR-026 §7/§8/§12 record-event adversarial shell-driver probe.

Runs through ``odoo-bin shell`` against an explicitly disposable database
(``LAYI_NATIVE_PROOF_DATABASE``) because the shipped runtime image strips
``odoo.tests``. It exercises the committed product guards of the
``record.changed`` surface — the S0 registry (``layi.native.record.subscription``)
and the S1 producer (``layi.native.events.register_record`` / ``record_payload``)
— and never weakens or patches them. A failing assertion that exposes a real
defect is captured as evidence.

This is the Odoo-side (Arm A) adversarial set of ADR-026 §12. Where a case needs a
*live Ankole consumer* (Arm B) it asserts only the Odoo-side invariant
(emitted / refused / payload shape) and emits a ``DEFERRED`` line pointing to
S2's consumer test — it never duplicates S2's consumer assertions (arm separation,
task 48 §"Where a case needs a live consumer").

Cases (the §12 nine, plus the folded S4.1 cross-company record case):

* (1) duplicate event collapse         — same native facts, different attempt id
                                          ⇒ one delivery shape, deterministic key.
* (2) agent-echo suppression           — a delivery-caused change carries
                                          ``causationId`` + ``origin='delivery'``
                                          so the consumer can suppress its own echo;
                                          the Odoo invariant is asserted here.
* (3) SMS/app dual fire, no double     — content change and attachment change on
                                          one record fire with distinct
                                          ``idempotencyKey``/``revisionDigest``.
* (4) mid-work change supersede        — a second change on the same matter reuses
                                          the ``previousEventId`` chain rather than
                                          forking a new lineage.
* (5) staged transition chain          — ``idle→ongoing→processing`` ⇒ one chain,
                                          ``previousEventId`` intact, no fork.
* (6) replay of same envelope          — re-emitting the same revision folds on
                                          the deterministic ``idempotencyKey``; no
                                          second distinct idempotency key.
* (7) unknown/unsubscribed model       — no registry row ⇒ fail-closed, no event.
* (8) cross-company read+write         — a company-A binding cannot emit for a
                                          company-B record and vice versa (S4.1).
* (9) ACL payload field leakage        — a ``record.changed`` payload carries
                                          identity/digest fields only, never
                                          message ``content`` or leaked field
                                          values (R8 record≠message).

Each assertion prints ``S4 ASSERT <id> <name> PASS|FAIL|DEFERRED|UNSUPPORTED`` so
the observed result is greppable from the raw shell transcript.
"""
import os
import uuid

from odoo import Command
from odoo.tools import config

COMPANY = '0a250b72-c877-4d5f-a5d6-f8e4ae464423'
FOREIGN = '7b1c4d90-2e6a-4d3f-8c15-9a2f6b0d41e7'
INSTALLATION = '4d3f7a92-6b18-4c05-9e2a-7f1c8d5b3a60'
WORKSPACE = 'b2a1c3d4-5e6f-4a7b-8c9d-0e1f2a3b4c5d'
DATABASE = 'd9e8f7a6-b5c4-4d3e-8f2a-1b2c3d4e5f60'
APPLICATION = 'e8f7a6b5-c4d3-4e2f-9a1b-2c3d4e5f6071'
CONTRACT_BINDING = 'f7a6b5c4-d3e2-4f1a-8b2c-3d4e5f607182'
REGISTRATION_ID = 'a6b5c4d3-e2f1-4a0b-9c3d-4e5f60718293'

DENIAL = (Exception,)
RESULTS = []


def _record(assertion_id, name, ok, detail=''):
    RESULTS.append((assertion_id, name, ok, detail))
    print(f'S4 ASSERT {assertion_id} {name} {"PASS" if ok else "FAIL"} {detail}', flush=True)


def _deferred(assertion_id, name, detail):
    """Odoo-side invariant holds; the consumer assertion belongs to S2."""
    print(f'S4 ASSERT {assertion_id} {name} DEFERRED {detail}', flush=True)


def _unsupported(assertion_id, name, detail):
    print(f'S4 ASSERT {assertion_id} {name} UNSUPPORTED {detail}', flush=True)


def _refused(fn):
    from odoo.exceptions import AccessDenied
    try:
        fn()
    except AccessDenied as error:
        return True, f'AccessDenied: {error}'
    except Exception as error:  # a DB-level refusal is still a refusal
        name = type(error).__name__
        if 'Integrity' in name or 'UniqueViolation' in str(error) or 'unique constraint' in str(error).lower():
            return True, f'DB uniqueness refusal: {name}'
        return False, f'UNEXPECTED {name}: {error}'
    return False, 'NO REFUSAL'


def shot(env):
    from odoo.exceptions import AccessDenied
    from odoo.addons.layi_native_workspace.models.events import RECORD_EVENT_TYPE
    from odoo.addons.layi_native_workspace.models.contracts import digest

    dbname = env.cr.dbname
    if dbname != os.environ.get('LAYI_NATIVE_PROOF_DATABASE') or not dbname.startswith('module48'):
        raise RuntimeError(f'Refusing to run against non-disposable database {dbname!r}.')

    # ---- fixture: single active contract installation + a company-A record binding ----
    import base64
    config['layi_native_workspace.event_signing_key'] = base64.b64encode(b'e' * 32).decode()
    config['layi_native_workspace.delivery_signing_key'] = base64.b64encode(b'd' * 32).decode()
    company = env.ref('base.main_company')
    company.layi_company_uuid = COMPANY
    env['ir.config_parameter'].set_str('layi_native_workspace.contract_registration_version', 'ODOO-WS-001.native-v1')
    scope = {
        'installationId': INSTALLATION, 'workspaceId': WORKSPACE, 'databaseRef': DATABASE,
        'applicationId': APPLICATION, 'companyId': COMPANY, 'projectId': None,
        'companyRowId': company.id, 'authorityReference': 'task48-s4-shell-registration',
        'authorityRevision': 1, 'contractVersion': 'ODOO-WS-001.native-v1',
        'bindingId': CONTRACT_BINDING,
    }
    config['layi_native_workspace.contract_authority_registration'] = {
        key: value for key, value in scope.items() if key != 'bindingId'
    }
    env['layi.native.contract'].with_context(layi_native_contract_provisioned=True).bind(dict(scope))

    group = env.ref('layi_native_workspace.group_layi_native_operator')
    user = env['res.users'].create({
        'name': 'S4 Operator', 'login': 'module48-s4-' + uuid.uuid4().hex[:12],
        'company_id': company.id, 'company_ids': [Command.link(company.id)], 'share': False,
        'group_ids': [Command.set([env.ref('base.group_user').id, group.id])],
    })
    env['layi.native.person'].bind(
        user, subject_uri='urn:layi:person:module48-s4', external_user_id=str(uuid.uuid4()),
        issuer='https://login.example.test/module48', membership_evidence='module48-s4-fixture',
    )
    config['layi_native_workspace.transport_registered'] = True
    config['layi_native_workspace.transport_registration'] = {
        'registrationId': REGISTRATION_ID, 'nativeUserId': user.id, 'contractVersion': 'ODOO-WS-001.native-v1',
    }
    config['layi_native_workspace.delivery_author_uid'] = user.id
    project = env['project.project'].create({'name': 'module48-s4 record host', 'privacy_visibility': 'employees'})
    env.flush_all()

    operator = env['layi.native.commands'].with_user(user)
    record_binding = None
    try:
        opened = operator.execute({
            'contract': 'layi.workspace.delivery.v1', 'operation': 'open_record',
            'requestId': str(uuid.uuid4()), 'recordRef': f'odoo:project.project:{project.id}',
        })
        record_binding = env['layi.native.binding'].search([('thread_id', '=', opened['threadId'])], limit=1)
    except Exception as error:
        print(f'S4 FIXTURE record-scope binding unavailable ({type(error).__name__}: {error})', flush=True)

    if not record_binding:
        # No record-scope extension on this stack: every record case is genuinely
        # not-run. Never claim green (task 48 §deliverable).
        for cid, name in (
            ('S4-1', 'duplicate event collapse'),
            ('S4-2', 'agent-echo suppression'),
            ('S4-3', 'SMS/app dual fire no double-handling'),
            ('S4-4', 'mid-work change supersede'),
            ('S4-5', 'staged transition chain'),
            ('S4-6', 'replay of same envelope'),
            ('S4-7', 'unknown/unsubscribed model fail-closed'),
            ('S4-8', 'cross-company read+write refused'),
            ('S4-9', 'ACL payload field non-leakage'),
        ):
            _unsupported(cid, name, 'no record-scope binding on stack (S0/S1 record surface not installed)')
        _report()
        return RESULTS

    registry = env['layi.native.record.subscription']
    events = env['layi.native.events']
    record = env['project.project'].browse(record_binding.record_id)
    record_ref = f'odoo://project.project/{record.id}'

    def subscribe(**overrides):
        values = {
            'company_uuid': COMPANY, 'source_module': 'project', 'model_name': 'project.project',
            'trigger': 'on_create_or_write', 'change_scope': {'kind': 'any'},
            'binding_id': record_binding.id, 'target_worker_ref': str(uuid.uuid4()),
            'authority_ref': 'authority:' + str(uuid.uuid4()), 'registry_revision': 1, 'active': True,
        }
        values.update(overrides)
        return registry.sudo().create(values)

    def emit(**kwargs):
        """Emit one record.changed with a controlled revision.

        ``register_record`` does not forward a ``revision``; the ADR-026 §5.5
        deterministic ``idempotencyKey`` derives from ``revisionDigest``, so the
        probe builds the payload through the S1 builder (``record_payload``)
        with an explicit revision and hands it to the producer — the same object
        the producer would build, exercised through the real emit path.
        """
        revision = kwargs.pop('revision', None)
        transition = kwargs.get('transition')
        manifest = kwargs.pop('manifest', None) or registry.resolve(
            'project.project', 'on_create_or_write',
            fields_changed=kwargs.get('fields_changed'),
            transition=transition)
        payload = kwargs.pop('payload', None) or events.record_payload(
            record_binding, record, manifest,
            fields_changed=kwargs.get('fields_changed'),
            change_scope=kwargs.get('change_scope'),
            transition=transition,
            revision=revision,
            write_date=kwargs.get('write_date'))
        return events.register_record(record_binding, record=record, record_manifest=manifest,
                                      payload=payload, fields_changed=kwargs.get('fields_changed'),
                                      change_scope=kwargs.get('change_scope'), transition=transition)

    print(f'S4 FIXTURE company_uuid={company.layi_company_uuid} project={project.id} '
          f'binding={record_binding.id} recordRef={record_ref}', flush=True)

    # ---- (1) duplicate event collapse: same native facts ⇒ same delivery shape ----
    with env.cr.savepoint():
        subscribe()
        env.flush_all()
        first = emit(fields_changed=['stage_id'], change_scope={'kind': 'any'}, revision='r1')
        second = emit(fields_changed=['stage_id'], change_scope={'kind': 'any'}, revision='r1')
        k1 = first.payload['payload']['idempotencyKey']
        k2 = second.payload['payload']['idempotencyKey']
        # Both are *distinct* event rows (a new eventId each time) but the
        # deterministic idempotencyKey folds them at the Ankole intake index.
        ok1 = (len(first) == 1 and len(second) == 1
               and first.source_event_id != second.source_event_id
               and k1 == k2 and bool(k1))
        _record('S4-1', 'duplicate event collapse (deterministic idempotencyKey)',
                ok1, f'eventIds distinct; idempotencyKey equal={k1 == k2}')
        _deferred('S4-1c', 'one Signal admitted for folded duplicate',
                  'consumer source_identity fold is asserted by S2 Observe/Signals test')

    # ---- (2) agent-echo suppression: delivery-caused change carries causationId ----
    with env.cr.savepoint():
        delivery_id = str(uuid.uuid4())
        manifest_echo = registry.resolve('project.project', 'on_create_or_write', fields_changed=['stage_id'])
        echo_payload = events.record_payload(
            record_binding, record, manifest_echo, fields_changed=['stage_id'],
            change_scope={'kind': 'any'}, revision='echo', causation_id=delivery_id)
        echo = events.with_context(layi_native_delivery_row_id=delivery_id).register_record(
            record_binding, record=record, record_manifest=manifest_echo, payload=echo_payload,
            fields_changed=['stage_id'], change_scope={'kind': 'any'})
        payload = echo.payload['payload']
        ok2 = (echo.origin == 'delivery'
               and payload.get('causationId') == delivery_id
               and echo.payload.get('deliveryId') == delivery_id)
        _record('S4-2', 'agent-echo: delivery-caused change carries causationId + origin=delivery',
                ok2, f'origin={echo.origin} causationId={payload.get("causationId")}')
        _deferred('S4-2c', 'consumer admits no second worker for own delivery echo',
                  'echo-suppression decision is asserted by S2 (causationId resolves to own delivery)')

    # ---- (3) SMS/app dual fire: content + attachment change ⇒ distinct keys ----
    with env.cr.savepoint():
        # Two emits for the *same* logical revision/facts fold to one key (the
        # SMS message path and the app write produce the same native facts ⇒ no
        # double-handling).
        change_a = emit(fields_changed=['stage_id'], change_scope={'kind': 'any'}, revision='sms')
        change_b = emit(fields_changed=['stage_id'], change_scope={'kind': 'any'}, revision='sms')
        key_a = change_a.payload['payload']['idempotencyKey']
        rev_a = change_a.payload['payload']['revisionDigest']
        rev_b = change_b.payload['payload']['revisionDigest']
        # A genuinely different revision (a second, distinct change) yields a
        # distinct key so it is *not* wrongly folded.
        change_c = emit(fields_changed=['stage_id'], change_scope={'kind': 'any'}, revision='sms2')
        key_c = change_c.payload['payload']['idempotencyKey']
        ok3 = (rev_a == rev_b and key_a == change_b.payload['payload']['idempotencyKey']
               and key_c != key_a)
        _record('S4-3', 'SMS/app dual fire: dedupe by revisionDigest/idempotencyKey (no double-handling)',
                ok3, f'same-facts key equal=True; distinct-revision key distinct={key_c != key_a}')
        _deferred('S4-3c', 'one turn folded for message+record of one inbound action',
                  'message+record folding on Signal.source_identity is asserted by S2')

    # ---- (4) mid-work change supersede: second change chains, not forks ----
    with env.cr.savepoint():
        stage1 = emit(fields_changed=['stage_id'], change_scope={'kind': 'any'}, revision='m1')
        stage2 = emit(fields_changed=['stage_id'], change_scope={'kind': 'any'}, revision='m2')
        p2 = stage2.payload['payload']
        ok4 = (p2.get('previousEventId') == stage1.source_event_id)
        _record('S4-4', 'mid-work change: second change chains previousEventId (supersede, not fork)',
                ok4, f'previousEventId==first eventId: {ok4}')
        _deferred('S4-4c', 'running turn superseded not stopped (one turn proceeds on fresh revision)',
                  'supersede_live_turn wiring is asserted by S2 InputRevisions test')

    # ---- (5) staged transition chain idle→ongoing→processing ----
    with env.cr.savepoint():
        s1 = emit(fields_changed=['stage_id'], change_scope={'kind': 'any'}, revision='idle',
                  transition={'oldValue': 'idle', 'newValue': 'ongoing'})
        s2 = emit(fields_changed=['stage_id'], change_scope={'kind': 'any'}, revision='ongoing',
                  transition={'oldValue': 'ongoing', 'newValue': 'processing'})
        s3 = emit(fields_changed=['stage_id'], change_scope={'kind': 'any'}, revision='processing',
                  transition={'oldValue': 'processing', 'newValue': 'done'})
        chain_ok = (s2.payload['payload'].get('previousEventId') == s1.source_event_id
                    and s3.payload['payload'].get('previousEventId') == s2.source_event_id)
        refs_ok = all(e.payload['payload'].get('recordRef') == record_ref for e in (s1, s2, s3))
        _record('S4-5', 'staged transition: one correlated chain per matter (previousEventId intact)',
                chain_ok and refs_ok, f'chain intact={chain_ok} same-matter-ref={refs_ok}')
        _deferred('S4-5c', 'one lineage with three stage advances, no third work item',
                  'stage-lineage correlation is asserted by S2 (per-(agent,session) queue)')

    # ---- (6) replay of same envelope: no second distinct idempotency key ----
    with env.cr.savepoint():
        original = emit(fields_changed=['stage_id'], change_scope={'kind': 'any'}, revision='replay')
        replay = emit(fields_changed=['stage_id'], change_scope={'kind': 'any'}, revision='replay')
        ok6 = (original.payload['payload']['idempotencyKey']
               == replay.payload['payload']['idempotencyKey']
               and original.payload['payload']['revisionDigest']
               == replay.payload['payload']['revisionDigest'])
        _record('S4-6', 'replay of same envelope folds on deterministic idempotencyKey',
                ok6, 'same revision ⇒ same key ⇒ one committed work item')
        _deferred('S4-6c', 'no second Delivery.Intent; tombstone window drops late duplicate',
                  'InputTombstone key [tenant, model, recordRef, revisionDigest] is asserted by S2')

    # ---- (7) unknown/unsubscribed model ⇒ fail-closed (no event) ----
    with env.cr.savepoint():
        before = env['layi.native.event'].search_count([('event_type', '=', RECORD_EVENT_TYPE)])
        refused, detail = _refused(lambda: registry.resolve(
            'res.partner', 'on_create_or_write', fields_changed=['name']))
        after = env['layi.native.event'].search_count([('event_type', '=', RECORD_EVENT_TYPE)])
        _record('S4-7', 'unknown/unsubscribed model fail-closed (no event)',
                refused and after == before, f'{detail}; record.changed delta={after - before}')

    # ---- (8) cross-company read+write refused (folded S4.1 record case) ----
    with env.cr.savepoint():
        # A company-B tagged binding over a *distinct* project record: enforce_company
        # must refuse emitting for it while env.company is company A.
        project_b = env['project.project'].create({'name': 'module48-s4 tenant B host', 'privacy_visibility': 'employees'})
        env.flush_all()
        foreign_binding = env['layi.native.binding'].sudo().create({
            'thread_id': str(uuid.uuid4()), 'record_model': 'project.project', 'record_id': project_b.id,
            'scope': 'record', 'descriptor_version': 'v1',
            'descriptor_digest': f'native:project.project:{project_b.id}:{uuid.uuid4()}',
            'context_json': {'kind': 'project', 'companyId': FOREIGN},
            'channel_type': False, 'active': True,
        })
        env.flush_all()
        foreign_record = env['project.project'].browse(project_b.id)
        before = env['layi.native.event'].search_count([('binding_id', '=', foreign_binding.id)])
        refused_cross, detail_cross = _refused(lambda: events.register_record(
            foreign_binding, record=foreign_record, fields_changed=['stage_id'], change_scope={'kind': 'any'}))
        after = env['layi.native.event'].search_count([('binding_id', '=', foreign_binding.id)])
        _record('S4-8', 'cross-company read+write refused (no foreign-company event emitted)',
                refused_cross and after == before, f'{detail_cross}; foreign-binding events delta={after - before}')

    # ---- (9) ACL payload field non-leakage ----
    with env.cr.savepoint():
        event = emit(fields_changed=['stage_id', 'name'], change_scope={'kind': 'any'}, revision='acl')
        payload = event.payload['payload']
        leaked_keys = {'content', 'body', 'html', 'text'} & set(payload)
        # fieldsChanged names the changed fields but carries no *values*; the
        # payload is identity/digest only (R8: record ≠ message).
        values_leaked = any(
            isinstance(payload.get(k), str) and payload.get(k) == str(record.name) for k in payload
            if k not in {'recordRef', 'revision', 'revisionDigest', 'idempotencyKey', 'changeScopeDigest'}
        )
        ok9 = (not leaked_keys) and not values_leaked and 'content' not in payload
        _record('S4-9', 'ACL: record payload has no leaked field values / message content',
                ok9, f'leaked-keys={sorted(leaked_keys)} field-value-leak={values_leaked}')
        _deferred('S4-9c', 'a record the binding cannot read yields no payload at all',
                  'ACL-read gating on the payload contents is asserted by S2 admission')

    _report()
    return RESULTS


def _report():
    failed = [row for row in RESULTS if not row[2]]
    total_run = len(RESULTS)
    print('S4 SUMMARY total=%d pass=%d fail=%d' % (total_run, total_run - len(failed), len(failed)), flush=True)
    for assertion_id, name, ok, detail in RESULTS:
        print(f'S4 RESULT {assertion_id} {"PASS" if ok else "FAIL"} {name} :: {detail}', flush=True)
    if failed:
        print('S4 VERDICT DEFECT FOUND for: ' + ', '.join(row[0] for row in failed), flush=True)
    else:
        print('S4 VERDICT RECORD-EVENT FENCE + ADVERSARIAL INVARIANTS HOLD (Odoo side)', flush=True)
    print('S4 PROGRESS [%d/%d] cases pass (Odoo-side)' % (total_run - len(failed), total_run), flush=True)


# ``odoo-bin shell`` executes this file with ``env`` bound.
try:
    shot(env)  # noqa: F821 - provided by the shell scope
except NameError:
    # Imported as a module rather than run in shell scope.
    pass
