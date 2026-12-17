# SPDX-License-Identifier: LGPL-3.0-or-later
{
    'name': 'Layi native Email Marketing configuration boundary',
    'version': '1.0',
    'category': 'Services/Layi',
    'summary': 'Per-company native Email Marketing readiness and bounded, idempotent enqueue.',
    'author': 'Layi',
    'license': 'LGPL-3',
    # mass_mailing is OPTIONAL on purpose: Community 'mass_mailing' owns the
    # native Email Marketing transport, but this boundary must install and
    # report an explicit 'unsupported' capability when it is absent rather than
    # fail to install or silently no-op. See models/operations.py.
    #
    # layi_communication_workspace is required so the bounded Email Marketing
    # enqueue reuses the single reviewed 'communication' native service surface
    # (_execute_registered / _send_once / _mark_uncertain / _projection) instead
    # of inventing a second dispatch or scheduler.
    'depends': [
        'layi_crm_scope',
        'layi_service_operation_registry',
        'layi_communication_workspace',
    ],
    'data': ['security/email_marketing_security.xml'],
    'installable': True,
    'application': False,
}
