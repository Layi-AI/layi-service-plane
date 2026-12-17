Layi reseller workspace presentation
=======================================

This addon controls the customer-facing presentation of the installed Layi
application. **It does not claim to white-label every native Odoo administration,
app store, invitation, report, mail, point-of-sale, or debug screen.** Those
screens must be approved and scoped separately before customer access.

Single database, one presenting brand
-------------------------------------

Brand scope is the **whole database**, including login, public errors, PWA
metadata, favicon and native authenticated chrome. Sales and Marketing can share
this one presentation in the same application database. A shared reseller DB
cannot give each customer project its own brand. To give two resellers different
names/logos, use independently provisioned databases (and an operator endpoint
per reseller application), or a separately authorized isolated service install.
The model deliberately has no consumer project directory, ambient identity or
project-ID selector.

Browser queries, hosts, company numbers, database manager form labels and project
IDs cannot select a brand. A DB-wide parameter/mapping does not extend native
permissions or change the service identity. No SSO/session endpoint is introduced.

Approved operator provisioning
------------------------------

The private ``layi.workspace.brand.config.provision(assertion, payload)`` method
is called by the **operator's server provisioning transaction**, not an
application UI or public RPC route. Supply the signed assertion and exact
``tokenHash`` from existing ``layi_workspace_auth`` configure authority, and an
explicit reserved internal ``res.company`` source ID/``layi_brand_operator_provision``
context. The addon verifies the existing company/project/service/nonadmin UID
mapping, the ``configure`` purpose and the exact native application database,
then checks the operator's presentation provisioning group. This grants no
customer or backend-administration authority.

Example of server-only invocation after operator admission::

    payload = {
        'tokenHash': consumed_hash,
        'brand': {
            'display_name': 'Reseller Workspace',
            'short_name': 'Reseller',
            'support_message': 'Contact your reseller support team.',
        },
        'assets': {
            'logo': 'layi_workspace_brand/static/img/logo.svg',
            'icon': 'layi_workspace_brand/static/img/reseller_favicon.placeholder.svg',
        },
    }
    receipt = env['layi.workspace.brand.config'].with_context(
        layi_brand_operator_provision=True,
        layi_brand_source_company_id=reserved_internal_company.id,
    ).with_user(configured_native_operator).provision(assertion, payload)

``layi_workspace_auth.native_database_ref`` must match the configured native
application database. It is an opaque reference, never a browser-provided name.
The default is Layi and our distinct inert SVG image. Both title and logo change
with the database configuration. ``web.web_app_name`` remains Layi on upgrades;
a custom provisioned name takes precedence.

Assets must be a fixed addon-local registered static SVG/PNG or an exact
operator-created private binary attachment on the reserved internal company,
named ``layi_brand_source_logo``/``layi_brand_source_icon``. For the latter,
supply ``{'mimetype': 'image/svg+xml', 'checksum': sha256_of_approved_bytes}``
(or ``image/png``). Only the matching immutable bytes are copied. Remote URLs,
arbitrary paths, unsanitized HTML/scripts, and generic attachment IDs are not
accepted. SVG processing rejects active/foreign content, event handlers,
external resource references, and CSS. Output is bounded to 1 MiB before
processing. Do not use an arbitrary filesystem path: the server rejects it.

No database/manager public naming
---------------------------------

Manager pages reuse upstream rendered native form fragments, replacing only the
outer presentation/logo and user-visible labels. They use safe non-default Layi
image paths and restrictive CSP, with random matching script nonces and no
wildcard script allowance. Database-manager exceptions are handled by the same
customer-facing public error shape, not echoed as tracebacks/exception messages.

If no trusted explicit DB mapping is available, the external management wrapper
cannot make an ORM brand choice, and therefore uses fixed safe server values and
bundled Layi graphics, never another reseller's labels. The upstream no-DB
404 core fallback is a separate server-level deployment consideration: ordinary
brand requests/404s are covered by this addon, but complete interception of
unmatched DB-free core errors is **not claimed** by ``ir.http`` overrides.
Operators should enforce their service router/DB binding and test it separately.

Explicit technical/attribution boundary
---------------------------------------

The following upstream strings remain deliberately, for operators/license/source
provenance, not customer impersonation:

* ``odoo.*`` Python package, model/controller class/type names, ``web.assets_*``
  bundle names, JSON exception/data ``name`` and traceback stack content, and
  normal static/server request logs. We never counterfeit a traceback or log
  source as a reseller. Appliance operators retain source attribution and LGPL
  notices; the native admin settings' **Odoo S.A.**/**GNU LGPL** information is
  not removed from technical administration.
* Error dialog technical details retain underlying ``odoo.exceptions.*`` names,
  upstream component metadata and code paths. Generic visible titles use the
  configured name. Copying or sharing diagnostics is an operator action.
* Native **Manage Databases**, database record/operation names, schema field
  descriptions and upstream technical identifiers are retainable for operators
  and required migrations. Upstream docs/support/upgrade/contact/IAP/subscription
  content and third-party app modules are not covered by this presentation-only
  addon. Operator role/source attribution may name upstream products.
* Source files, README/legal licenses and upstream licensing/source attribution
  stay intact. License display and telemetry/IAP consent behaviors are distinct
  from display branding; **no provider activation or spending is authorized.**

Administrators must separately narrow user access. Complete native backend,
third-party screen, email, report, storefront, kiosk, POS, OAuth provider,
admin app catalog, operator log, PHP console, module/debug/QUnit and all
server-wide fallback white-label behavior is outside this addon's supported
claim. Approved customer-facing views must be browser/translation/role audited
before deployment; no general "all-Odoo-branded" warranty is implied.

Validation
----------

``python -m py_compile`` is scoped to this addon. Odoo tests are under
``tests/`` and exercise parameter resolution, title/favicon, public errors,
manager-page CSP, immutable assets, SVG/path rejection, operator signing/current
mapping and one-DB/two-brand limitation. A proper instance-level integration
and browser review of actual reseller installations is still required. The
fixture's transport is only a signed synthetic, nonproduction callback testing
mapped authority; it is never a tenant registry or public brand picker.
