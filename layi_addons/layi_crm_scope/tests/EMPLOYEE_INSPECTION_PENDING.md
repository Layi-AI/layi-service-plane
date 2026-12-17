# Required workspace employee inspection — pending, not implemented

The existing integration gateway cannot return employee inspection: its
operation registry and exact command schema admit only the two native CRM
operations. That is deliberate; arbitrary UID/member/model/method fields,
`workspace.employee.read`, and `res.partner.execute_kw` are not supported.

A separately specified service contract is required before exposing
`POST /layi/internal/odoo/workspace/employee` on a private Odoo service provider.
Its exact body/response scope is:

```json
{"version":1,"scope":{"companyId":"<uuid>","applicationId":"<uuid>","customerProjectId":"<uuid-or-null>","nativeDatabaseRef":"<uuid>","odooNativeUserId":42}}
```

```json
{"employee":true,"active":true,"administrator":false,"superuser":false,"companyId":"<uuid>","applicationId":"<uuid>","nativeDatabaseRef":"<uuid>","odooNativeUserId":42}
```

The provider must independently verify `X-Layi-Interaction-Signature`
(`base64url(HMAC-SHA256(raw request body, configured private key))`), re-resolve
the installed application/database and registered native employee/company, and
report only that current authenticated employee. No body-selected UID, arbitrary
model/method, session/ticket authority, admin/superuser-selected identity, or
Paperclip outbound call is allowed.

This addon does **not** currently have the required private service-provider
identity-verification pathway or configured interaction HMAC secret. Therefore
the endpoint remains pending and unauthenticated UID inspection is intentionally
unavailable. The integration HS256/gateway keys are existing operation contracts
and must not be reused as a portability or credential fallback without an
explicit signed service specification and install/secret wires. Do not assert
the proposed response in tests until that public provider API and secret
configuration exist and are verified independently.
