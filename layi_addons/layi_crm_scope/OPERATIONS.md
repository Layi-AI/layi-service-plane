# Native bounded operation bridge

## Installed private worker registry

`layi_crm_scope.native_registry_read` supplies only signed employee, installed
scope, and exact `res.partner` identity lookups. The three fixed POST paths are
`/layi/internal/odoo/workspace/employee`, `/registry`, and `/record-identity`.
Each accepts its bounded JSON body and `X-Layi-Native-Registry-Signature`, the
lowercase HMAC-SHA256 hex of the exact bytes using the independently configured
`layi_crm_scope.private_interaction_hs256_key` (at least 32 bytes). Valid
responses are signed with the same header over the response bytes before the
Paperclip inspector parses them. No path
accepts a model/method, SQL/domain, database name, or arbitrary UID search.
The selected active `layi_crm_scope.operation_registration` must exactly match
company, application, database, nullable customer project and native UID; the
UID is a confined non-admin/non-superuser internal employee. Record lookup
re-checks the active installed read binding, record scope, company and active
contact. Registry-ref/UID identities remain server-derived; no Paperclip secret,
actor, job or tool authority is accepted by these lookups. Durable Paperclip
registry membership remains the authority and can add qualified business
registry rows without making the legacy test mirror generally executable.


Authentication uses the existing `layi_crm_service` scoped Odoo API-key Bearer
credential; ingress service JWT issuance/verification is outside this addon.
A configured `layi_crm_scope_registry` adapter must perform the live registry
lookup and signature admission. No live resolver is provided here. The native
`layi.scope.registry` mirror is not a production bootstrap or a body-controlled
registry.

## Invoke

`POST /layi/v1/registry/operations` with `Content-Type: application/json`,
`Authorization: Bearer <native-scoped-API-key>` and header:

```
X-Layi-Trust-Binding: compact-JSON.base64url-HMAC-SHA256
{"v":"layi.odoo.trusted-binding.v1","registry_ref":"<uuid4>","sha256":"<lowercase SHA256 of exact UTF-8 raw POST body>"}
```

The unsigned signature is base64url without padding. The signature covers the
exact compact JSON before the last dot. The command preserves the required
legacy v1 keys/version/revision and adds exactly: `application_binding_id`,
`service_binding_id`, `requested_operation`, `actor`, and `origin`, replacing
`agent_id` and `task_id`. `id`, `request_id` and `operation_id` remain distinct
correlation identities; `command`,
`requested_operation.name`, `company_id`/`operator_company_id`, and both project
 Both binding IDs are UUID4. The actor is strictly
`{actor_class:human|worker,actor_id[,agent_id]}`; worker actors require an
`agent_id` and `{task_id,run_id,job_id}` origin; human actors omit both. The
registry validates these identities, current epoch, and app/service pair, not
body assertions alone.

Only `crm.contacts.read` and `crm.opportunities.create` dispatch. Their bodies
use the existing bounded allowlists. A receipt persists one `receipt_id` and the
exact canonical command before the SQL transaction commits; every replay
revalidates current authority and immutable identity.

## Native integration service invocation

`POST /layi/v1/service/registry/operations` verifies the integration service JWT's
service/application pair, command/request/operation identity, company/delegated
project, actor/origin, operation and authority epoch. Its exact active registered
scope selects a confined internal UID, never a generic employee or superuser. When
`X-Layi-Operation-Authority` is supplied, its HMAC also binds the exact raw-body
SHA-256 and installed registry. No secret or raw stored command is returned.

## Recover

`GET /layi/v1/registry/operations/<command_id>` requires the same native API
credential and no request body. Upstream signs the original full command:

```
X-Layi-Trust-Binding: compact-JSON.base64url-HMAC-SHA256
{"v":"layi.odoo.trusted-binding.v2","registry_ref":"<uuid4>","command":<original-full-command>}
```

No derived body digest is trusted for reception. The server hashes that signed
original command itself and compares the URL command UUID, stored receipt,
stored registry reference, operation, actor/origin, service pair, company/project,
and current authority epoch. Wrong-project/revoked requests receive `403`;
unknown valid commands receive `404`; no CRM records are disclosed.

The old `/layi/v1/crm/contacts/read` and
`/layi/v1/crm/opportunities/create` routes retain their original v1 envelope and
receipt fields. They use the same signature v1 header and exact legacy registry
checks. In both paths `service_key` is currently `sales`.

> Test mirror persistence and `layi_crm_scope_fixture_registry` are for
> synthetic fixtures only and must never be enabled in production.

## Qualified opportunity projection (native extension)

`crm.opportunities.create` accepts the existing named business body plus an optional
strict `qualification: {native_stage: "qualified"}` field. It selects the existing
canonical native `Qualified` stage inside the same transaction. The return receipt
includes the immutable registry-derived `record_uid`; only when the actual post-write
native stage is that configured Qualified stage does `details.native_qualification`
expose a bounded stage/contact fact. Other create results remain execution receipts,
not qualified business outcomes. A Goal registration must separately match exact
stage ID/revision and contact; it cannot be accepted from a body claim, arbitrary
stage, or model prose.

`layi.crm.qualified_outcome.publisher.project/2` re-reads the original native receipt
and command, re-admits the current service scope, and returns those signed native
facts for ordinary Goal admission. This is a bounded recoveries/readback extension,
not a new event outbox or bypass of ordinary Odoo operation access. It never accepts
a caller-defined company/project, model/method or goal from untrusted receipt data.
