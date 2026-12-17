{
    'name': 'Layi Marketing workspace',
    'version': '1.0',
    'category': 'Services/Layi',
    'summary': 'Curated direct-company customer campaigns, contacts and leads.',
    'author': 'Layi',
    'license': 'LGPL-3',
    'depends': ['mass_mailing', 'crm', 'layi_workspace_auth', 'layi_workspace_brand', 'layi_native_workspace'],
    'data': [
        'security/marketing_workspace_security.xml',
        'templates/marketing_workspace.xml',
    ],
    'assets': {
        'layi_marketing_workspace.assets': [
            '/layi_marketing_workspace/static/src/css/workspace.css',
        ],
    },
    'application': False,
    'installable': True,
}
