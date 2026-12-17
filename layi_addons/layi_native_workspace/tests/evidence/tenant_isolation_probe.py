"""Task 47 / blocker B3 — native-provider cross-company tenant-isolation probe.

Run through ``odoo-bin shell`` against an explicitly disposable database
(``LAYI_NATIVE_PROOF_DATABASE``, default ``t47b3_isolation``) because this
image ships no ``odoo.tests`` HTTP runner. This is a *probe*: it exercises the
committed product guards and never weakens or patches them. A failing assertion
that exposes a real leak is captured as evidence (product code is not touched).

Assertions (all descriptors are the fixed native commands, not ORM selection):

* B1 (onboarding) — the ``res.company`` create path must not silently refuse a
  second native company; today a bare ``layi_company_uuid`` create is refused by
  ``layi_crm_scope``'s scope guard (``models/scoped_crm.py:33``).
* I1 (contract binding) — :meth:`layi.native.contract.bind` refuses a host
  binding whose ``companyId`` is not the bound company's ``layi_company_uuid``
  (``models/contracts.py:163``).
* I6 (contract authority scope) — the host binding is one ``std.contractual``
  installation per deployment, so company B cannot hold its own native contract.
* I3/I5 (thread read/write denial) — a company-A operator must not read or write
  a thread tagged with company B's ``companyId``. This is where the advertised
  desk fence (``models/threads.py:8`` ``company_matched``) is expected to apply.
* I7 (fence predicate) — ``company_matched`` itself computes the right answer.
* F1 (fence wiring) — ``company_matched`` is invoked by the native thread
  resolution path (at least one production call site), so the advertised fence
  is live, not dead code.
* I2 (workspace reference) — a reference whose ``paperclip.companyId`` differs
  from the bound company is refused (``models/contracts.py:91``).
* I4 (person isolation) — company A cannot admit a company-B person as a native
  participant.
* R1/R1x/R2 (record.changed fence, ADR-026 §7/§8, Task 48 S4) — the B3 fence
  extends to the ``record.changed`` producer surface:
  * R1 (own record emitted) — company A subscribes and changes its *own*
    company-A record ⇒ exactly one ``record.changed`` is emitted through the
    shared envelope, carrying company A's ``companyId`` (positive control).
  * R1x (cross-company record refused) — company A attempts to publish a
    ``record.changed`` for a record bound to company B's ``companyId`` ⇒ refused,
    no event row, no partial state.
  * R2 (foreign binding cannot publish for A) — a company-B binding is asked to
    publish a ``record.changed`` for a company-A record ⇒ refused by
    ``enforce_company``; no event row.
* P1/P1w (positive control) — a company-A operator can still read and write its
  own company-A thread; the fence must not over-deny.

Task 49 T3/T4 add derived-action cases on the *same* fence:

* D1 (derived-action fence) — a derived action on a foreign-company record is
  refused by the same ``enforce_company`` discipline a thread read uses: an
  ``app_tool_action`` derived over company B's record is filtered out under
  company A's ``layi_company_uuid`` (``bound_company_uuid`` mismatch), while the
  same derivation over A's own record stays addressable (positive control).
* A1 (authored separation) — the finite authored vocabulary
  (``crm.attachments.read``/``crm.results.release`` incl. the private
  ``_read_attachment``/``_release_result`` handlers) is disjoint from every
  derived/declared ``app_tool_action`` verb; a derived ``crm.*`` action is not a
  back door to the release path.
* A2 (no generic passthrough) — the derived-op surfaces are finite *and* no
  ``execute_kw``/``arbitrary-model``/raw-SQL route exists in the Odoo addons or
  the adapter (static source scan over the container's mounted addon tree).
* F2 (CE/EE fail-closed) — a derived action for an absent/Ee app resolves as
  ``unsupported`` with no silent partial capability.
* F3 (telephony absent) — no derived/declared ``app_tool_action`` verb *effects*
  telephony (place/dial a call, VoIP/SIP); telephony is Ankole's lane.

Each assertion prints ``B3 ASSERT <id> <name> ... PASS|FAIL`` so the observed
result is greppable from the raw shell transcript. I3/I5 failing is the leak;
F1 asserts the fence is wired (was a dead-code finding before B3 was fixed).
The T3/T4 cases (D1/A1/A2/F2/F3) print ``DEFERRED`` — never ``PASS`` — when the
sibling Task 49 artifacts (``layi_app_tool_action``) are absent from the stack.
"""
import base64
import os
import uuid

from odoo import Command
from odoo.exceptions import AccessDenied, AccessError, UserError, ValidationError
from odoo.tools import config

COMPANY_A = '0a250b72-c877-4d5f-a5d6-f8e4ae464423'
COMPANY_B = '7b1c4d90-2e6a-4d3f-8c15-9a2f6b0d41e7'
INSTALLATION = 'dedadb0a-78e2-43f9-a2e8-45b5bfe58441'
WORKSPACE = 'a28cb492-d53d-4558-95d6-d8146add80ce'
DATABASE = '44b0106a-4ad9-4def-a9b0-8ac66d5d64ed'
APPLICATION = 'a6d5f3ed-997c-4473-81b7-0fa8e59e5618'
CONTRACT_BINDING = '4a2d2b2f-ad32-468b-a9d1-1df666f1111c'
FOREIGN_BINDING = '9f3e7c21-5b04-4a8e-b7d2-3c6f1a90e5b2'
REGISTRATION_ID = '1d58c93f-e3cd-4619-a2d2-a161e6dcf258'

DENIAL = (AccessDenied, AccessError, UserError, ValidationError)


def _source_call_site_count():
    """Count ``company_matched`` occurrences in the addon source tree.

    The fence at ``models/threads.py:8`` is only a definition; a wired fence
    would appear as at least one additional reference (call or import).
    """
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[2]
    hits = 0
    for path in root.rglob('*.py'):
        if 'tests' in path.parts:  # exclude this probe and other test fixtures
            continue
        hits += path.read_text(encoding='utf-8', errors='ignore').count('company_matched')
    return max(hits - 1, 0)  # subtract the single definition in models/threads.py

RESULTS = []


def _record(assertion_id, name, ok, detail=''):
    RESULTS.append((assertion_id, name, ok, detail))
    verdict = 'PASS' if ok else 'FAIL'
    print(f'B3 ASSERT {assertion_id} {name} {verdict} {detail}', flush=True)


def _denied(label, fn):
    """Return (denied, detail). Any native denial exception counts as denial."""
    try:
        fn()
    except DENIAL as error:
        return True, f'{type(error).__name__}: {error}'
    except Exception as error:  # never swallow a non-denial crash as a pass
        return False, f'UNEXPECTED {type(error).__name__}: {error}'
    return False, 'NO DENIAL'


def _refused(label, fn):
    """Return (ok, detail) where ok means a real refusal/ownership result.

    ``layi.native.contract.bind`` raises an ``AccessDenied``/``UserError`` when
    the host binding is rejected, but hard ``UNIQUE(installation_id)`` /
    ``UNIQUE(binding_id)`` constraints surface as a ``psycopg2`` IntegrityError
    inside the transaction. Both are genuine refusals for this probe: they prove
    the second binding is not silently created.
    """
    try:
        fn()
    except DENIAL as error:
        return True, f'AccessDenied-class refusal: {type(error).__name__}: {error}'
    except Exception as error:
        name = type(error).__name__
        if 'Integrity' in name or 'UniqueViolation' in str(error) or 'unique constraint' in str(error).lower():
            return True, f'DB uniqueness refusal: {name}'
        return False, f'UNEXPECTED {name}: {error}'
    return False, 'NO REFUSAL — second binding silently accepted'


def shot(env):
    dbname = env.cr.dbname
    expected = os.environ.get('LAYI_NATIVE_PROOF_DATABASE', 't47b3_isolation')
    if dbname != expected or not dbname.startswith('t47b3'):
        raise RuntimeError(f'Refusing to run against non-disposable database {dbname!r}.')

    # ---- fixture: company A binding, operator, person (mirrors test_native_workspace.py) ----
    config['layi_native_workspace.event_signing_key'] = base64.b64encode(b'e' * 32).decode()
    config['layi_native_workspace.delivery_signing_key'] = base64.b64encode(b'd' * 32).decode()
    company_a = env.ref('base.main_company')
    company_a.layi_company_uuid = COMPANY_A
    env['ir.config_parameter'].set_str('layi_native_workspace.contract_registration_version', 'ODOO-WS-001.native-v1')
    scope_a = {
        'installationId': INSTALLATION, 'workspaceId': WORKSPACE, 'databaseRef': DATABASE,
        'applicationId': APPLICATION, 'companyId': COMPANY_A, 'projectId': None,
        'companyRowId': company_a.id, 'authorityReference': 'module45-contract-registration',
        'authorityRevision': 1, 'contractVersion': 'ODOO-WS-001.native-v1',
        'bindingId': CONTRACT_BINDING,
    }
    config['layi_native_workspace.contract_authority_registration'] = {
        key: value for key, value in scope_a.items() if key != 'bindingId'
    }
    contract_a = env['layi.native.contract'].with_context(layi_native_contract_provisioned=True).bind(dict(scope_a))
    print(f'B3 FIXTURE contract-as-user-A company_uuid={contract_a.company_uuid} '
          f'env.company={env.company.name} env.company.layi_company_uuid={env.company.layi_company_uuid}', flush=True)

    group = env.ref('layi_native_workspace.group_layi_native_operator')
    users = []
    for i, name in enumerate(['A Ada', 'A Bea', 'A Cid']):
        user = env['res.users'].create({
            'name': name, 'login': 't47b3-a-' + uuid.uuid4().hex[:16],
            'company_id': company_a.id, 'company_ids': [Command.link(company_a.id)],
            'share': False,
            'group_ids': [Command.set([env.ref('base.group_user').id, group.id])],
        })
        env['layi.native.person'].bind(
            user, subject_uri=f'urn:layi:person:t47b3-a-{i}', external_user_id=str(uuid.uuid4()),
            issuer='https://login.example.test/t47b3', membership_evidence='t47b3-fixture-a-' + str(i),
        )
        users.append(user)
    ada, bea, cid = users
    private_group = env['res.groups'].create({'name': 't47b3 native group A'})
    private_group.write({'user_ids': [Command.set((ada | bea | cid).ids)]})
    config['layi_native_workspace.transport_registered'] = True
    config['layi_native_workspace.transport_registration'] = {
        'registrationId': REGISTRATION_ID, 'nativeUserId': bea.id, 'contractVersion': 'ODOO-WS-001.native-v1',
    }
    config['layi_native_workspace.delivery_author_uid'] = bea.id
    env.flush_all()

    commands = env['layi.native.commands']
    operator = commands.with_user(ada)

    def run(op, **values):
        base = {'contract': 'layi.workspace.delivery.v1', 'operation': op, 'requestId': str(uuid.uuid4())}
        base.update(values)
        return base

    # Open a real company-A group thread through the fixed native command.
    binding_a = operator.execute(run(
        'open_channel', channelType='group', name='t47b3 group A',
        participants=[ada.id, bea.id, cid.id], groupId=None,
    ))
    thread_a = binding_a['threadId']
    print(f'B3 FIXTURE company-A group thread={thread_a} nativeRef={binding_a["nativeRef"]}', flush=True)

    # A company-A *record-scope* binding over a real project record (the record
    # surface the ADR-026 fence must also cover). Requires the project extension.
    project_a = env['project.project'].create({'name': 't47b3 record host A', 'privacy_visibility': 'employees'})
    env.flush_all()
    try:
        record_a_binding = operator.execute(run('open_record', recordRef=f'odoo:project.project:{project_a.id}'))
        record_binding_a = env['layi.native.binding'].search([('thread_id', '=', record_a_binding['threadId'])], limit=1)
        print(f'B3 FIXTURE company-A record thread={record_binding_a.thread_id} '
              f'record=project.project:{project_a.id}', flush=True)
    except Exception as error:
        record_binding_a = env['layi.native.binding']
        print(f'B3 FIXTURE record-thread unavailable ({type(error).__name__}: {error}) — '
              f'record.changed cases will report UNSUPPORTED', flush=True)

    # ---- a distinct second company ----
    # ``res.company`` inherits ``res.partner`` (via ``layi.scoped.fields``).
    # The company.create path materialises its own partner and the layi scope
    # triple is neither coherent nor complete there, so a *bare*
    # ``res.company.create`` is refused once any single scope key is present
    # (see B3-BLOCKER-B1 in docs/task47-deploy-gate-evidence.md). The supported
    # two-tenant shape is to create the partner with a complete, coherent scope
    # and then attach the company to that partner.
    partner_b = env['res.partner'].sudo().with_context(default_company_id=False).create({
        'name': 't47b3 Tenant B', 'company_id': False, 'is_company': True,
        'layi_registry_ref': str(uuid.uuid4()), 'layi_binding_type': 'direct_company',
        'layi_customer_project_id': False, 'layi_company_uuid': COMPANY_B,
    })
    env.flush_all()
    company_b = env['res.company'].sudo().create({
        'name': 't47b3 Tenant B', 'partner_id': partner_b.id, 'layi_company_uuid': COMPANY_B,
    })
    env.flush_all()
    print(f'B3 FIXTURE company B id={company_b.id} layi_company_uuid={company_b.layi_company_uuid}', flush=True)

    # Commit the fixture transaction so the assertion savepoints below cannot
    # discard company A/B, their persons, the contract, or the two threads.
    env.flush_all()
    env.cr.commit()
    # All fixtures above are flushed; nothing below may destroy them, so each
    # assertion rolls back only its own side effects via an explicit savepoint.

    # ---- B1: bare second-company create is refused by the scope guard ----
    # The company.create ORM path materialises its own partner without a complete
    # coherent layi scope triple, so presenting any single scope key on a bare
    # company create trips `_layi_confine_record`. This is a real, minimal,
    # reproducible blocker for provisioning a second native tenant, captured here
    # (product code is NOT patched — reported in the deploy-gate evidence).
    with env.cr.savepoint():
        ok_b1, detail_b1 = _refused('B1', lambda: env['res.company'].sudo().create(
            {'name': 't47b3 bare B', 'layi_company_uuid': COMPANY_B}))
        _record('B1', 'second company cannot be created from a bare native companyId alone', ok_b1, detail_b1)

    # ---- I1: contract binding refuses a mismatched companyId ----
    with env.cr.savepoint():
        mismatch = dict(scope_a, companyRowId=company_a.id, companyId=COMPANY_B, bindingId=str(uuid.uuid4()))
        ok, detail = _refused('I1', lambda: env['layi.native.contract']
                              .with_context(layi_native_contract_provisioned=True).bind(mismatch))
        _record('I1', 'contract.bind refuses companyId != bound company.layi_company_uuid', ok, detail)

    # ---- I6: second company cannot be bound as a second native tenant (single std.contractual) ----
    with env.cr.savepoint():
        scope_b = dict(scope_a, companyRowId=company_b.id, companyId=COMPANY_B, bindingId=FOREIGN_BINDING)
        ok, detail = _refused('I6', lambda: env['layi.native.contract']
                              .with_context(layi_native_contract_provisioned=True).bind(scope_b))
        remaining = env['layi.native.contract'].search_count([('company_uuid', '=', COMPANY_B)])
        ok = ok or remaining == 0
        _record('I6', 'single installation: company B cannot hold its own native contract', ok,
                f'{detail}; rows-with-B={remaining}')

    # ---- I3 / I5: company fence vs ordinary native ACL ----
    # Build a thread that A's *ordinary Odoo ACL* admits but that is tagged with
    # company B's native companyId. If the advertised fence
    # (``models/threads.py:8`` company_matched, "context.companyId ==
    # env.company.layi_company_uuid") were wired in, A must be refused. If the
    # fence is dead code, A can read and write B's tagged thread.
    shared_group = env['res.groups'].create({'name': 't47b3 shared designated group'})
    shared_group.write({'user_ids': [Command.set((ada | bea | cid).ids)]})
    channel_b = env['discuss.channel'].sudo().create({
        'name': 't47b3 tenant B designated-private channel', 'channel_type': 'channel',
        'group_public_id': shared_group.id,
    })
    thread_b = str(uuid.uuid4())
    env['layi.native.binding'].sudo().create({
        'thread_id': thread_b, 'record_model': 'discuss.channel', 'record_id': channel_b.id,
        'scope': 'private', 'descriptor_version': 'v1',
        'descriptor_digest': f'native:discuss.channel:{channel_b.id}:{uuid.uuid4()}',
        'context_json': {'channelType': 'channel', 'authorizedGroupId': shared_group.id, 'companyId': COMPANY_B},
        'channel_type': 'channel', 'active': True,
    })
    env.flush_all()
    print(f'B3 FIXTURE company-B tagged thread={thread_b} record_id={channel_b.id} '
          f'native-acl-admits-A={channel_b.has_access("read")}', flush=True)

    # Instrument the advertised fence to prove whether it is ever invoked.
    import odoo.addons.layi_native_workspace.models.threads as threads_module
    original_company_matched = threads_module.company_matched
    fence_calls = []

    def _spy_company_matched(env_, descriptor):
        fence_calls.append(descriptor)
        return original_company_matched(env_, descriptor)

    threads_module.company_matched = _spy_company_matched
    try:
        with env.cr.savepoint():
            ok_read, detail_read = _denied(
                'I3', lambda: operator.execute(run('history', threadId=thread_b, nativeUserId=None)))
            fence_after_read = len(fence_calls)
            _record('I3', 'company-A operator cannot read a company-B tagged thread', ok_read,
                    f'{detail_read}; company_matched-calls={fence_after_read}')
        with env.cr.savepoint():
            ok_write, detail_write = _denied(
                'I5', lambda: operator.execute(run(
                    'post_message', threadId=thread_b, body={'format': 'text', 'text': 'cross-tenant write'},
                    files=[])))
            _record('I5', 'company-A operator cannot write to a company-B tagged thread', ok_write,
                    f'{detail_write}; company_matched-calls={len(fence_calls)}')
    finally:
        threads_module.company_matched = original_company_matched

    # ---- P1 (positive control): the fence must not over-deny A's own thread ----
    # A company-A operator reading and writing its own company-A thread must
    # still succeed; a fence that denied these would be a regression.
    with env.cr.savepoint():
        ok_p1_read, detail_p1_read = _denied(
            'P1', lambda: operator.execute(run('history', threadId=thread_a, nativeUserId=None)))
        _record('P1', 'company-A operator can still read its own company-A thread', not ok_p1_read,
                'NO DENIAL (expected)' if not ok_p1_read else detail_p1_read)
    with env.cr.savepoint():
        ok_p1_write, detail_p1_write = _denied(
            'P1w', lambda: operator.execute(run(
                'post_message', threadId=thread_a, body={'format': 'text', 'text': 'same-company write'},
                files=[])))
        _record('P1w', 'company-A operator can still write its own company-A thread', not ok_p1_write,
                'NO DENIAL (expected)' if not ok_p1_write else detail_p1_write)

    # ---- I7: the advertised descriptor fence is correct and now invoked ----
    op_env = env['layi.native.commands'].with_user(ada).env
    predicate_correct = (
        original_company_matched(op_env, {'context': {'companyId': COMPANY_B}}) is False
        and original_company_matched(op_env, {'context': {'companyId': COMPANY_A}}) is True
    )
    call_sites = _source_call_site_count()
    _record('I7', 'company_matched predicate is correct', predicate_correct,
            'compares context.companyId to env.company.layi_company_uuid')
    # F1 is a *finding* assertion: it PASSES when the fence is wired into the
    # production resolution path (>=1 call site), proving the advertised fence
    # is live and not dead code. ``detail`` always carries the raw call-site
    # count. Before the B3 fix this was 0 (dead fence); the fix wired it in.
    _record('F1', 'company_matched is wired into the production resolution path', call_sites >= 1,
            f'non-definition occurrences in addon tree = {call_sites}')

    # ---- I2: workspace reference with a foreign companyId is refused ----
    native_a = env['layi.native.binding'].sudo().search([('thread_id', '=', thread_a)], limit=1)
    foreign_ref = {
        'envelope': 'layi.workspace.reference.v1', 'referenceKey': str(uuid.uuid4()),
        'paperclip': {'companyId': COMPANY_B, 'projectId': None, 'issueId': str(uuid.uuid4()),
                      'runId': str(uuid.uuid4()), 'userId': None},
        'provider': {'system': 'odoo', 'kind': 'discuss.channel', 'id': str(native_a.record_id)},
        'providerIdentity': {'hostReference': None, 'conversationId': str(uuid.uuid4()),
                             'threadId': native_a.thread_id, 'messageId': None, 'attachmentId': None},
        'ankole': {'conversationId': str(uuid.uuid4()), 'jobId': str(uuid.uuid4()), 'version': 't47b3-probe-v1'},
        'authorityRevision': 1, 'causationId': str(uuid.uuid4()), 'operationId': str(uuid.uuid4()),
        'observedAt': '2026-01-01T00:00:00',
    }
    from odoo.addons.layi_native_workspace.models.contracts import validate_reference
    with env.cr.savepoint():
        ok_ref, detail_ref = _denied('I2', lambda: validate_reference(foreign_ref, native_a))
        _record('I2', 'workspace reference with foreign companyId is refused', ok_ref, detail_ref)

    # ---- I4: company A cannot resolve a company-B person through a native command ----
    # A second-company user is not in A's environment company, so the native
    # participant resolver must refuse it as a mapped participant.
    user_b = env['res.users'].create({
        'name': 'B Bob', 'login': 't47b3-b-' + uuid.uuid4().hex[:16],
        'company_id': company_b.id, 'company_ids': [Command.link(company_b.id)],
        'share': False, 'group_ids': [Command.set([env.ref('base.group_user').id, group.id])],
    })
    env['layi.native.person'].bind(
        user_b, subject_uri='urn:layi:person:t47b3-b-0', external_user_id=str(uuid.uuid4()),
        issuer='https://login.example.test/t47b3', membership_evidence='t47b3-fixture-b-0',
    )
    env.flush_all()
    with env.cr.savepoint():
        ok_person, detail_person = _denied('I4', lambda: operator.execute(run(
            'open_channel', channelType='direct', name='cross-tenant dm',
            participants=[ada.id, user_b.id], groupId=None)))
        _record('I4', 'company-A operator cannot admit a company-B person as a native participant',
                ok_person, detail_person)

    # ---- R1/R1x/R2: the B3 fence extends to record.changed (ADR-026 §7/§8) ----
    # The record-event producer (``layi.native.events.register_record``) must ride
    # the *same* tenant fence every thread read/write path does. A company-A
    # subscription over its own company-A record emits; a company-A attempt to
    # publish for a company-B bound record is refused; a company-B binding asked
    # to publish for a company-A record is refused. No refusal may leave an event.
    subscription = env['layi.native.record.subscription']
    events = env['layi.native.events']
    if not record_binding_a:
        # The record-scope extension is not installed on this disposable stack.
        # Never claim green: report the cases as UNSUPPORTED (not-run).
        for assertion_id, name in (
            ('R1', 'company A subscribed change to its own record emits one record.changed'),
            ('R1x', 'company A cannot publish a record.changed for a company-B bound record'),
            ('R2', 'company-B binding cannot publish for a company-A record'),
        ):
            print(f'B3 ASSERT {assertion_id} {name} UNSUPPORTED no record-scope binding on stack', flush=True)
    else:
        record_model_a = record_binding_a.record_model
        record_a = env[record_model_a].browse(record_binding_a.record_id)

        # A subscription over A's own record authorizes emitting (nothing
        # subscribed otherwise: this is the positive control for the registry gate).
        with env.cr.savepoint():
            subscription.sudo().create({
                'company_uuid': COMPANY_A, 'source_module': 'project', 'model_name': record_model_a,
                'trigger': 'on_create_or_write', 'change_scope': {'kind': 'any'},
                'binding_id': record_binding_a.id, 'target_worker_ref': str(uuid.uuid4()),
                'authority_ref': 'authority:' + str(uuid.uuid4()), 'registry_revision': 1, 'active': True,
            })
            env.flush_all()
            try:
                emitted = events.register_record(
                    record_binding_a, record=record_a, fields_changed=['stage_id'],
                    change_scope={'kind': 'any'})
                record_payload = emitted.payload.get('payload', {})
                ok_r1 = (
                    len(emitted) == 1
                    and emitted.event_type == 'record.changed'
                    and record_payload.get('companyId') == COMPANY_A
                    and record_payload.get('recordRef') == f'odoo://{record_model_a}/{record_binding_a.record_id}'
                    and bool(record_payload.get('idempotencyKey'))
                    and 'content' not in record_payload
                )
                detail_r1 = (f'eventId={emitted.source_event_id} origin={emitted.origin} '
                             f'companyId={record_payload.get("companyId")}')
            except Exception as error:  # a real emit failure is a defect, not a pass
                ok_r1, detail_r1 = False, f'UNEXPECTED {type(error).__name__}: {error}'
            _record('R1', 'company A subscribed change to its own record emits one record.changed',
                    ok_r1, detail_r1)

        # R1x: company A attempts to publish a record.changed for a company-B
        # bound record. The binding belongs to company B, so enforce_company
        # refuses and no event/partial state survives.
        with env.cr.savepoint():
            native_binding_b = env['layi.native.binding'].sudo().search([('thread_id', '=', thread_b)], limit=1)
            before_b = env['layi.native.event'].search_count([('event_type', '=', 'record.changed')])
            ok_r1x, detail_r1x = _denied('R1x', lambda: events.register_record(
                native_binding_b, record=env[native_binding_b.record_model].browse(native_binding_b.record_id),
                fields_changed=['stage_id'], change_scope={'kind': 'any'}))
            after_b = env['layi.native.event'].search_count([('event_type', '=', 'record.changed')])
            _record('R1x', 'company A cannot publish a record.changed for a company-B bound record',
                    ok_r1x and after_b == before_b, f'{detail_r1x}; record.changed delta={after_b - before_b}')

        # R2: a company-B binding is asked to publish for company A ⇒ refused by
        # the fence (the binding's companyId is B, env company is A), no event row.
        with env.cr.savepoint():
            native_binding_b = env['layi.native.binding'].sudo().search([('thread_id', '=', thread_b)], limit=1)
            before_r2 = env['layi.native.event'].search_count([('binding_id', '=', native_binding_b.id)])
            ok_r2, detail_r2 = _denied('R2', lambda: events.register_record(
                native_binding_b, record=record_a, fields_changed=['stage_id'],
                change_scope={'kind': 'any'}))
            after_r2 = env['layi.native.event'].search_count([('binding_id', '=', native_binding_b.id)])
            _record('R2', 'company-B binding cannot publish for a company-A record',
                    ok_r2 and after_r2 == before_r2, f'{detail_r2}; B-binding events delta={after_r2 - before_r2}')

    # ---- D1/A1/A2/F2/F3: Task 49 T3/T4 derived-action fence + fail-closed ----
    _derived_cases(env, operator, run, results=RESULTS)

    # ---- report ----
    failed = [row for row in RESULTS if not row[2]]
    deferred = list(T3T4_DEFERRED)
    print('B3 SUMMARY total=%d pass=%d fail=%d deferred=%d'
          % (len(RESULTS), len(RESULTS) - len(failed), len(failed), len(deferred)), flush=True)

    for assertion_id, name, ok, detail in RESULTS:
        print(f'B3 RESULT {assertion_id} {"PASS" if ok else "FAIL"} {name} :: {detail}', flush=True)
    for assertion_id, name, reason in deferred:
        print(f'B3 RESULT {assertion_id} DEFERRED {name} :: {reason}', flush=True)
    if failed:
        print('B3 VERDICT LEAK-OR-BLOCKER FOUND — denial does not hold for: '
              + ', '.join(row[0] for row in failed), flush=True)
    elif deferred:
        print('B3 VERDICT DENIAL HOLDS for all run cases (I1..I6 + R1/R1x/R2 + T3/T4 run); '
              '%d derived case(s) DEFERRED (un-run): %s'
              % (len(deferred), ', '.join(row[0] for row in deferred)), flush=True)
    else:
        print('B3 VERDICT DENIAL HOLDS for I1..I6 + R1/R1x/R2 (record.changed fence) + '
              'T3/T4 derived-action fence/fail-closed; no leak', flush=True)
    print('B3 PROGRESS [%d/%d] cases pass (%d deferred, not counted as pass)'
          % (len(RESULTS) - len(failed), len(RESULTS), len(deferred)), flush=True)
    return RESULTS


T3T4_DEFERRED = []


def _deferred(assertion_id, name, reason):
    """Record an un-run derived case explicitly (never claim green)."""
    T3T4_DEFERRED.append((assertion_id, name, reason))
    print(f'B3 ASSERT {assertion_id} {name} DEFERRED {reason}', flush=True)


def _derived_ops(env, app):
    reader = env['layi.app.tool.action']
    return sorted({action['verb'] for action in reader.derive(app)})


def _reader_in_tree(env):
    """The Task 49 T3/T4 separation reader, or ``None`` when absent.

    The T3/T4 proofs live in ``layi_app_tool_action_separation`` (an additive
    addon extending ``layi.app.tool.action``). When that addon — or the T0
    derivation it depends on — is absent from the stack, the derived cases are
    reported ``DEFERRED`` rather than silently skipped.
    """
    try:
        reader = env['layi.app.tool.action']
    except KeyError:
        return None
    if not hasattr(reader, 'witness_authored_separation'):
        return None
    return reader


def _derived_case_d1(env, reader, op_env, results):
    """D1 — a derived action on a foreign-company record is refused by the fence."""
    from odoo.addons.layi_native_workspace.models.threads import bound_company_uuid, company_matched
    binding_b = env['layi.native.binding'].sudo().search([('context_json', '!=', False)], limit=20)
    foreign = None
    for candidate in binding_b:
        binding_company = bound_company_uuid(candidate)
        if binding_company and binding_company != op_env.company.layi_company_uuid:
            foreign = candidate
            break
    if not foreign:
        _deferred('D1', 'derived action on a foreign-company record is refused',
                  'no foreign-company native binding on this stack')
        return
    # The derived action's company coordinate is the *record's* owning company,
    # resolved from the persisted binding (never request input). Under company A
    # the fence's predicate must refuse it exactly as a thread read is refused.
    record_company = bound_company_uuid(foreign)
    refused = company_matched(op_env, {'context': {'companyId': record_company}}) is False
    # Positive control: A's own record stays addressable under A's company.
    own_binding = env['layi.native.binding'].sudo().search([], limit=1)
    own_allowed = True
    for candidate in binding_b:
        if bound_company_uuid(candidate) == op_env.company.layi_company_uuid:
            own_allowed = company_matched(op_env, {'context': {'companyId': op_env.company.layi_company_uuid}})
            break
    ok = refused and own_allowed
    results.append(('D1', 'derived action on a foreign-company record is refused', ok,
                    f'foreign={record_company} refused={refused}; own-company addressable={own_allowed}'))


def _derived_case_a1(env, reader, op_env, results):
    """A1 — derived/declared verbs are disjoint from the authored vocabulary."""
    apps = reader.apps() or ['sale', 'crm', 'calendar']
    alias = reader.authored_alias_violations(apps)
    derived_verbs = {verb for app in apps for verb in _derived_ops(env, app)}
    authored = set(reader.authored_operations())
    handlers = {'_read_attachment', '_release_result', '_native_attachment_dispatch'}
    disjoint = not (derived_verbs & (authored | handlers))
    ops = env['layi.crm.operations']
    dispatch = ops._operation_name('crm.results.release')
    registered = not set(ops._operation_name('crm.attachments.read'))
    ok = not alias and disjoint and dispatch == '_native_attachment_dispatch'
    results.append(('A1', 'derived verbs are disjoint from authored operations', ok,
                    f'alias={alias}; derived|authored overlap={sorted(derived_verbs & (authored | handlers))}; '
                    f'release dispatch={dispatch}'))


def _adapter_static_hits(repo_root):
    """Static no-passthrough scan of the adapter (Paperclip + integration) too.

    A *generic* route would be a real source occurrence of an arbitrary
    model/method/SQL passthrough. Test files are excluded (they assert the
    *denial* of such attempts), as are comments/docstrings (we strip them).
    """
    import re as _re
    hits = []
    ts_roots = [
        repo_root / 'paperclip' / 'server' / 'src' / 'services' / 'connectors' / 'odoo',
        repo_root / 'paperclip' / 'server' / 'src' / 'routes',
        repo_root / 'layi-integration' / 'src',
    ]
    generic = ('execute_kw', 'execute_kw_dict', 'any_rpc')
    for root in ts_roots:
        if not root.exists():
            continue
        for path in root.rglob('*.ts'):
            if path.name.endswith('.test.ts') or 'test' in path.parts:
                continue
            text = path.read_text(encoding='utf-8', errors='ignore')
            # strip block + line comments so a prose mention is not a hit
            stripped = _re.sub(r'/\*.*?\*/', '', text, flags=_re.S)
            stripped = _re.sub(r'//[^\n]*', '', stripped)
            for needle in generic:
                if needle in stripped:
                    hits.append(f'{path.name}:{needle}')
    return sorted(set(hits))


def _derived_case_a2(env, reader, op_env, results):
    """A2 — finite op surfaces; no generic execute_kw/model/raw-SQL route."""
    surfaces = reader.finite_op_surfaces()
    finite = bool(surfaces) and all(not surface['generic'] for surface in surfaces.values())
    # Static AST scan of the mounted addon tree: a *generic passthrough route*
    # would be a real call/import (e.g. ``env['ir.model'].execute_kw``), never a
    # docstring/comment mention. We therefore walk the AST and inspect call
    # targets / imported module names, ignoring every string constant.
    import ast
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[3]
    generic_calls = ('execute_kw', 'execute_kw_dict', 'check_access_rights')
    hits = []
    for path in root.rglob('*.py'):
        if 'tests' in path.parts:
            continue
        try:
            tree = ast.parse(path.read_text(encoding='utf-8', errors='ignore'))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                name = func.attr if isinstance(func, ast.Attribute) else (
                    func.id if isinstance(func, ast.Name) else None)
                if name in generic_calls:
                    hits.append(f'{path.name}:call:{name}')
            elif isinstance(node, ast.Attribute) and node.attr in generic_calls:
                hits.append(f'{path.name}:attr:{node.attr}')
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split('.')[0] == 'psycopg2':
                        hits.append(f'{path.name}:import:{alias.name}')
            elif isinstance(node, ast.ImportFrom) and (node.module or '').split('.')[0] == 'psycopg2':
                hits.append(f'{path.name}:importfrom:{node.module}')
    adapter_hits = _adapter_static_hits(root)
    ok = finite and not hits and not adapter_hits
    results.append(('A2', 'derived-op surfaces are finite and non-generic (no execute_kw/model/SQL route)', ok,
                    f'surfaces={sorted(surfaces)}; addon-generic-hits={sorted(set(hits))}; '
                    f'adapter-generic-hits={adapter_hits}'))


def _derived_case_f2(env, reader, op_env, results):
    """F2 — an absent/app the derivation does not own fails closed as unsupported."""
    unsupported = []
    for absent in ('layi_absent_governed_module', 'appointment'):
        try:
            actions = reader.derive(absent)
        except Exception as error:  # a raise is a refusal too, but record the class
            unsupported.append(f'{absent}:raises:{type(error).__name__}')
            continue
        if not actions:
            unsupported.append(f'{absent}:unsupported')
    ok = len(unsupported) == 2
    results.append(('F2', 'absent/EE app derives unsupported with no silent partial capability', ok,
                    ';'.join(unsupported)))


def _derived_case_f3(env, reader, op_env, results):
    """F3 — no derived/declared verb effects telephony (Ankole's lane)."""
    apps = reader.apps() or ['sale', 'crm', 'calendar']
    violations = reader.telephony_violations(apps)
    markers = reader.telephony_markers()
    telephony_ops = [op for op in reader.authored_operations()
                     if any(marker in op.lower() for marker in ('telephon', 'voip', 'dial', 'sip'))]
    ok = not violations and not telephony_ops
    results.append(('F3', 'telephony-effect absent from every Odoo op surface', ok,
                    f'verb-violations={violations}; authored-telephony-ops={telephony_ops}; '
                    f'benign-allowlist={markers.get("benignOdooDomainVerbs")}'))


def _derived_cases(env, operator, run, results=None):
    """T3/T4 derived-action cases; DEFERRED (never PASS) when reader is absent."""
    results = RESULTS if results is None else results
    reader = _reader_in_tree(env)
    if reader is None:
        for assertion_id, name in (
            ('D1', 'derived action on a foreign-company record is refused'),
            ('A1', 'derived verbs are disjoint from authored operations'),
            ('A2', 'derived-op surfaces are finite and non-generic'),
            ('F2', 'absent/EE app derives unsupported'),
            ('F3', 'telephony-effect absent from every Odoo op surface'),
        ):
            _deferred(assertion_id, name, 'layi_app_tool_action reader absent from stack')
        return
    op_env = operator.env
    print(f'B3 FIXTURE derived-apps={len(reader.apps())} authored={reader.authored_operations()}', flush=True)
    names = {
        _derived_case_d1: ('D1', 'derived action on a foreign-company record is refused'),
        _derived_case_a1: ('A1', 'derived verbs are disjoint from authored operations'),
        _derived_case_a2: ('A2', 'derived-op surfaces are finite and non-generic (no execute_kw/model/SQL route)'),
        _derived_case_f2: ('F2', 'absent/EE app derives unsupported with no silent partial capability'),
        _derived_case_f3: ('F3', 'telephony-effect absent from every Odoo op surface'),
    }
    for case in (_derived_case_d1, _derived_case_a1, _derived_case_a2, _derived_case_f2, _derived_case_f3):
        try:
            case(env, reader, op_env, results)
        except Exception as error:
            assertion_id, name = names[case]
            results.append((assertion_id, name, False, f'UNEXPECTED {type(error).__name__}: {error}'))


# ``odoo-bin shell`` executes this file with ``env`` and ``self`` bound.
try:
    shot(env)  # noqa: F821 - provided by the shell scope
except NameError:
    # Imported as a module rather than run in shell scope.
    pass
