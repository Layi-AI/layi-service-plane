# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
{
    'name': 'Layi reseller workspace presentation',
    'version': '1.0',
    'category': 'Services/Layi',
    'summary': 'Database-scoped, server-provisioned workspace titles and presentation.',
    'author': 'Layi',
    'license': 'LGPL-3',
    'depends': ['layi_workspace_auth'],
    'data': [
        'security/layi_workspace_brand_security.xml',
        'data/ir_config_parameter.xml',
        'views/brand_promotion.xml',
        'views/webclient_templates.xml',
        'views/error_page.xml',
    ],
    'assets': {
        'web.assets_web': [
            'layi_workspace_brand/static/src/js/webclient_brand.js',
            'layi_workspace_brand/static/src/xml/error_dialogs.xml',
        ],
    },
    'post_init_hook': 'post_init_hook',
    'application': False,
    'installable': True,
    'icon': '/layi_workspace_brand/static/description/icon.svg',
}
