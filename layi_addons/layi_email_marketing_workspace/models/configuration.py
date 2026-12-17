# SPDX-License-Identifier: LGPL-3.0-or-later
"""Per-company native Email Marketing configuration boundary.

This addon records, for one Odoo company, whether a **native** Email Marketing
transport is configured, which *installed* native module owns it, and the
readiness state of every lifecycle stage. It is deliberately a *boundary*:

* It never reads, copies, proxies or caches any provider token. There is no
  Gmail/Google/Odoo OAuth or SMTP credential field here, and no code path that
  would select one. Email authentication belongs to the native ``ir.mail_server``
  row configured by the company owner, not to this boundary.
* ``mass_mailing`` (Community) is the only native transport owner it recognises.
  ``marketing_automation`` is Enterprise and is never depended on or accepted.
* When ``mass_mailing`` is not installed the readiness is the explicit
  ``unsupported`` state — never a silent no-op and never a fabricated success.

The bounded effect itself lives in ``models/operations.py`` and is registered
through ``layi_service_operation_registry`` exactly like the direct-company SMS
operations addon (``layi_communication_workspace``).
"""

from odoo import api, fields, models
from odoo.exceptions import AccessDenied

# The single native transport this boundary will ever name. Anything else —
# including Enterprise ``marketing_automation`` — is refused, not fallback.
NATIVE_TRANSPORT_MODULE = 'mass_mailing'
NATIVE_TRANSPORT_MODEL = 'mailing.mailing'
UNSUPPORTED = 'unsupported'

# Lifecycle stages mirror the provider-neutral channel contract
# (paperclip/packages/shared/src/channel-contract.ts, layi.channel-contract.v1).
STAGES = ('allow', 'configure', 'verify', 'scoped_invoke', 'deliver', 'history')

# Explicit, reviewable refusals. Every one is a thing a naive integration would
# do and this boundary must not.
REFUSED = [
    'arbitrary-gmail-token-reuse',
    'generic-orm',
    'second-scheduler',
]

READY_STATES = frozenset({'ready'})


class LayiEmailMarketingConfiguration(models.Model):
    """Native Email Marketing readiness for exactly one direct company.

    One row per company. The row is host/provisioner written; the confined
    worker service role has no create/write route (see security xml).
    """

    _name = 'layi.email.marketing.configuration'
    _description = 'Native Email Marketing transport readiness for one company'
    _company_unique = models.Constraint(
        'UNIQUE(company_id)',
        'One native Email Marketing configuration per company.',
    )

    company_id = fields.Many2one(
        'res.company', required=True, index=True, readonly=True, ondelete='restrict',
    )
    native_company_uuid = fields.Char(
        related='company_id.layi_company_uuid', readonly=True,
    )
    # Which installed native module owns the transport. Empty when none does.
    transport_module = fields.Char(
        readonly=True, help='Installed native module that owns the transport, if any.',
    )
    transport_model = fields.Char(
        readonly=True, help='Native model the bounded operation drives, if any.',
    )
    # Recorded readiness is never authoritative: _readiness recomputes it live so
    # an uninstalled/upgraded module can never leave a stale 'ready' behind.
    recorded_state = fields.Selection(
        [
            ('unsupported', 'Unsupported — no native transport installed'),
            ('unconfigured', 'Native transport installed, sender not configured'),
            ('ready', 'Native transport configured'),
        ],
        required=True, default=UNSUPPORTED, readonly=True,
    )
    sender_email = fields.Char(
        readonly=True, help='Company default outgoing address; not a credential.',
    )
    transport_reference = fields.Char(
        readonly=True,
        help='Opaque native transport indicator (stock mail server present); never a token.',
    )
    active = fields.Boolean(required=True, default=True, readonly=True)

    @api.model
    def transport_installed(self):
        """True only when the installed Community native transport is present."""
        return bool(self.env['ir.module.module'].sudo().search_count([
            ('name', '=', NATIVE_TRANSPORT_MODULE),
            ('state', '=', 'installed'),
        ])) and NATIVE_TRANSPORT_MODEL in self.env

    @api.model
    def _company_uuid(self, company):
        return company.sudo().layi_company_uuid or ''

    def _readiness(self):
        """Return the live, fail-closed readiness of this company's transport.

        ``unsupported`` is returned when the native module is absent, the
        transport model is missing, or the company is not the caller's own
        company. A recorded ``ready`` alone is never trusted.
        """
        self.ensure_one()
        company = self.company_id
        installed = self.env['ir.module.module'].sudo().search_count([
            ('name', '=', NATIVE_TRANSPORT_MODULE),
            ('state', '=', 'installed'),
        ]) and NATIVE_TRANSPORT_MODEL in self.env
        if not installed:
            return self._readiness_payload(
                UNSUPPORTED, 'native_email_marketing_module_absent',
                'The Community mass_mailing module is not installed on this database.',
            )
        if not company.layi_company_uuid or company != self.env.company:
            return self._readiness_payload(
                UNSUPPORTED, 'different_native_company',
                'Only the configured native company may use this transport.',
            )
        # Never read ir.mail_server credentials or google tokens here. Presence,
        # not secret material, decides readiness.
        if not company.email:
            return self._readiness_payload(
                'unconfigured', 'native_sender_missing',
                'The company has no default outgoing address for native mail.',
            )
        return self._readiness_payload(
            'ready', None,
            'Native Community mass_mailing owns the transport for this company.',
        )

    def _readiness_payload(self, state, reason, detail):
        """Bounded readiness document; carries no secret and no token."""
        return {
            'contract': 'layi.email-marketing.readiness.v1',
            'state': state,
            'reason': reason,
            'detail': detail,
            'transport': {
                'owner': NATIVE_TRANSPORT_MODULE if state != UNSUPPORTED else None,
                'model': NATIVE_TRANSPORT_MODEL if state != UNSUPPORTED else None,
            },
            'stages': [
                {'stage': stage, 'state': _stage_state(stage, state)}
                for stage in STAGES
            ],
            'unsupported': list(REFUSED),
        }

    @api.model
    def _for_company(self, company):
        """Return the host-provisioned configuration for one company, or None."""
        if not company:
            return None
        return self.sudo().search([('company_id', '=', company.id), ('active', '=', True)], limit=2)

    @api.model
    def manifest(self):
        """Provider-style manifest for the transport boundary.

        Reports the same explicit ``unsupported`` list as the readiness payload
        so a consumer can never infer a capability this boundary refuses.
        """
        company = self.env.company.sudo()
        configuration = self._for_company(company)
        readiness = (
            configuration._readiness()
            if configuration and len(configuration) == 1
            else self._readiness_payload(*self._absent_readiness(company))
        )
        return {
            'contract': 'layi.email-marketing.manifest.v1',
            'provider': 'odoo-community',
            'companyUuid': self._company_uuid(company) or None,
            'status': readiness['state'],
            'features': {
                'nativeModels': [NATIVE_TRANSPORT_MODEL] if READY_STATES.intersection({readiness['state']}) else [],
                'delivery': ['idempotent', 'committed', 'receipt', 'replay', 'unknown'],
                'transportOwnership': 'installed-native-module-only',
            },
            'readiness': {
                'nativeEmailMarketing': readiness['state'] == 'ready',
                'nativeModuleInstalled': readiness['state'] != UNSUPPORTED,
            },
            'unsupported': list(REFUSED),
        }

    @api.model
    def _absent_readiness(self, company):
        """Readiness for a company with no configuration row yet."""
        installed = self.env['ir.module.module'].sudo().search_count([
            ('name', '=', NATIVE_TRANSPORT_MODULE),
            ('state', '=', 'installed'),
        ]) and NATIVE_TRANSPORT_MODEL in self.env
        if not installed:
            return (UNSUPPORTED, 'native_email_marketing_module_absent',
                    'The Community mass_mailing module is not installed on this database.')
        return (UNSUPPORTED, 'native_transport_not_provisioned',
                'No native Email Marketing configuration row is provisioned for this company (%s).'
                % (company.layi_company_uuid or company.id))

    def _assert_ready(self):
        """Fail closed unless the live readiness is ``ready`` for this company."""
        self.ensure_one()
        readiness = self._readiness()
        if readiness['state'] != 'ready':
            raise AccessDenied(
                'Native Email Marketing is not ready: %s' % readiness['reason'],
            )
        return readiness


def _stage_state(stage, readiness):
    """Map a company readiness onto the canonical lifecycle stages.

    ``unsupported`` is terminal and is propagated verbatim; a gap is never
    coerced to ``ready``.
    """
    if readiness == UNSUPPORTED:
        return UNSUPPORTED
    if stage in ('allow', 'configure'):
        return 'ready' if readiness == 'ready' else 'required'
    if stage == 'verify':
        return 'ready' if readiness == 'ready' else 'pending'
    if stage == 'scoped_invoke':
        return 'ready' if readiness == 'ready' else 'blocked'
    return 'pending'
