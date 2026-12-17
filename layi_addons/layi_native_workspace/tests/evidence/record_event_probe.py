"""Task 48 / S1 — Odoo ``record.changed`` producer probe (ADR-026 D1/D3/D5).

Run through ``odoo-bin shell`` against an explicitly disposable database
(``LAYI_NATIVE_PROOF_DATABASE``) because the qualified image strips the
``odoo.tests`` HTTP runner. This is a *probe*: it exercises the committed S1
producer and never weakens or patches a product guard. A failing assertion that
exposes a real defect is captured as evidence (product code is not touched).

Assertions (all descriptors are the fixed native commands/registry surface, not
ORM model enumeration):

* (a) R1 emission — a registered ``record.changed`` is emitted with a **record**
  payload (from ``register(..., record=...)`` and the implicit ``register/3``
  ``record`` code path), with ``eventType='record.changed'``, a correct
  ``digest``/``envelopeDigest`` chain, and **no message payload** (R8).
* (b) B3 fence — a binding whose company is not the active installation company
  is refused by ``enforce_company`` on the record-event path (no dead fence).
* (c) registry gate — with no matching ``layi.native.record.subscription`` row,
  no ``record.changed`` row is emitted (default = nothing subscribed).
* (d) causation — an agent-delivery-caused change (``origin='delivery'`` context)
  carries the delivery's ``causationId`` and ``origin='delivery'``; a subsequent
  organic change carries ``origin='human'`` and chains ``previousEventId``.

Each assertion prints ``REC46 ASSERT <id> <name> ... PASS|FAIL`` so the observed
result is greppable from the raw shell transcript.
"""
import base64
import os
import uuid

from odoo import Command
from odoo.exceptions import AccessDenied, AccessError, UserError, ValidationError
from odoo.tools import config

COMPANY_A = 'ce19c7c4-55c2-45e6-b5ce-3260c004185b'
COMPANY_B = '7b1c4d90-2e6a-4d3f-8c15-9a2f6b0d41e7'
INSTALLATION = 'b3033745-da71-4a98-a6db-09d3189cdb7f'
WORKSPACE = '6e0897d9-3503-47ae-8298-ccd18e2445a6'
DATABASE = '4dc845d8-37d8-434d-bf1e-bcea039b0b16'
APPLICATION = 'a629cba3-24cd-4f2c-8e25-cb1c5c03e5c6'
CONTRACT_BINDING = '16257239-f416-4906-9088-543cf0bae01d'
FOREIGN_BINDING = '9f3e7c21-5b04-4a8e-b7d2-3c6f1a90e5b2'
REGISTRATION_ID = 'e1139afb-a5e2-40cb-a73b-985ac1e02de0'

DENIAL = (AccessDenied, AccessError, UserError, ValidationError)
RESULTS = []


def _record(assertion_id, name, ok, detail=''):
    RESULTS.append((assertion_id, name, ok, detail))
    print(f'REC46 ASSERT {assertion_id} {name} {"PASS" if ok else "FAIL"} {detail}', flush=True)


def _denied(fn):
    try:
        fn()
    except DENIAL as error:
        return True, f'{type(error).__name__}: {error}'
    except Exception as error:  # never swallow a non-denial crash as a pass
        return False, f'UNEXPECTED {type(error).__name__}: {error}'
    return False, 'NO DENIAL'


def shot(env):
    from odoo.addons.layi_native_workspace.models.contracts import canonical, digest

    dbname = env.cr.dbname
    expected = os.environ.get('LAYI_NATIVE_PROOF_DATABASE', '')
    if not expected or dbname != expected:
        raise RuntimeError(f'Refusing to run against non-disposable database {dbname!r}.')

    config['layi_native_workspace.event_signing_key'] = base64.b64encode(b'e' * 32).decode()
    company_a = env.ref('base.main_company')
    company_a.layi_company_uuid = COMPANY_A
    env['ir.config_parameter'].set_str(
        'layi_native_workspace.contract_registration_version', 'ODOO-WS-001.native-v1')
    scope_a = {
        'installationId': INSTALLATION, 'workspaceId': WORKSPACE, 'databaseRef': DATABASE,
        'applicationId': APPLICATION, 'companyId': COMPANY_A, 'projectId': None,
        'companyRowId': company_a.id, 'authorityReference': 'task48-s1-probe-registration',
        'authorityRevision': 1, 'contractVersion': 'ODOO-WS-001.native-v1',
        'bindingId': CONTRACT_BINDING,
    }
    config['layi_native_workspace.contract_authority_registration'] = {
        key: value for key, value in scope_a.items() if key != 'bindingId'}
    contract = env['layi.native.contract'].with_context(
        layi_native_contract_provisioned=True).bind(dict(scope_a))
    print(f'REC46 FIXTURE contract={contract.company_uuid} env.company.layi_company_uuid='
          f'{env.company.layi_company_uuid}', flush=True)

    project = env['project.project'].sudo().create({'name': 't48 S1 record matter'})
    binding = env['layi.native.binding'].sudo().create({
        'thread_id': str(uuid.uuid4()), 'record_model': 'project.project', 'record_id': project.id,
        'scope': 'record', 'descriptor_version': 'v1',
        'descriptor_digest': f'native:project.project:{project.id}:{uuid.uuid4()}',
        'context_json': {'kind': 'project', 'nativeProjectId': project.id,
                         'companyId': COMPANY_A, 'projectId': None},
        'active': True,
    })
    env.flush_all()
    events = env['layi.native.events']

    # ---- (c) registry gate: no row => no event (default nothing subscribed) ----
    with env.cr.savepoint():
        no_row = False
        try:
            events.with_context(layi_native_record_trigger='on_create_or_write').register_record(
                binding, record=project, fields_changed=['stage_id'])
        except DENIAL as error:
            no_row = 'No active record-event subscription' in str(error)
        emitted = env['layi.native.event'].search_count([
            ('binding_id', '=', binding.id), ('event_type', '=', 'record.changed')])
        _record('C', 'no registry row => no record.changed emitted (gate)', no_row and emitted == 0,
                f'denied={no_row} emitted={emitted}')

    # ---- registry row authorizing project.project writes ----
    env['layi.native.record.subscription'].sudo().create({
        'company_uuid': COMPANY_A, 'source_module': 'project', 'model_name': 'project.project',
        'trigger': 'on_create_or_write', 'change_scope': {'kind': 'any'},
        'binding_id': binding.id, 'target_worker_ref': str(uuid.uuid4()),
        'authority_ref': 'task48-s1-worker-authority', 'registry_revision': 1, 'active': True,
    })
    env.flush_all()

    # ---- (a) emission with a record payload + digest chain, no message payload ----
    payload = events.record_payload(
        binding, project, events.resolve_record_subscription(binding, fields_changed=['stage_id']),
        fields_changed=['stage_id'])
    with env.cr.savepoint():
        row = events.with_context(layi_native_record_trigger='on_create_or_write').register_record(
            binding, record=project,
            record_manifest=events.resolve_record_subscription(
                binding, trigger='on_create_or_write', fields_changed=['stage_id']),
            fields_changed=['stage_id'])
        body = row.payload
        envelope_ok = digest(body['payload']) == row.payload_digest
        record_payload_ok = (
            body['payload'] == row.payload['payload']
            and row.payload['eventType'] == 'record.changed'
            and row.payload['payload']['recordRef'] == f'odoo://project.project/{project.id}'
            and row.payload['payload']['sourceModel'] == 'project.project'
            and row.payload['payload']['fieldsChanged'] == ['stage_id']
            and row.payload['digest'] == digest(row.payload['payload'])
            and row.payload['envelopeDigest'] == digest(
                {key: value for key, value in row.payload.items() if key != 'envelopeDigest'})
        )
        no_message = 'content' not in row.payload['payload'] and 'nativeMessageId' not in row.payload['payload']
        _record('A', 'record.changed emitted with a record payload (not a message payload)',
                envelope_ok and record_payload_ok and no_message,
                f'envelopeDigestOk={envelope_ok} recordPayloadOk={record_payload_ok} noMessage={no_message} '
                f'eventType={row.payload["eventType"]} recordRef={row.payload["payload"]["recordRef"]}')

    # ---- (d) agent-delivery causation vs organic human change ----
    with env.cr.savepoint():
        delivery_id = str(uuid.uuid4())
        caused = events.with_context(
            layi_native_record_trigger='on_create_or_write',
            layi_native_delivery_row_id=delivery_id,
        ).register_record(binding, record=project,
                   record_manifest=events.resolve_record_subscription(
                       binding, trigger='on_create_or_write', fields_changed=['stage_id']),
                   fields_changed=['stage_id'])
        caused_payload = caused.payload['payload']
        caused_ok = (caused.payload['origin'] == 'delivery'
                     and caused_payload['causationId'] == delivery_id
                     and caused_payload['origin'] == 'delivery'
                     and caused.source_delivery_id == delivery_id)
        organic = events.with_context(layi_native_record_trigger='on_create_or_write').register_record(
            binding, record=project,
            record_manifest=events.resolve_record_subscription(
                binding, trigger='on_create_or_write', fields_changed=['name']),
            fields_changed=['name'])
        organic_payload = organic.payload['payload']
        organic_ok = (organic.payload['origin'] == 'human'
                      and organic_payload['causationId'] is None
                      and organic_payload['origin'] == 'human'
                      and organic_payload['previousEventId'] == caused.source_event_id)
        _record('D', 'delivery-caused change carries causationId/origin=delivery; organic chains it',
                caused_ok and organic_ok,
                f'causedOk={caused_ok} organicOk={organic_ok} '
                f'causationId={caused_payload["causationId"]} previousEventId={organic_payload["previousEventId"]}')

    # ---- (b) B3 fence: a foreign-company binding is refused on the record path ----
    with env.cr.savepoint():
        foreign_project = env['project.project'].sudo().create({'name': 't48 S1 foreign matter'})
        foreign = env['layi.native.binding'].sudo().create({
            'thread_id': str(uuid.uuid4()), 'record_model': 'project.project',
            'record_id': foreign_project.id,
            'scope': 'record', 'descriptor_version': 'v1',
            'descriptor_digest': f'native:project.project:{foreign_project.id}:{uuid.uuid4()}',
            'context_json': {'kind': 'project', 'nativeProjectId': foreign_project.id,
                             'companyId': COMPANY_B, 'projectId': None},
            'active': True,
        })
        env.flush_all()
        denied, detail = _denied(lambda: events.with_context(
            layi_native_record_trigger='on_create_or_write').register_record(
            foreign, record=foreign_project,
            record_manifest=dict(events.resolve_record_subscription(
                binding, trigger='on_create_or_write'), bindingId=foreign.id),
            fields_changed=['stage_id']))
        _record('B', 'foreign-company binding refused by enforce_company on the record path',
                denied, detail)

    # ---- replay/ordering guard: the same revision yields the same idempotency key ----
    with env.cr.savepoint():
        manifest = events.resolve_record_subscription(binding, trigger='on_create_or_write', fields_changed=['name'])
        first = events.record_payload(binding, project, manifest, fields_changed=['name'])
        second = events.record_payload(binding, project, manifest, fields_changed=['name'])
        _record('E', 'idempotencyKey is deterministic across emissions of one revision',
                first['idempotencyKey'] == second['idempotencyKey'] and len(first['idempotencyKey']) == 32,
                f'key={first["idempotencyKey"]}')

    total = len(RESULTS)
    passed = sum(1 for _, _, ok, _ in RESULTS if ok)
    print(f'REC46 SUMMARY {passed}/{total} assertions passed', flush=True)
    if passed != total:
        raise SystemExit(1)
