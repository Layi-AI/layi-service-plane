# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later

import hashlib
import hmac
import re
from xml.etree import ElementTree

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import config
from odoo.tools.image import image_process

from odoo.tools.misc import file_path
from odoo.tools.translate import LazyTranslate

_lt = LazyTranslate(__name__)

PREFIX = 'layi_workspace_brand.'
DB_REF = PREFIX + 'database_ref'
DEFAULT_PATHS = {'logo': 'layi_workspace_brand/static/img/logo.svg', 'icon': 'layi_workspace_brand/static/img/favicon.svg'}
DEFAULT_SUPPORT = 'Please contact your administrator if this problem persists.'
DEFAULT_ERROR = 'The workspace cannot complete this request right now.'
STATIC_RE = re.compile(r'layi_[a-z0-9_]+/static/img/[a-z0-9_][a-z0-9_.-]*\.(?:svg|png)')
DIGEST_RE = re.compile(r'[0-9a-f]{64}')
TEXT_RE = re.compile(r'[^\x00-\x08\x0b\x0c\x0e-\x1f\x7f]*')


def text(value, maximum, branded=False):
    return (
        isinstance(value, str) and value == value.strip()
        and 1 <= len(value) <= maximum and TEXT_RE.fullmatch(value) is not None
        and (not branded or 'odoo' not in value.casefold())
    )


def sanitize_svg(raw):
    """Reject executable, inline-CSS, external-resource and foreign SVG content."""
    try:
        root = ElementTree.fromstring(raw)
    except (ElementTree.ParseError, UnicodeError) as error:
        raise ValidationError(_lt('The brand image is not valid SVG.')) from error
    if root.tag != '{http://www.w3.org/2000/svg}svg':
        raise ValidationError(_lt('A standalone SVG image is required.'))
    forbidden = {'script', 'foreignObject', 'iframe', 'object', 'embed', 'use', 'a', 'animate', 'set', 'style'}
    for node in root.iter():
        namespace, _, name = node.tag.rpartition('}')
        if name in forbidden or namespace and namespace != '{http://www.w3.org/2000/svg':
            raise ValidationError(_lt('Active, external or foreign SVG content is rejected.'))
        for key, value in node.attrib.items():
            if key.lower().startswith('on') or key.lower() == 'style':
                raise ValidationError(_lt('SVG event handlers and inline CSS are rejected.'))
            if ('href' in key.lower() or 'url(' in value.lower()
                    or re.search(r'(?i)javascript:|https?://|data:text/', value)):
                raise ValidationError(_lt('SVG external resources are rejected.'))
    return ElementTree.tostring(root, encoding='utf-8')


class LayiWorkspaceBrandConfig(models.Model):
    _name = 'layi.workspace.brand.config'
    _description = 'Operator-only database presentation, not per-client authority'
    _one_brand = models.Constraint('UNIQUE(database_singleton)', 'Exactly one presenting brand per database, not per client project.')
    _rec_name = 'name'

    name = fields.Char(string='Workspace display name', required=True, readonly=True, default='Layi')
    database_singleton = fields.Boolean(default=True, required=True, readonly=True)
    reserved_company_id = fields.Many2one('res.company', required=True, ondelete='restrict', readonly=True)
    display_name = fields.Char(compute='_compute_brand_display', readonly=True)
    short_name = fields.Char(required=True, readonly=True, default='Layi')
    support_message = fields.Char(required=True, readonly=True, default=DEFAULT_SUPPORT)
    revision = fields.Integer(required=True, readonly=True, default=1)

    @api.depends('name')
    def _compute_brand_display(self):
        for record in self:
            record.display_name = record.name

    def provision(self, assertion, payload):
        """Validate existing parent configure authority before mutating display only.

        This private method is only reachable via internal server provisioning;
        the asset permitted-source company must be supplied in that trusted
        transaction context. Browser request never reaches or calls this method.
        There is no new mapping, SSO flow, service entitlement, customer scope or
        authority registration. Project identifiers have no branding effect.
        """
        if not self.env.context.get('layi_brand_operator_provision', False):
            raise ValidationError(_lt('Branding requires the server provisioning transaction.'))
        source_company_id = self.env.context.get('layi_brand_source_company_id')
        if type(source_company_id) is not int or source_company_id <= 0:
            raise ValidationError(_lt('Exact presentation source company is required.'))
        if (not isinstance(payload, dict) or set(payload) != {'tokenHash', 'brand', 'assets'}):
            raise ValidationError(_lt('An exact presentation provisioning envelope is required.'))
        brand, assets, token_hash = payload['brand'], payload['assets'], payload['tokenHash']
        if (not isinstance(brand, dict) or set(brand) != {'display_name', 'short_name', 'support_message'}
                or not isinstance(assets, dict) or set(assets) != {'logo', 'icon'}
                or not isinstance(token_hash, str) or re.fullmatch(r'[0-9a-f]{64}', token_hash) is None):
            raise ValidationError(_lt('All display fields and both presentation assets are required.'))
        for key, maximum in (('display_name', 80), ('short_name', 32), ('support_message', 160)):
            if not text(brand[key], maximum, branded=key != 'support_message'):
                raise ValidationError(_lt('Invalid or upstream-default reseller display text.'))
        # Existing authority performs signed callback, exact mapped native UID,
        # service/company/project/current groups checks. No authority weakened.
        proof = self.env['layi.workspace.proof']._exchange(assertion, token_hash)
        context = proof['context']
        registered_ref = config.get('layi_workspace_auth.native_database_ref', '')
        # Only the nonsecret presentation registration is read for this internal
        # server provisioning operation, not arbitrary parameters or ORM access.
        stored_ref = self.env['ir.config_parameter'].sudo().get_str(DB_REF, '')
        if stored_ref == '':
            self.env['ir.config_parameter'].sudo().set_str(DB_REF, registered_ref)
            stored_ref = registered_ref
        if context['purpose'] != 'configure' or context['nativeDatabaseRef'] != stored_ref or not stored_ref or stored_ref != registered_ref:
            raise ValidationError(_lt('Brand target must be the mapped application database.'))
        operator = self.env['res.users'].browse(context['odooNativeUserId'])
        if not operator.active or not operator.has_group('layi_workspace_brand.group_brand_provisioner'):
            raise ValidationError(_lt('Mapped native identity has no presentation provisioning grant.'))
        prepared = {}
        for kind in ('icon', 'logo'):
            prepared[kind] = self._asset(kind, assets[kind], source_company_id)
        brand['name'] = brand['display_name']
        del brand['display_name']
        company = self.env['res.company'].sudo().browse(source_company_id)
        if not company.exists():
            raise ValidationError(_lt('The exact reserved presentation company must exist.'))
        # Only this specific, already authorized global record and its two images
        # are elevated for an operator transaction. No customer records are read.
        self = self.sudo()
        brand_record = self.search([])
        if brand_record:
            if brand_record.reserved_company_id != company:
                raise ValidationError(_lt('The reserved presentation company cannot change to another client.'))
            brand_record.write({'revision': brand_record.revision + 1, **brand})
        else:
            brand_record = self.create({'reserved_company_id': company.id, **brand})
        parameter = self.env['ir.config_parameter']
        for kind in ('icon', 'logo'):
            digest, raw, mime = prepared[kind]
            # Bound to this exact reserved record, no res_field means system
            # image routing cannot accidentally infer an end-customer logo.
            extension = 'svg' if mime == 'image/svg+xml' else 'png'
            asset_attachment = self.env['ir.attachment'].sudo().create({
                'name': f'layi_brand_asset_{kind}_{digest[:16]}.{extension}',
                'raw': raw, 'mimetype': mime, 'type': 'binary', 'public': False,
                'res_model': brand_record._name, 'res_id': brand_record.id,
                'res_field': False,
            })
            # File extension above preserves the intended SVG type; the digest
            # and field assignment bind bytes to this exact operator-approved asset.
            asset_attachment.sudo().write({'mimetype': mime})
            parameter.set_str(PREFIX + kind, digest)
            parameter.set_str(PREFIX + kind + '_mimetype', mime)
        return {'revision': brand_record.revision, 'scope': 'database', 'service_key': context['serviceKey']}

    def _asset(self, kind, asset, source_company_id):
        if isinstance(asset, str) and STATIC_RE.fullmatch(asset):
            try:
                with open(file_path(asset, filter_ext=('.svg', '.png')), 'rb') as file:
                    raw = file.read()
            except FileNotFoundError as error:
                raise ValidationError(_lt('The configured brand asset does not exist.')) from error
            mime = 'image/svg+xml' if asset.endswith('.svg') else 'image/png'
        else:
            if (not isinstance(asset, dict) or set(asset) != {'checksum', 'mimetype'}
                    or not isinstance(asset['checksum'], str) or DIGEST_RE.fullmatch(asset['checksum']) is None
                    or asset['mimetype'] not in ('image/png', 'image/svg+xml')):
                raise ValidationError(_lt('Asset must be a static path or exact approved attachment checksum.'))
            attachment = self.env['ir.attachment'].sudo().search([
                ('type', '=', 'binary'), ('public', '=', False),
                ('res_model', '=', 'res.company'), ('res_id', '=', source_company_id),
                ('res_field', '=', False), ('name', '=', f'layi_brand_source_{kind}'),
                ('checksum', '=', asset['checksum']), ('mimetype', '=', asset['mimetype']),
            ], limit=1)
            if not attachment:
                raise ValidationError(_lt('Approved attachment not found in the reserved presentation source.'))
            raw, mime = attachment.raw, attachment.mimetype
        data, mimetype = self.validate_image(raw, mime)
        return hashlib.sha256(data).hexdigest(), data, mimetype

    @api.model
    def validate_image(self, raw, mimetype):
        if isinstance(raw, memoryview):
            raw = raw.tobytes()
        elif not isinstance(raw, bytes):
            try:
                raw = bytes(raw)
            except (TypeError, ValueError) as error:
                raise ValidationError(_lt('Image must be a binary PNG or SVG.')) from error
        if not 0 < len(raw) <= 1024 * 1024:
            raise ValidationError(_lt('Image must be a nonempty, at-most-1-MiB PNG or SVG.'))
        if mimetype == 'image/svg+xml':
            return sanitize_svg(raw), mimetype
        if mimetype != 'image/png':
            raise ValidationError(_lt('Image MIME type is not approved.'))
        try:
            return image_process(raw, size=(512, 512), output_format='PNG'), mimetype
        except Exception as error:
            raise ValidationError(_lt('Brand PNG could not be decoded.')) from error

    def unlink(self):
        if not self.env.context.get('layi_brand_operator_deprovision'):
            raise ValidationError(_lt('Brand rows cannot be deleted outside approved application deprovisioning.'))
        return super().unlink()


