"""Task 48 S0 — record-event subscription registry shell-driver probe.

Runs through ``odoo-bin shell`` against an explicitly disposable database
(``LAYI_NATIVE_PROOF_DATABASE``) because the shipped runtime image strips
``odoo.tests``. It exercises the committed product guards of
``layi.native.record.subscription`` and never weakens or patches them.

Assertions:

* (a) ``no-row`` — no registry row ⇒ ``resolve`` refuses and ``is_subscribed`` is
  False; the default is *nothing subscribed*.
* (b) ``match`` — a matching row resolves to its binding / worker / project /
  authority and appears in ``_registry_manifest``.
* (c) ``foreign-company`` — a row scoped to another installation company is
  refused at provisioning and never resolves on this installation.
* (d) ``unsupported`` — a row naming an absent/uninstalled module is refused
  fail-closed with ``unsupported`` (CE/EE boundary, ADR-026 §7).

Each assertion prints ``S0 ASSERT <id> <name> PASS|FAIL`` so the observed result
is greppable from the raw shell transcript.
"""
import os
import uuid

from odoo import Command
from odoo.tools import config

COMPANY = '0a250b72-c877-4d5f-a5d6-f8e4ae464423'
FOREIGN = '7b1c4d90-2e6a-4d3f-8c15-9a2f6b0d41e7'
INSTALLATION = '4c2e6b81-9f0a-4d21-9c30-6d5b3e7a1f24'
WORKSPACE = 'b1f0c2d3-4a5b-4c6d-8e7f-901122334455'
DATABASE = 'c7d6e5f4-a3b2-4c1d-9e8f-7a6b5c4d3e2f'
APPLICATION = 'd8e7f6a5-b4c3-4d2e-8f1a-2b3c4d5e6f70'
CONTRACT_BINDING = 'e9f8a7b6-c5d4-4e3f-9a2b-3c4d5e6f7081'
REGISTRATION_ID = 'f0a9b8c7-d6e5-4f4a-8b3c-4d5e6f70819a'

DENIAL = (Exception,)
RESULTS = []


def _record(assertion_id, name, ok, detail=''):
    RESULTS.append((assertion_id, name, ok, detail))
    print(f'S0 ASSERT {assertion_id} {name} {"PASS" if ok else "FAIL"} {detail}', flush=True)


def _refused(fn):
    from odoo.exceptions import AccessDenied
    try:
        fn()
    except AccessDenied as error:
        return True, f'AccessDenied: {error}'
    except Exception as error:  # a DB uniqueness refusal is still a refusal
        name = type(error).__name__
        if 'Integrity' in name or 'UniqueViolation' in str(error) or 'unique constraint' in str(error).lower():
            return True, f'DB uniqueness refusal: {name}'
        return False, f'UNEXPECTED {name}: {error}'
    return False, 'NO REFUSAL'


def shot(env):
    from odoo.exceptions import AccessDenied
    from odoo.addons.layi_native_workspace.models.contracts import digest

    dbname = env.cr.dbname
    if dbname != os.environ.get('LAYI_NATIVE_PROOF_DATABASE') or not dbname.startswith('module48'):
        raise RuntimeError(f'Refusing to run against non-disposable database {dbname!r}.')

    # ---- fixture: single active contract installation + real native binding ----
    config['layi_native_workspace.delivery_signing_key'] = __import__('base64').b64encode(b'd' * 32).decode()
    company = env.ref('base.main_company')
    company.layi_company_uuid = COMPANY
    env['ir.config_parameter'].set_str('layi_native_workspace.contract_registration_version', 'ODOO-WS-001.native-v1')
    scope = {
        'installationId': INSTALLATION, 'workspaceId': WORKSPACE, 'databaseRef': DATABASE,
        'applicationId': APPLICATION, 'companyId': COMPANY, 'projectId': None,
        'companyRowId': company.id, 'authorityReference': 'task48-shell-registration',
        'authorityRevision': 1, 'contractVersion': 'ODOO-WS-001.native-v1',
        'bindingId': CONTRACT_BINDING,
    }
    config['layi_native_workspace.contract_authority_registration'] = {
        key: value for key, value in scope.items() if key != 'bindingId'
    }
    env['layi.native.contract'].with_context(layi_native_contract_provisioned=True).bind(dict(scope))

    group = env.ref('layi_native_workspace.group_layi_native_operator')
    user = env['res.users'].create({
        'name': 'S0 Operator', 'login': 'module48-s0-' + uuid.uuid4().hex[:12],
        'company_id': company.id, 'company_ids': [Command.link(company.id)], 'share': False,
        'group_ids': [Command.set([env.ref('base.group_user').id, group.id])],
    })
    env['layi.native.person'].bind(
        user, subject_uri='urn:layi:person:module48-s0', external_user_id=str(uuid.uuid4()),
        issuer='https://login.example.test/module48', membership_evidence='module48-s0-fixture',
    )
    config['layi_native_workspace.transport_registered'] = True
    config['layi_native_workspace.transport_registration'] = {
        'registrationId': REGISTRATION_ID, 'nativeUserId': user.id, 'contractVersion': 'ODOO-WS-001.native-v1',
    }
    config['layi_native_workspace.delivery_author_uid'] = user.id
    project = env['project.project'].create({'name': 'module48 record host', 'privacy_visibility': 'employees'})
    env.flush_all()

    operator = env['layi.native.commands'].with_user(user)
    opened = operator.execute({
        'contract': 'layi.workspace.delivery.v1', 'operation': 'open_record',
        'requestId': str(uuid.uuid4()), 'recordRef': f'odoo:project.project:{project.id}',
    })
    binding = env['layi.native.binding'].search([('thread_id', '=', opened['threadId'])], limit=1)
    registry = env['layi.native.record.subscription']
    print(f'S0 FIXTURE company_uuid={company.layi_company_uuid} project={project.id} '
          f'binding={binding.id} thread={binding.thread_id}', flush=True)

    def make_row(**overrides):
        values = {
            'company_uuid': COMPANY, 'source_module': 'project', 'model_name': 'project.project',
            'trigger': 'on_create_or_write', 'change_scope': {'kind': 'fields', 'fields': ['stage_id']},
            'binding_id': binding.id, 'target_worker_ref': str(uuid.uuid4()),
            'project_ref': None, 'authority_ref': 'authority:' + str(uuid.uuid4()),
            'registry_revision': 1, 'active': True,
        }
        values.update(overrides)
        return registry.sudo().create(values)

    # ---- (a) no row means no event ----
    with env.cr.savepoint():
        subscribed = registry.is_subscribed('project.project', 'on_create_or_write', fields_changed=['stage_id'])
        refused, detail = _refused(lambda: registry.resolve(
            'project.project', 'on_create_or_write', fields_changed=['stage_id']))
    _record('S0-a', 'no registry row means no event', (not subscribed) and refused,
            f'is_subscribed={subscribed} refused={refused} ({detail})')

    # ---- (b) a matching row resolves to binding/worker/authority ----
    with env.cr.savepoint():
        row = make_row()
        env.flush_all()
        resolved = registry.resolve('project.project', 'on_create_or_write', fields_changed=['stage_id'])
        manifest = registry._registry_manifest('project.project')
        ok = (resolved['subscriptionId'] == row.id and resolved['bindingId'] == binding.id
              and resolved['targetWorkerRef'] == row.target_worker_ref
              and resolved['authorityRef'] == row.authority_ref and resolved['companyId'] == COMPANY
              and resolved['projectRef'] is None and resolved['registryRevision'] == 1
              and [entry['subscriptionId'] for entry in manifest['subscriptions']] == [row.id]
              and row.change_scope_digest == digest(row.change_scope))
    _record('S0-b', 'matching row resolves binding/worker/authority', ok,
            f'subscriptionId={row.id} binding={binding.id} worker={row.target_worker_ref[:8]}…')

    # ---- (c) a foreign-company row is refused ----
    # (c1) the provisioning guard refuses a row scoped to another company.
    with env.cr.savepoint():
        refused_create, detail_create = _refused(lambda: make_row(company_uuid=FOREIGN))
    # (c2) even a row that already exists under another installation's company
    # (inserted at the raw-SQL layer to simulate a foreign provisioner whose
    # installation is not this one) never resolves on this installation's fence.
    any_digest = digest({'kind': 'any', 'fields': [], 'oldValue': None, 'newValue': None,
                         'matterKey': None, 'description': None})
    with env.cr.savepoint():
        env.cr.execute("""
            INSERT INTO layi_native_record_subscription
              (company_uuid, source_module, model_name, trigger, change_scope, change_scope_digest,
               binding_id, target_worker_ref, authority_ref, registry_revision, active, installation_scoped)
            VALUES (%s, 'project', 'project.project', 'on_create_or_write', '{"kind": "any"}'::jsonb,
                    %s, %s, %s, 'authority:foreign', 1, true, false)
        """, (FOREIGN, any_digest, binding.id, str(uuid.uuid4())))
        env.flush_all()
        refused_resolve, detail_resolve = _refused(
            lambda: registry.resolve('project.project', 'on_create_or_write'))
    _record('S0-c', 'foreign-company row is refused', refused_create and refused_resolve,
            f'create:{detail_create} resolve:{detail_resolve}')

    # ---- (d) an unsupported (absent module) row is refused fail-closed ----
    with env.cr.savepoint():
        make_row(source_module='layi_absent_governed_module', change_scope={'kind': 'any'})
        env.flush_all()
        refused_unsupported, detail_unsupported = _refused(
            lambda: registry.resolve('project.project', 'on_create_or_write'))
        subscribed_unsupported = registry.is_subscribed('project.project', 'on_create_or_write')
    _record('S0-d', 'absent-module row is refused unsupported',
            refused_unsupported and 'unsupported' in detail_unsupported and not subscribed_unsupported,
            detail_unsupported)

    # ---- report ----
    failed = [row for row in RESULTS if not row[2]]
    print('S0 SUMMARY total=%d pass=%d fail=%d' % (len(RESULTS), len(RESULTS) - len(failed), len(failed)), flush=True)
    if failed:
        print('S0 VERDICT ATTACH-MODEL DEFECT for: ' + ', '.join(row[0] for row in failed), flush=True)
    else:
        print('S0 VERDICT REGISTRY ATTACH MODEL HOLDS (no-row/no-event, resolve, foreign, unsupported)', flush=True)
    return RESULTS


# ``odoo-bin shell`` executes this file with ``env`` bound.
try:
    shot(env)  # noqa: F821 - provided by the shell scope
except NameError:
    # Imported as a module rather than run in shell scope.
    pass
