# SPDX-License-Identifier: LGPL-3.0-or-later
{
    'name': 'Layi direct-company communication operations',
    'version': '1.0',
    'category': 'Services/Layi',
    'summary': 'Registered worker SMS using one native company Twilio configuration.',
    'author': 'Layi',
    'license': 'LGPL-3',
    'depends': ['layi_crm_scope', 'layi_service_operation_registry', 'sms_twilio'],
    'data': ['security/communication_security.xml'],
    'installable': True,
    'application': False,
}
