# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
"""Read-only derivation of ``app_tool_action`` from declared Odoo metadata.

Task 49 T0 / ADR-027 Level-2. ``LayiAppToolAction`` derives the addressable
action set for the apps a binding exposes; it reads Odoo's declared metadata
(``ir.model``, ``ir.model.fields``, ``ir.model.fields.selection``,
``ir.actions.server``, button XML) and never writes, executes, or proxies ORM.

The module deliberately owns **no** registry, no receipt model and no tool
system: those remain ``layi_service_operation_registry``,
``layi.crm.operation.receipt`` and Ankole's ``ToolCatalog`` (ADR-027 §6).
"""
from . import derivation
