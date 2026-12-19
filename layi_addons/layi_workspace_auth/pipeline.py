# SPDX-License-Identifier: LGPL-3.0-or-later


def pipeline_domain(company_id, company_uuid, registry_ref):
    return [
        ('company_id', '=', company_id), ('layi_company_uuid', '=', company_uuid),
        ('layi_registry_ref', '=', registry_ref), ('layi_binding_type', '=', 'direct_company'),
        ('layi_customer_project_id', '=', False), ('type', '=', 'opportunity'),
        ('active', '=', True), ('won_status', '=', 'pending'),
    ]
