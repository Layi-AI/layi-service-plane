# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
{
    'name': 'Layi CRM project confinement',
    'version': '1.1',
    'category': 'Services/Layi',
    'summary': 'Two private, project-confined CRM service operations.',
    'author': 'Layi',
    'license': 'LGPL-3',
    'depends': ['crm', 'layi_service_operation_registry'],
    'data': [
        'security/layi_scope_security.xml',
        'data/qualified_stage.xml',
    ],
    'application': False,
    'installable': True,
}
