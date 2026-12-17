# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
{
    'name': 'Layi native workspace provider',
    'version': '1.0',
    'category': 'Services/Layi',
    'summary': 'Provider-wide native Discuss, record threads, people, files and delivery facts.',
    'author': 'Layi',
    'license': 'LGPL-3',
    'depends': ['mail', 'layi_workspace_auth'],
    'data': [
        'security/native_workspace_security.xml',
        'views/native_workspace_views.xml',
    ],
    'application': False,
    'installable': True,
}
