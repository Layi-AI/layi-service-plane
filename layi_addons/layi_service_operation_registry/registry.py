# SPDX-License-Identifier: LGPL-3.0-or-later
"""Finite extension point in the already private signed native gateway."""
from odoo.exceptions import AccessDenied

_OPERATIONS = {
    'crm.contacts.read': 'sales', 'crm.opportunities.create': 'sales',
    'crm.attachments.read': 'sales', 'crm.results.release': 'sales',
    'communication.sms.send': 'communication', 'communication.sms.readback': 'communication',
}


def supported(operation):
    return operation in _OPERATIONS


def service_for_operation(operation, legacy=False):
    try:
        return _OPERATIONS[operation]
    except (KeyError, TypeError) as error:
        raise AccessDenied('Unknown named native operation') from error


def execute(scoped, command):
    if (command['command'] not in {'communication.sms.send', 'communication.sms.readback'}
            or service_for_operation(command['command']) != scoped.env.context.get('layi_service_key')):
        raise AccessDenied('Wrong native service for this operation')
    if command['command'] == 'communication.sms.send':
        from .lock import lock_effect
        lock_effect(scoped, command)
    try:
        operations = scoped.env['layi.communication.operations']
    except (KeyError, AccessDenied) as error:
        raise AccessDenied('Native SMS addon is not installed') from error
    return operations._execute_registered(command)
