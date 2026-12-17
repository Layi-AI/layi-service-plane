# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
{
    'name': 'Layi bounded Sales Account Research interaction',
    'version': '1.0',
    'category': 'Services/Layi',
    'summary': 'Pilot owner-bound Sales research dialog for a lead or contact.',
    'author': 'Layi',
    'license': 'LGPL-3',
    'depends': ['crm', 'layi_workspace_auth'],
    'data': [
        'security/interaction_security.xml',
        'views/interaction_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'layi_agent_interaction/static/src/interaction/**/*',
        ],
    },
    'application': False,
    'installable': True,
}
