# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
from odoo import _, api, fields, models
from odoo.exceptions import AccessDenied


class LayiNativePerson(models.Model):
    _name = 'layi.native.person'
    _description = 'Exact external person to ordinary native user; display/email are not authority'
    _user_unique = models.Constraint('UNIQUE(native_user_id)', 'One external person per native identity.')
    _subject_unique = models.Constraint('UNIQUE(subject_uri)', 'One exact external subject per native user.')
    native_user_id = fields.Many2one('res.users', required=True, readonly=True, ondelete='restrict', index=True)
    subject_uri = fields.Char(required=True, readonly=True)
    external_user_id = fields.Char(required=True, readonly=True)
    issuer = fields.Char(required=True, readonly=True)
    membership_evidence = fields.Char(required=True, readonly=True)
    provider_employee_id = fields.Char(required=True, readonly=True)
    active = fields.Boolean(default=True, required=True, readonly=True)

    @api.model
    def bind(self, user, *, subject_uri, external_user_id, issuer, membership_evidence):
        if (len(user) != 1 or not isinstance(subject_uri, str)
                or not subject_uri.startswith('urn:layi:person:') or len(subject_uri) > 512
                or not isinstance(external_user_id, str) or len(external_user_id) < 8
                or not issuer or not isinstance(issuer, str)
                or not membership_evidence or not isinstance(membership_evidence, str)
                or user.share or not user.has_group('base.group_user')
                or user.has_group('base.group_system')
                or not user.has_group('layi_native_workspace.group_layi_native_operator')):
            raise AccessDenied(_('Person binding must identify an ordinary mapped internal employee.'))
        values = {'subject_uri': subject_uri, 'external_user_id': external_user_id,
                  'issuer': issuer, 'membership_evidence': membership_evidence,
                  'provider_employee_id': f'odoo://res.users/{user.id}/employee', 'active': True}
        current = self.search([('native_user_id', '=', user.id)], limit=1)
        if current:
            if any(current[field] != value for field, value in values.items()):
                raise AccessDenied(_('A native human cannot be silently rebound to a different external subject.'))
            return current
        # Names/email are rendered facts only; server provisioning binds exact
        # OIDC/subject + Paperclip membership and this new immutable native UID.
        return self.create({'native_user_id': user.id, **values})

    def current(self):
        row = self.search([('native_user_id', '=', self.env.uid), ('active', '=', True)], limit=1)
        if (not row or self.env.su or self.env.user.share
                or not self.env.user.has_group('base.group_user')
                or self.env.company not in self.env.user.company_ids
                or not self.env.user.has_group('layi_native_workspace.group_layi_native_operator')):
            raise AccessDenied(_('Current native identity is not an exact active mapped employee.'))
        return row

    def mapped_users(self, ids, **kwargs):
        if any(type(value) is not int or value < 1 for value in ids):
            raise AccessDenied(_('Native people references must be numeric exact res.users IDs.'))
        people = self.env['res.users'].browse(ids).exists()
        bindings = self.search([('native_user_id', 'in', people.ids), ('active', '=', True)])
        if (len(people) != len(bindings) or any(not user.active or user.share
                or not user.has_group('base.group_user') or self.env.company not in user.company_ids
                or not user.has_group('layi_native_workspace.group_layi_native_operator') for user in people)):
            raise AccessDenied(_('All participants must be current native mapped employees.'))
        return people

    def directory(self, ids=None):
        self.current()
        bindings = self.search([('active', '=', True),('native_user_id.company_ids', 'in', self.env.company.ids)])
        users = bindings.mapped('native_user_id') if ids is None else self.mapped_users(ids)
        return [{**self.env['layi.native.person'].person_payload(user)}
                for user in users
                if user in bindings.mapped('native_user_id')]

    def person_payload(self, user):
        binding = self.search([('native_user_id', '=', user.id), ('active', '=', True)], limit=1)
        groups = user.all_group_ids
        return {
            'nativeUserId': user.id, 'personRef': binding.provider_employee_id,
            'groupIds': groups.ids, 'companyIds': user.company_ids.ids,
            'presence': user.im_status or 'unknown', 'sourceRevision': binding.write_date.isoformat() if binding.write_date else 'unversioned',
        }
