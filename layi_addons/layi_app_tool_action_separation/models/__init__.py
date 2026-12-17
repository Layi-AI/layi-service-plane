# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
"""Task 49 T3/T4 separation proofs over the T0 derivation.

This module owns **no** registry, receipt model or tool system: it extends
``layi.app.tool.action`` with the authored-vs-derived classification and the
fence / fail-closed / no-passthrough proofs (ADR-027 §3.1/§5/§7 acceptance
3/6/7/8). The finite vocabularies it reads remain
``layi_service_operation_registry``, ``layi.crm.operation.receipt`` and
Ankole's ``ToolCatalog`` (ADR-027 §6 non-duplication).
"""
from . import separation
