Layi native workspace admission
==============================

``layi_workspace_auth`` separates Paperclip membership from a native Odoo login.
A signed context-only worker proof never sets a cookie. Browser entry uses an
explicit, opt-in native HTTP assertion exchange, consumes the chosen mapping's
single-use Paperclip ticket, and then invokes Odoo 20's real
``odoo.http.session.authenticate(session, env, credential)`` for the checked
nonadmin user.

There is no login/email/UID/database selector, arbitrary ``next`` URL,
``execute_kw``, global project cookie, or provider-token forwarding.

The application must mount only the configured HTTPS operator transport and
HTTPS Paperclip membership-consume callback. The human account must already have
a registered exact issuer+subject and operator-provisioned native mapping.
A password login or Paperclip member record cannot create a native employee.
Local explicit test-only provisioning is disabled unless deliberately configured
on an isolated, disposable Odoo database with its own signed operator credentials.

Direct service launch
---------------------

The operator must register the deployment, provision each employee mapping and
verify service readiness before enabling sign-in. The service overlay supplies
``LAYI_ODOO_INTERACTIVE_HANDOFF`` (off by default), the HTTPS control origin
``PAPERCLIP_AUTH_PUBLIC_BASE_URL``, trusted ``LAYI_ODOO_ENTRA_ISSUERS`` and
``LAYI_ODOO_PILOT_`` settings for ``DATABASE_REF``, ``PROVISIONER_USER_ID``,
``SECRET`` and ``OPERATION_SECRET``. Use separate signing keys from the
operator's secret store. Both keys must be at least 32 bytes. Do not use the
Layi login secret. The control plane also needs its registered company,
application, deployment and provisioning references and the native operator
and public origins. The public origin must be the application host for that
environment. Set ``LAYI_ODOO_SALES_BINDING_ID`` and/or
``LAYI_ODOO_MARKETING_BINDING_ID`` to distinct registered service bindings.
``LAYI_ODOO_SCOPE_REGISTRY_REF`` is the optional Sales data partition.

This switch does not enable employee provisioning or authorize a new service.
A fresh launch uses a new one-time proof, even when the browser already has
a mapped session. A service switch is limited to the same human, application,
company and database. The new service replaces the active app-host session;
reopen the previous service from Layi rather than relying on an older tab.
