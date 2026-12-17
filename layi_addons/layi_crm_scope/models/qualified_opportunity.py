# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
"""Bounded evidence read from the native CRM transaction, not agent prose."""
import uuid

from odoo import api, fields, models
from odoo.exceptions import UserError

VERSION = '1'


def record_uid(registry_ref, lead_id):
    """A stable opaque source identity for this native business record."""
    return str(uuid.uuid5(uuid.UUID(registry_ref), f'crm.lead:{lead_id}'))


class CrmStage(models.Model):
    _inherit = 'crm.stage'

    layi_evidence_revision = fields.Char(copy=False, readonly=True, default=VERSION)
    # Only this canonical native stage starts the bounded qualification policy.
    # Other stages, won stages and similar translations are not auto-qualified.
    layi_sales_qualification = fields.Boolean(default=False, copy=False, readonly=True)

    @api.model
    def _layi_qualified_stage(self):
        stage = self.env.ref('crm.stage_lead2', raise_if_not_found=False)
        if stage and stage.name == 'Qualified' and not stage.is_won:
            return stage
        return self.browse()


class QualifiedOpportunity(models.AbstractModel):
    _name = 'layi.crm.qualified_opportunity'
    _description = 'Native bounded qualified-stage operation fact'

    def _observation(self, lead):
        """Internal only: called inside the authorized operation transaction."""
        lead.ensure_one()
        lead = lead.exists()
        if not lead or lead.type != 'opportunity' or not lead.active:
            return None
        if any(
            (getattr(lead, field) or None) != (self.env.context.get(field) or None)
            for field in (
                'layi_registry_ref', 'layi_customer_project_id',
                'layi_company_uuid', 'layi_binding_type',
            )
        ) or lead.company_id.id != self.env.context.get('layi_company_numeric_id'):
            raise UserError('Qualification result does not match current service scope.')
        stage = lead.stage_id
        qualified = self.env['crm.stage']._layi_qualified_stage()
        if not stage.layi_sales_qualification or stage != qualified:
            return None
        normalized = (lead.email_normalized or '').strip()
        partner = lead.partner_id
        if not normalized or not partner.name:
            raise UserError('Qualified contact has no usable native contact identity.')
        # The revision cryptographic-binds the actual native stage and write revision;
        # no unit, probability, contact prose or client-selected target is sufficient.
        observed_at = (lead.write_date or lead.create_date).isoformat() + 'Z'
        stage_revision = f'crm.stage:{stage.id}:qualified:{stage.layi_evidence_revision}:{stage.write_date.isoformat()}Z'
        return {
            'observationKind': 'qualified_opportunity',
            'recordUid': record_uid(self.env.context['layi_registry_ref'], lead.id),
            'opportunityId': lead.id,
            'partnerId': partner.id,
            'contactName': partner.name,
            'contactEmail': normalized,
            'stageId': stage.id,
            'stageNativeRevision': stage_revision,
            'nativeObservedAt': observed_at,
        }


def native_qualification(operation, scoped, result):
    lead = scoped.env['crm.lead'].browse(result['records']['opportunity_id'])
    observation = scoped.env['layi.crm.qualified_opportunity']._observation(lead)
    result['details'] = {
        **result['details'],
        'native_record_ref': result['records']['native_record_ref'],
    }
    if observation:
        result['details']['native_qualification'] = observation
    return result


def qualify_result(operation, command, result):
    scoped = operation
    if not operation.env.context.get('layi_scope_active'):
        # A named extension may supply a callback only with its own authorized
        # registry selector. No model/method override is accepted here.
        payload = command.get('_layi_extension_payload')
        if not payload:
            raise UserError('Qualification extension lost its authorized scope.')
        scoped = operation.with_context(payload, prefetch_fields=False)
    lead = scoped.env['crm.lead'].browse(result['records']['opportunity_id'])
    observation = scoped.env['layi.crm.qualified_opportunity']._observation(lead)
    result['details'] = {**result['details'], 'native_record_ref': result['records']['native_record_ref']}
    if observation:
        result['details']['native_qualification'] = observation
    return result
