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

See the operator documentation for configuration and manual verification.
