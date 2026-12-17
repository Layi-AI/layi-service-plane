"""Native whole-host Odoo workspace provider (Task45).

Fixed native commands over ``discuss.channel`` and contributed ``mail.thread``
records. Host apps supply ``ThreadDescriptor`` dictionaries with exact
``scope, descriptorVersion, modelRef, recordId, context, digest`` values through
``_extension_manifest`` and ``_thread_descriptor``, plus native message ACLs;
the central provider does not enumerate application models.

``layi.workspace.source-event.v1`` persists native changes and commits callbacks
only after the transaction. ``layi.workspace.delivery.v1`` holds fixed receipts;
these are never worker/business completion proof. The server provisioner must
supply the registered std.contractual handoff; this addon does not assume a
platform-wide std.contractual Python package exists. Task44/46 own external
Paperclip issue/run/worker and Ankole authority; provider-local schema checks
are not membership or run-completion evidence.
"""
from . import controllers, models
