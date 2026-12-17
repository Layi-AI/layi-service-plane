# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
"""Native immutable result-release provenance; not a document catalog."""
from odoo import api, fields, models


class LayiAttachmentRelease(models.Model):
    _name = 'layi.attachment.release'
    _description = 'Exact Paperclip worker artifact/revision to native attachment'
    _layi_artifact_unique = models.Constraint(
        'UNIQUE(native_scope_key, artifact_id, artifact_revision_id)',
        'An immutable worker artifact revision cannot be released twice.',
    )

    native_scope_key = fields.Char(required=True, index=True, readonly=True)
    artifact_id = fields.Char(required=True, readonly=True)
    artifact_revision_id = fields.Char(required=True, readonly=True)
    attachment_id = fields.Many2one('ir.attachment', required=True, index=True, ondelete='restrict', readonly=True)
    native_revision_id = fields.Char(required=True, readonly=True)
    native_digest = fields.Char(required=True, readonly=True)
    proof = fields.Json(required=True, readonly=True)

    @api.model
    def layi_record_for_release(self, artifact_id):
        rows = self.search([('artifact_id', '=', artifact_id)], limit=2)
        if len(rows) != 1:
            return None
        row = rows[0]
        if row.native_scope_key != self.env.context['layi_registry_ref']:
            return None
        return row
