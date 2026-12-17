# SPDX-License-Identifier: LGPL-3.0-or-later
"""Additive ingress for the registered Email Marketing operations.

``layi_crm_scope`` routes only the two SMS operation names into the communication
branch of ``layi.crm.operations._execute``. This module extends that routing for
the Email Marketing names *without* touching the sibling module and *without*
duplicating its SMS/CRM logic: the Email Marketing branch below reuses the exact
parent helpers (``_normalize_envelope``, ``layi.scope.registry._authorize``,
``_receipt``, ``_receipt_id``) and the same durable receipt model, so replay and
authorization semantics are identical to SMS.

Everything that is not an Email Marketing operation is delegated to ``super()``
unchanged.
"""
from odoo import _, models
from odoo.exceptions import AccessError

from .operations import EMAIL_OPERATIONS

# Mirror layi_crm_scope.models.operation's digest/advisory helpers so the same
# command identity, scope digest and advisory lock apply.
from odoo.addons.layi_crm_scope.models.operation import advisory_key, digest_scope


class LayiCrmOperationsEmailIngress(models.AbstractModel):
    """Route the registered Email Marketing operations onto the reviewed effect."""

    _inherit = 'layi.crm.operations'

    def _execute(self, raw, operation, payload, body_digest, registry_ref=None):
        if operation not in EMAIL_OPERATIONS:
            return super()._execute(raw, operation, payload, body_digest, registry_ref=registry_ref)
        if self.env.context.get('layi_authority_read_active'):
            raise AccessError(_('Cannot recursively enter a trusted scope.'))
        command = self._normalize_envelope(raw, operation)
        scoped, _registry = self.env['layi.scope.registry']._authorize(
            command, payload, operation, body_digest, registry_ref=registry_ref,
        )
        registry_ref = scoped.env.context['layi_registry_ref']
        digest = digest_scope(command, registry_ref)
        self.env.cr.execute('SELECT pg_advisory_xact_lock(%s)', [advisory_key(command['database_ref'], command['id'])])
        receipt = scoped.env['layi.crm.operation.receipt'].search([('command_id', '=', command['id'])], limit=1)
        if receipt:
            if (receipt.command_fingerprint not in {digest, receipt.receipt_id}
                    or receipt.operation != operation):
                raise AccessError(_('Replay changes its original identity, scope or authority.'))
            if command['legacy_v1']:
                return scoped.env['layi.crm.operations']._legacy_receipt(receipt.result)
            return receipt._read_receipt(command, payload, body_digest, registry_ref=registry_ref)
        scoped = scoped.with_context(layi_raw_command=command['_external_command'])
        operations = scoped.env['layi.crm.operations']
        projection = scoped.env['layi.communication.operations']._execute_registered(command)
        pending = projection['outcome'] in {'pending', 'unknown'}
        result = operations._receipt(command, projection['records'], receipt_id=operations._receipt_id(command, registry_ref))
        result.update(status=projection['outcome'], details={'reconciliation_required': projection['outcome'] == 'unknown'})
        if projection['error']:
            result['error'] = projection['error']
        scoped.env['layi.crm.operation.receipt'].create({
            'receipt_id': result['receipt_id'],
            'command_id': command['id'],
            'command_fingerprint': result['receipt_id'] if pending else digest,
            'operation_id': command['operation_id'],
            'operation': operation, 'request_id': command['request_id'], 'registry_ref': registry_ref,
            'binding_type': scoped.env.context['layi_binding_type'],
            'company_uuid': command['company_id'], 'project_uuid': scoped.env.context['layi_customer_project_id'],
            'actor_id': scoped.env.context['layi_actor_id'],
            'task_id': command.get('task_id', command['origin']['task_id'] if command['origin'] else None),
            'authority_revision': command['expected_authority_revision'], 'result': result,
            'stored_command': command['_external_command'],
        })
        if command['legacy_v1']:
            return operations._legacy_receipt(result)
        return result
