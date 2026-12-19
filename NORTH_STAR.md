# Layi Odoo Service Layer — North Star

Status: **Owner-directed target architecture; inventory/contract planning, not implemented behavior**  
Revised: **2026-12-16 — owner-directed native-provider scope + Module 45 draft evidence**  
Source baseline: **Odoo Community 20.0**, commit `ef61dbd2e967a67f3e094a4bdbf1d054d92f99ee`  
Parent authority: [`Layi North Star`](../docs/NORTH_STAR.md)  
Work tracking: [`Module 42 — Odoo business-service layer`](../tasks/42-odoo-service-layer-todo.md)

This document governs the **Odoo-owned end-customer application/service layer**. It resolves the earlier ambiguity about preserving the native end-customer Marketing product: **Odoo replaces it; `layi-marketing` becomes `layi-agency`, the reseller/control workspace.** Existing product behavior and customer data are not removed or migrated by this decision alone. Each production migration needs evidence and an approved rollback/reconciliation plan.

## 1. Product decisions

1. **Odoo is the operational application and service layer for end customers.** Community is the first baseline. A separately supported OCA addon, hosted Layi connector, or explicitly licensed Enterprise module may fill a measured gap; no Enterprise source is imported/perpetually retained under Community without appropriate rights.
2. **Each Layi customer offering maps to selected Odoo applications per customer database**, not one forced global application stack. Installing a service is distinct from user authentication, provider consent, record migration, commercial entitlement, worker access, provider qualification and business readiness.
3. **Odoo views are eventually modified for ordinary end customers.** Operators can retain the comprehensive native backend UI. Customers get a deliberate, branded, role-appropriate journey over Odoo applications. Do not simply expose the complete ERP backend or iframe hundreds of upstream screens and call that a finished customer product.
4. **`layi-marketing` becomes `layi-agency`**. Its ongoing responsibility is resellers and their workforces, agency installations, staff membership, agency branding/domains, agency public presence, client-account onboarding, commercial plans/approval/lifecycle, agency-to-project mappings, delivery oversight, and migration/audit. It ceases to be the end-customer CRM, booking, campaign/content, website, commerce and communication application.
5. **Layi is not reselling a generic clone of Odoo.** The differentiation is the coherent client-service package, narrowed workflows, agency/reseller management, governed Layi specialists, provider-independent operations and verified business outcomes. Existing open-source attribution remains required.
6. **Retain/refactor existing agency investment.** Do not adopt Directus AgencyOS, FlowEngine or another CRM/agency portal merely because it claims agency functionality. Competent human staff agency workflows are better served by the existing domain models plus the new customer Odoo boundary than a second CRM/invoice platform.

### App coverage and Overview (owner direction, 2026-12-18)

Target broad coverage of [Odoo's business app catalog](https://www.odoo.com/page/all-apps) alongside Software Factory, Cybersecurity, SRE/DevOps and software Quality Assurance. This is a coverage target, not permission to install everything. Keep the public catalog, the application's actual installable modules and the reviewed Layi services distinct.

Every customer-facing app, including Sales and Marketing, needs an **Overview** in its workbench. Show an app-specific measure with units, period and comparison or target, a trend or breakdown, and actionable exceptions that open the permitted underlying records. Explain the measure and show its source and last refresh. Do not invent a universal health score or treat task completion as accepted business impact.

Compute aggregates and drill-downs under the same current company, service, role and delegated project authority. Clear previous results on scope change. Distinguish no records, insufficient data, stale evidence, disconnected sources and denied access from measured zero. An overview never grants additional actions or bypasses approval. Verify a real source-to-chart-to-record journey and isolation before calling an app's Overview ready.

#### Worker interaction on the workbench (owner direction, 2026-12-19)

A fully autonomous worker with an admitted goal and current authority executes without a human opening the app. Show plans, next steps and handoffs as updates, not approval prompts. Escalate only the affected action when a genuine decision is reserved or blocked. A question is not consent. Record clicks should carry the current record and revision into the interaction; do not embed the whole Pod or start a second scheduler.

The [direct context panel](./layi_addons/layi_workbench_context/panel.xml) uses the existing signed current-member endpoint with `layi.workspace.context.v1`. Company-level goals and workforce budgets are not allocations to a particular campaign. Use distinct `layi_workspace_auth.sales_service_binding_id` and `layi_workspace_auth.marketing_service_binding_id` in a shared direct application. Apply the service-specific mapping migration and reapprove ambiguous legacy identities before enabling access. Native role/record permissions, actual worker registration, connector authority and business acceptance are independent gates. See [Sales pilot](./layi_addons/layi_agent_interaction/PILOT_DEFAULTS.md) and [Ads destination and limitations](./layi_addons/layi_marketing_ads/README.md). Marketing thread posts are governed source events, not proof of Ankole execution. The existing Ads planner remains a separately authenticated handoff, not a native ad engine.

#### Shared workbench contract (owner approved 2026-12-19)

Use one [workbench add-on](./layi_addons/layi_workbench_context/) for the dashboard editor and manager. Direct Sales and Marketing are the first hosts. New authorized apps expose `_service_widgets()` as a dictionary of stable widget IDs and display labels and render each scoped card with `data-widget` and `data-label`. Use lowercase snake case IDs up to 48 characters, reserve `layout` and the four common IDs (`goals`, `knowledge`, `budget`, `activity`), and keep the combined registry within 48 cards. Supply the verified mapping's `_workbench_shell()` and `_workbench_context()` as `shell` and `desk` to the shared `manager` and `panel` templates. Keep editors off record-only drilldowns. Each app owns the underlying queries, permissions and drilldowns; the editor never executes code or arbitrary models from a layout.

Layouts store only ordered widget IDs. Personal overrides team, team overrides app defaults. Only currently permitted admins/owners publish team revisions. A worker proposal enters preview, not publication. Moving or hiding a card is not an access policy. No deployment is needed to rearrange existing widgets; a new metric requires its provider to be installed and reviewed.

The [Paperclip manager](../paperclip/server/src/services/odoo-mapping/workbench-manager.ts) reuses the canonical Chief of Staff where eligible, or a selected, registered specialist. A question includes the widget identifier, not a page dump or automatic permission to inspect business data. It requires a current worker, active goal, task creation and assignment authority. Read-only observation never starts a job. Use the existing private task for continued conversation. Do not substitute a company manager for a reseller client's dedicated manager: project-scoped access stays unavailable here until separately qualified.

#### Overview implementation recommendation

Use Community 20's [spreadsheet dashboard action](./addons/spreadsheet_dashboard/models/spreadsheet_dashboard.py) for charts, pivots and scorecards and [native Owl widgets](./addons/purchase/static/src/views/purchase_dashboard.js) for actionable queues. Link each app's Overview directly to its own dashboard. Package Layi definitions in optional integration addons following the [Sales registration pattern](./addons/spreadsheet_dashboard_sale/data/dashboards.xml), without modifying upstream definitions or assuming Sales reporting models exist in CRM. [Dashboard viewing](https://www.odoo.com/documentation/20.0/applications/productivity/dashboards.html) does not require promising [full spreadsheet authoring](https://www.odoo.com/page/editions) or an in-browser dashboard editor.

For the first direct-company proof, exclude public snapshots and [sample fallback](./addons/spreadsheet_dashboard/controllers/dashboards_controllers.py). Check both dashboard visibility and source permissions. Filters are not authorization. Keep reseller dashboards blocked until project confinement is proven across aggregates, lists, exports, caches and drill-downs.

#### Services catalog and capability selection — 2026-12-19

[Services](../paperclip/ui/src/features/business-services/BusinessServices.tsx) uses the connector list and setup pattern. The [business catalog](../paperclip/ui/src/features/business-services/service-offerings.ts) follows the public All Apps categories, not the raw installation inventory. The server remains authoritative for activation. Public discovery and service composition can overlap: Live Chat is listed under Website and selected as a Sales capability, not a separate activation. Email Marketing maps to the reviewed Marketing service. Sales Orders, Calendar and To-do are tools, not standalone service entries. Tool preferences are not module installation, connector consent or launch authority.

#### Coverage baseline — 2026-12-18

51 distinct app cards in nine categories on [All Apps](https://www.odoo.com/page/all-apps), excluding navigation and promotions. Comparison against [Community addons](./addons/) identifies functional starting points, not feature parity, license decisions or readiness. The four [engineering services](../tasks/50-engineering-services-todo.md) are additional offerings, not part of this count.

| Category | Community starting point (26) | Partial or uncertain (3) | No clear local equivalent (22) |
|---|---|---|---|
| Website | Website, eCommerce, Blog, Forum, eLearning, Live Chat | — | — |
| Sales | CRM, Sales, Point of Sale | — | Subscriptions, Rental |
| Finance | Invoicing, Expenses | Accounting, Spreadsheets | Documents, Sign, Equity, ESG |
| Inventory & Manufacturing | Inventory, Manufacturing, Purchase, Maintenance | — | PLM, Shop Floor, Quality |
| Human Resources | Employees, Recruitment, Time Off, Fleet | — | Appraisals, Payroll, Referral |
| Marketing | Email Marketing, SMS Marketing, Events, Survey | — | Marketing Automation, Social Marketing |
| Services | Project, Timesheet | — | Helpdesk, Planning, Appointments |
| Productivity | Discuss | Internet of Things | Approvals, Phone, Knowledge, AI |
| Customization | — | — | Studio |

Rollout priority (owner direction, 2026-12-18): finish [Sales and Marketing activation through verified work](../tasks/51-sales-marketing-activation-todo.md) before starting Software Factory. Include Sales (open opportunity value by stage, overdue expected closes) and Marketing (mail delivery and bounce counts by send date, drill into mailings). Follow Software Factory with software QA, SRE and Cybersecurity as their evidence sources qualify. Expand through Community matches by demand; evaluate remaining gaps individually against OCA, licensed Enterprise or independent integrations. Do not assume the Sales service already installs the full Sales app.

### Services architecture

```text
Layi agency / reseller workspace (existing platform, narrowed)
  -  agency identity/domains/brands
  -  staff membership + CoS
  -  client onboarding/commercial approval/lifecycle
  -  Odoo service installation and customer/project reference
  -  evidence/delivery/rollback conservation
                         ↓
     customer project + scoped identity + service manifest
                         ↓
Odoo customer DB / assigned native or Layi-customized views
  -  applications + domain records + operational workflows
  -  dedicated integration modules; exact current permissions
                         ↕
Layi provider connection owner / Layi domain adapters
                         ↕
Google/Meta/Directories/SMS/Social/Email/Payment/others
                         ↕
Paperclip ↔ layi-integration ↔ Ankole
```

Odoo is not a universal "connector aggregator". It may store native operational provider credentials if a chosen connector explicitly assigns ownership there. Otherwise provider effects stay with Layi; an Odoo integration module stores only references and necessary business obligations/receipts.

### Tool ownership and connector mapping (current source contract)

Keep three distinct concepts explicit in implementation names and UI:

| Product operation | Authority and admission | Credential/effect owner |
| --- | --- | --- |
| **Enable Odoo CRM / Marketing** | Paperclip-owned service registry binds the company, direct/reseller purpose, versioned application manifest and opaque database reference. Provisioning does not create provider consent or worker access. | Operator-managed Odoo provisioning transport; no browser database host/name/API key. |
| **Run a scoped Odoo business tool** | A named catalog tool has the normal Paperclip actor/connection installation/agent grant/tool-profile checks **and** a current service/database/operation binding. An agency customer also revalidates project/tenant, task and authority revision at dispatch. `crm.contacts.read` and `crm.opportunities.create` are first bounded operations, not examples of generic ORM access. | `layi-integration` authenticates explicitly server-registered registry transport. Native Odoo business module owns a transaction+receipt, returns current records/evidence; Ankole retains its run. Agents never select a DB or invoke a model/method. |
| **Gmail / Twilio / other provider effects** | Existing filter path: company/project → installed connection → active grant → delegated agent/tool profile → current task and permission policy. Provider consent is a separate gate from the service binding; enabling CRM never activates provider access. | Existing Paperclip OAuth renewal, secret vault, connector-specific executor and provider callback semantics remain authoritative. Odoo receives a result/reference/receipt, not copied refresh tokens. |

Observed source behavior: native membership response explicitly covers current human membership only and rejects board/task/provider/integration authority. Native customer-project tool admission explicitly revalidates issue/customer authority, company/agent exact scope, connection installation and active agent-scoped grant. These are reusable admissions, not optional boilerplate to copy into a second authentication flow.

The supported worker path is:

```text
agent request → Ankole execution → Paperclip scoped connection catalog/descriptor
             → exact current task/grant/profile + Odoo-aware service binding checks
             → layi-integration typed operation (no native Odoo raw RPC/secret)
             → native Odoo domain handler + transaction/readback/receipt
             → existing tool-result persistence → Ankole continuation/evidence
```

Initial connector is a single **Layi Odoo** application presenting only fixed descriptors such as `odoo_crm__contacts_read` and `odoo_crm__opportunities_create`. The exact deployed descriptor and schema names must come from the persisted native catalog/registering implementation, not be invented in the browser/agent system prompt. They are not ordinary generic `execute_kw`/`read_group`/`write` tools and do not mean the whole Odoo backend is installed on an agent. Lifecycle roles (configuration, OAuth, admin provisioning, delegated read/write) are separate and revocable independently.

For “stale deals -> Gmail draft,” the agent first reads the permitted Odoo contacts/leads and separately executes Gmail through the pre-existing connection+grant. There is no unrestricted operation chaining, secret handoff, implicit send, or automatic relationship inference. When a native Odoo connector genuinely needs transport-level behavior such as Twilio status callbacks or SMTP/IMAP/Gmail offline access, choose an Odoo-owned grant separately with equivalent disclosure. Never claim current Paperclip partial-scoped Gmail automatically installs native Odoo Gmail.

## Native whole-host workspace provider (owner-approved Task 43; Module 45 draft)

Odoo is the operational application/service host **and** the native conversation host; it is
not merely a database of CRM contacts. Under owner-approved `ODOO-WS-001`, Odoo retains its
actual people, groups, Discuss channels, business-record chatter and record/message attachments.
Ankole-composed adapters own ordinary worker execution and conversation composition;
Paperclip retains company/project, task/run, member, budget, goal and business authority.
There is no second Odoo task scheduler or Shadow conversation catalog that becomes native truth.

- `layi_native_workspace` provides bounded provider commands for direct DMs, native groups,
  designated-private group channels, employee/group/company membership, native messages,
  attachments, editing/deletion, delivered-message receipts and committed source events/replay.
  It does not expose a generic `execute_kw`, arbitrary model/method/SQL picker, raw datastore
  proxy, customer-selected DB, remote-linked-content fetch, or a globally authorized bot.
- A host application contributes a `ThreadDescriptor` and its native message ACL through its
  own Odoo addon. The provider reconstructs state from the native record and original thread;
  it does not enumerate CRM, Project, Marketing or Sales model methods in the central package.
  `layi_project_workspace` demonstrates record-thread behavior on `project.project`, a non-CRM
  host; this does not assert that every Odoo application is installed or supports every tool.
- A local `layi_agent_interaction` row is not proof of native conversation behavior. Actual
  `discuss.channel`, `mail.message` and `ir.attachment` refs must be independently observed in
  the committed DB. DM designations are native Odoo 20 `chat`, group channels are Odoo `group`,
  and private channels are native `channel` with a designated restrictive `res.groups`.
  An `ir.attachment` creator may legitimately differ from the native message author; company record ACL remains
  native record authority. An employee-visible Project is not automatically a private Project.
- Branding is bounded presentation configuration, never permission or discussion identity.
  Odoo 20 `discuss.channel` belongs to `mail` and `mail.thread`/`message_post` remains real;
  `im_livechat` extends it rather than replacing general Discuss. Voice/media, tenant isolation,
  reseller project confinement, at-rest encryption, generic public employee channel access,
  universal file access and version-independent OIDC/task grants are not implied.
- Task 44 supplies the `layi.workspace.reference.v1` graph; Task 46 must validate the exact
  Paperclip issue/run/worker family and the server-registered std.contractual authority before
  admitting signed `Delivery.Intent`. Local reference-shaped delivery fixtures do not prove
  external membership or selected-worker completion. Source-event/outbox acknowledgment does
  not imply business/task acceptance or learning completes. Reconcile genuinely unknown delivery
  as `unknown` instead of creating a duplicate native message from stale intent.
- Source events are committed immutable identities/content, with batched fresh cursor claims,
  at most five attempts, a new transport attempt ID each time and ordinary positive consumer
  acknowledgment only after commit. A retry keeps native event identity/digest unchanged.

### Module 45 implementation evidence (draft, 2026-12-16)

Actual isolated Odoo 20/PostgreSQL 17 fixtures produced genuine direct, group, designated-private
and Project messages as normal employees. Native private outsider, invisible-host-record and
removed-member denial passed alongside owner file/author/ref access and bounded file reads.
Focused native behavior: eight authored cases (**0 failed / 0 errors of 10 Odoo entries**).
Committed `odoo-bin shell`/local HTTP proof exercised source callbacks only after durable commits,
actual host message edit/delete, delivered intent/author attachment provenance and a forced
one-shot HTTP 503. The failed event remained unacknowledged until bounded replay returned a
positive new attempt acknowledgment with the same event/digest but a new transport attempt ID.

That proof **does not establish** a production credential lifecycle, live Paperclip-issued
worker/task/grant validation, full Ankole inference, a whole-provider branded browser journey,
reseller customer isolation, multi-company migration/rollback, or broad deployment readiness.
Outer transport authentication, Task 46 integration, UI journey and release gates remain Tasks
46/47. The current changes remain local draft/source, with no commit, deployment or destructive
removal of old specialized packages.

## 2. What we do / what we do not do

### We do

- Install/version the selected Odoo app manifest per customer with bounded retry, tenant binding, configuration provenance and readiness receipts.
- Classify domains and ownership: native Odoo, native Layi, explicit external provider, addon, or not offered.
- Use existing Odoo forms/lists/workflow business methods wherever practical; deepen narrow missing capabilities through independently maintained modules.
- Keep business state canonical in Odoo after migration, with stable source-ID crosswalks. Paperclip keeps customer/project, goals, budgets, permissions, approvals and outcome verdicts; Ankole keeps genuine execution state.
- Preserve a dedicated approved migration/rollback approach per domain. No dual-write permanent ownership. Customer workspaces become Odoo targets only after their rule changes are tested and their migrated authoritative data reconciled.
- Extend with Python Odoo modules/controllers and domain-private helper methods; add one permitted public facade for each cross-system compound transaction. Follow component-first modifications through own views/modules rather than patching upstream core unnecessarily.
- Retain existing native provider transport only when its credential lifecycle, access scopes, provider callback semantics and isolation match the intended service.

### We never or only after deliberate approval

- No release of every Odoo/native screen or arbitrary model/RPC/ORM/HTTP endpoint to customers, workers or external integration callers.
- No "all Odoo apps" offer based on the marketing catalog; no Enterprise-only module claimed available under Community; no generic OCA plugin framework or automatic module installation by unreviewed provider code.
- No shadow CRM, campaign calendar/booking engine, CRM database or second customer identity directory in `layi-agency`.
- No duplicated OAuth, credential copying, service-admin controllers, customer-selected DB names/URLs scoping, shared workspace default scope, generic internal admin bearer, or customer access derived from request host alone.
- No assumption that `social_media` publishes, `marketing_automation` exists in Community, `calendar` provides resource appointments, `Phone` ships Community, or `google_gmail` works with Paperclip's existing Gmail OAuth grant.
- No retention of native Marketing records indefinitely as independent second truth after switching an operational domain to Odoo. Historical evidence/migration archives may be retained read-only under approved policy.
- No production data transfer, provider effects, paid activation, disclosure of private operator material, or deployment implied by adopting this document.

### Odoo-source change discipline

- Prefer upstream configuration, native public business methods, custom independent modules and theme/view overlays. Do not modify core except narrowly justified defects and security fixes with tests/rebase accountability.
- Preserve pristine upstream version identifiers. Label local patches and independent `layi_*` module namespaces as ours; no implied Odoo SA or OCA endorsement.
- Record source commit, addons and flags per release, plus OCA/addon SPDX licensing. Community LGPLv3 permits extension; many OCA modules use AGPLv3 with their own network/source obligations. Proprietary Enterprise source and its derivative rewrites cannot become our permanent LGPL replacement.
- Validate build/test/data migrations and UI behavior on both clean and upgrade databases. Store no credentials or provider secrets in committed modules.

## 3. Marketing coverage audit on Community 20

**Of the ten core product capability rows, two have substantial ordinary-business foundations, six are partial, and two have no meaningful native Community workflow.** The full two are website management and CRM/sales baseline, not complete commercial readiness. Both advertising operations and broad social publishing are absent.

**Of five complementary rows, no row is wholly Community-complete; three are partial and two missing**, where the general referral portion is counted inside the Offers/Referrals/Loyalty row. Business listings/reputation and general referrals are the fully absent functions.

No row is *strictly finished with customer-branding, resellers, scoped provider consent, AI-worker behavior and measured outcomes included*. Every row has an agency/runtime delta even where native business models/views are strong.

Legend: **C** = Community base; **E** = separately licensed Enterprise app behavior exists per official docs, not this clone; **L** = Layi/independent connector implementation needed; **V** = external provider account/service required; **O** = explicit OCA/custom addon option needing qualification; **A** = always additional agency/orchestration/presentation work.

| Core marketing capability | Stock backend / existing screens | Gap and owner decision |
| --- | --- | --- |
| Website management — **full base** | C: `website`, `website.page`, themes, media, pages, publication, domains/CDN/social metadata. | A: branded theme, view simplification, agent approval/publication/evidence. Existing arbitrary-site import/sync remains E or explicit CMS adapter. Domain/hosting V/deployment. |
| SEO/local visibility — **partial** | C: `website.seo.metadata`, Optimize SEO, Search Console meta verification, GA/Plausible settings. | L/V/A: connect actual GSC/analytics evidence, audits, source freshness and local visibility. Meta verification is not rank/reporting. |
| Advertising — **missing** | C: `utm`, `link_tracker` identity/clicks/attribution only. | L/V/A: Google/Meta exact accounts/campaign/creative/audience/schedule/enforced budget/pause/provider receipts. Reuse existing managed provider bridge after scoped integration; do not reconstruct entire Ads subsystem in Odoo. |
| Content creation — **partial** | C: HTML editor, media/attachments, websites/blog, mail bodies/templates, generic content revision history. | L/A: registered text/media library, exact versions, rights/provenance, AI generation/review/publication and approval lifecycle. Odoo generic rich-editor history is not creative governance. |
| Social publishing — **missing** | C: `social_media` only stores company social profile URL strings; `marketing_card` allows a recipient-led LinkedIn share flow. | L/V/A: account selection/consent/delivery schedules/records/failure recovery. Native scheduled Social Marketing is E, not this checkout. LinkedIn Marketing Cards not a replacement. |
| Chat and phone appointments — **partial** | C: `im_livechat` channel/operator/rules/chatbot/embedded chat/transcripts and related RTC existence. Not service booking/PSTN reception. | L/V/A: reused Ankole AI front desk, scoped browser/human handoff, scoped action admission, provider callbacks and safe booked readback. Odoo Phone and Appointments are E; Community Twilio SMS discussed below does not solve inbound voice. |
| Email and SMS — **partial but useful base** | C: full mail compose/contact records, Email Marketing (`mass_mailing` lists/domains/templates/schedule/launch/cancel/traces), SMS Marketing (`mass_mailing_sms` UI/tracking). | L/V/A: scoped inbox/sender/recipient/consent/suppression/idempotency/delivery reconciliation. Transport needs approved SMTP/native gateway, Odoo IAP, direct Twilio account or defined provider adapter. Consent facts not inferred from list membership. |
| Follow-up/engagement — **partial** | C: `base.automation` supported record/time/date triggers/actions and communication activity models. No full participant journey engine. | L/A: reuse Paperclip routines/decisions/evidence and narrow Odoo action operations for enrollment/exit/pause/reply/booking/suppression. E Marketing Automation if deliberately licensed, never assumed. |
| Business calendar — **partial** | C: `calendar.event`, attendees/recurrence/duration/unavailability UI; actual Google and Outlook calendar-two-way-sync addons. | L/V/A: service catalogs/durations/buffers/own resources/conflict-safe public reservation, management/receipts. Appointments E; OCA 19 `resource_booking` requires evaluated 20-version migration or version choice. |
| CRM/strategy — **full CRM base** | C: `crm.lead`, stages, `res.partner`, teams/assignment/activity notes/UTMs/expected values/merging/conversion/pipeline screens. | A: branded UI/business brief, authorized actions, goal/outcome projection, recommendations. Odoo becomes canonical CRM after migration, not Layi-table mirror. Optional enrichment/lead mining uses paid IAP/credits. |

### Complementary five rows

| Capability | Coverage and remaining build |
| --- | --- |
| Lead capture/conversion | C strong `website` forms → `website_crm` lead creation/owner/source/team assignment and `crm` pipeline/merge/convert. L/A replay-safe intake/collection notice/source consent/retention/response-time/verified conversion; merge not dedup proof. |
| Listings/reputation | **Missing.** Directory account ownership, location fields, sync statuses, incoming review/reputation reporting, response drafts/publication eligibility need selected L/V/A connector implementations. Maps/places auto-complete is not ownership/synchronization. |
| Audience/campaign coordination | C mailing lists/domain targeting and `utm.campaign` stage/trace, mailing target/schedule. L/A shared brand guidance/cross-channel content/post/ad followup calendar/linkage and per-channel consent; advanced flow builder remains E if selected. |
| Offers/referrals/loyalty | C `loyalty.program`, promotions, codes, coupons, gift cards, loyalty cards, wallet/points/expiry and ordinary sales/POS/eCommerce redemption. L/A general referrer/reward workflows/non-commerce participation and agency approval/reporting. Avoid duplicate custom loyalty engine. |
| Measurement/improvement | C lead UTM/source/medium/campaign links, tracked click, mailing trace status/scheduling and email A/B criteria/winner selection. L/A qualified-lead definitions, booked outcomes/evidence freshness, attribution limits, experiment scope and independent counters—not convert clicks to revenue fabrication. |

### Unified connector authority and common business capabilities (owner clarification, 2026-12-14)

The product supports native Odoo integrations where useful, not a Layi-only provider-adapter restriction. **Neither “500 manifests means 500 ready-to-sell providers” nor “native Odoo may secretly own another unbounded provider connection” is true.** Provider qualification remains individually selected and versioned.

#### Duplex connection, one authority

Connect via Layi or via a branded native Odoo surface and register it to the **same canonical provider connection + grant**, once. Paperclip grants retain consumer subject class (`organization|user|agent`), its subject, permitted OAuth scopes, credential refs/revision and revocation. Within that existing provider topology, a service-level binding permits Odoo to use a scoped credential/connection; an Odoo-started flow import submits into that same Paperclip ownership/lifecycle pipeline. The customer sees shared status/account/grants and no pointless second authorization step.

The standard authority is one provider connection + scoped grants, wherever consent started; this is **not** always one physical secret record long-term. Paperclip's preferred source uses `local_encrypted_v1`, AES-256-GCM for per-version stored material with a configured master key, ownership/version metadata/access events. Default native bridge imports/rotates the current credential into Paperclip, verifies the new reference and same provider audience/scope, then clears excisable native raw token duplication. But protocol-critical cases can instead retain an **explicit Odoo-owned/native credential** registered by a Paperclip grant as another equivalent assignment under the same provider connection; don't pretend copying a partial-scope Layi grant activates native use. These are intentional ownership assignments (and synchronized single-writer lifecycle), **one consumer identity and authority**, not periodic bidirectional secret propagation. No two simultaneous refresh/revoke writers; canonical owner transitions preserve old revocation/stop evidence. Native group-admin fields provide no established at-rest encryption; where secrets must stay in Odoo build a named resolver and encrypted/native credential handling explicit in that native module release. Do not say system access field alone is encrypted.

#### Required resolver boundary

A custom registered native module must resolve credential/config **just-in-time** against the actual bound provider/company/grant version and its requested operation. It can use HTTPS transport credentials, proxy-signing, envelope/protocol or another provider-specific narrow safe method, but it belongs in the **production provider connector runtime**, not an agent/worker/browser or unprivileged ORM reader. Never supply one generic secret-read URL/model that can exfiltrate arbitrary provider tokens or Elevate Odoo to Paperclip admin. Python process access to DB/secret is not a security boundary; raw worker/provider/http-backend auth and caller permission are separate.

A full duplex flow needs strong connector metadata: connect/OAuth-originating surface, provider grant/dataset/scope, account metadata and ownership/callback owner, credential version/consumers, transport/connector/version, permitted methods/issuance kind, allowed service+project scope, effect ID, webhook/callback signature/epoch/receipt owner and selected scheduler/worker authority. Legacy Layi provider OAuth (`gmail.draft` readonly+compose today) must be upgraded explicitly before advertising full native Odoo SMTP/IMAP Gmail; no equivalent-scope inference. Native Odoo refresh/write must feed the same grant version owner. Egress audit has no latent root authority.

This design adds additional Odoo-native integrations through a **reviewed provider manifest** and a scoped native integration override compatible with secret resolution and delivery callback. Existing self-service native UI flows cannot automatically register bypass connectors: adapters replace or gate their credential config flows and on-refresh writes. Defaults are allow-listed/quarantined until qualified; no whole-tree permissions and no blanket data matching by email. Agent permission remains a distinct checked install/delegated grant; shared provider account access can't be blanket inherited by agents or other customers merely because Odoo requests the secret.

#### Common capability selector for Odoo Services

Services are marketed capabilities and managed manifests, not raw module checkboxes. Company has one Odoo application/workspace per chosen operating boundary; activating independent Sales/Marketing/Finance manifests should consume its shared modules instead of opening unconnected company DBs. Add application/workspace parent relation to the draft registry before connecting providers/provisioning (distinct service row vs grouped database owner; otherwise duplicate app binding has DB unique collision).

Suggested primary services (e.g. Sales, Marketing, Finance) have explicit capabilities with `required`, `default_on_optional`, `optional`, `not_offered` semantics and shared modules/connector requirements. **Common tools are optional cross-service capabilities**: customer registry/contacts, CRM pipeline, calendar/activity, booking/receptionist, etc. Selecting Finance may auto-check CRM and Calendar suggestions; user can deselect common CRM to keep current external CRM, and the manifest must not install or configure Odoo CRM. Optional external owner mappings must be explicitly selected and mappable, not inferred by company having another provider connected.

Shared/shared-module repeat requirements resolve idempotently. Removing a capability from Finance does not uninstall modules still required by Sales or another active service, nor irreversibly run `ir.module.uninstall()` for ordinary configuration. Actual downgrade/drop is separate review for views/admission and business retention. `account` in this Community version is invoicing/payments baseline, not an assumed all-enterprise bookkeeping module; `sale` vs `sale_management`, `crm` vs quotation flows are distinct actual modules/workflows, not product naming alone. Calendar meetings do not equal booking/receptionist—do not hide an external appointment implementation behind calendar presence.

Selector names are source-typed business capabilities rather than frontend-authored install methods; the server computes the proposed manifest/revision through `modulesForCapabilities(catalogEntry, selection)`, exact requested root list, optimal withholding/declined modules and queue/health. This is pure catalog selection only: **native Odoo resolves actual module state**, including required and auto_install modules, reports readback, and owns migration. Never assert a locally computed static dependency closure as installed truth.

Record explicit `true`/`false` selections and an immutable plan revision. Never overwrite installed/readiness state when optional boxes change; request next additive revision with expected-current optimistic check. `crm` source directly requires `calendar`, `contacts`, etc.; it extends `calendar.event`. If customer withholds independent calendar workspace while CRM is selected, the native Calendar dependency remains and the workflow reports exposed/absent-by-product-config/necessary-dependency accurately, not a false "uninstalled" status. `crm.recurring.plan` belongs in `crm`; there is no `crm_recurring_plan` root.

Customer chooses business package `sales`, `marketing`, later `finance`, each with independently named core plus common capability defaults. **Finance** with common CRM off contributes no CRM root to new manifest, while actual invoicing/localization base stays present—not an empty/unsupported service package. **Sales** with CRM pipeline off needs a separately specified Sales base (for example quotations in a qualified release) or reject instead of pretending its one-module base is gone. `sale_management` is not interchangeable with `crm`, a later full order flow requires own accepted package and proper Odoo SQL readback revision. `booking` and `receptionist` remain intent-only `implementation_required` until an approved module exists; selecting their defaults must not claim that `calendar` implements them. Select external CRM only from registry-backed exact provider/account/tool contract, not a plain checkbox "another CRM" free-text claim or ignored fallback.

Common capability requirements intersect idempotently: `mass_mailing` + root `crm` may yield Odoo automatic `mass_mailing_crm`; downstream bridges are read/reported never presented as user-owned genius selections. `sales` + `marketing` shares the same application roots, not another company app. Disable a root only in next plan if no other gate/dependency requires it; Odoo-native install/readback decides action and unattended uninstall is never routine checkbox behavior. Confirmer can set `default_on_optional=true` for CRM/Calendar suggestions but truthful optional dependencies remain enabled/unsupported/block when core is missing, not bogus success.

### First release composition from this audit

Choose one vertical with **`website` + `mass_mailing` + `crm` and chosen communication/calendar connectors**, then fill the minimum **resource booking** gap with an evaluated addon or bounded native module and explicit **existing Google/Meta handled** services. Follow-ups use Layi orchestration. Do not advertise Ads/social/listings/voice simply because internal modules exist.

A Community baseline cannot meet the entire previous Marketing North Star unchanged without addons, Layi adapters or explicit product-scope adjustment. This is an engineering ledger, not just product application naming.

## 4. Connector inventory and truth boundaries

The "number of connectors" depends on scope. **It is incorrect to call every one of 655 Community manifest paths an external connector**, and incorrect to sum all Odoo Enterprise marketing integrations into an accessible Community total.

### Most relevant direct external provider families in the cloned Community checkout

**Seven** are relevant to communication/marketing/shared-business connectivity:

| Provider | Native route/behavior | Authentication ownership and mandatory limitation |
| --- | --- | --- |
| Gmail | `google_gmail`: real SMTP send/IMAP read through OAuth2 XOAUTH2; not a generic Gmail REST proxy. | New Odoo per-mail-server refresh/access token + Odoo Google web client ID/client secret. Full-mail `https://mail.google.com/` scope; no direct shared Paperclip read/draft grant. Native IAP fallback not selected for generic Community/Layi use. |
| Outlook mail | `microsoft_outlook`: real SMTP/IMAP XOAUTH2. | Separate Odoo mail record's OAuth lifecycle; `SMTP.Send`, `IMAP.AccessAsUser.All`, offline; not same as Entra company membership. |
| Google Calendar | `google_calendar`: actual `/calendar/v3` list/create/patch/delete/two-way sync, per-user grant. | Per-Odoo-user/DB refresh token/calendar scopes independent of mail grant. Permissions, sync/cancellation tests required (use test tenant). |
| Outlook Calendar | `microsoft_calendar`: Microsoft Graph calendar sync. | Separate per-user Graph `Calendars.ReadWrite` and refresh lifecycle; no automatic join of Mail/Membership scopes. |
| Twilio SMS | `sms_twilio`: actual Messages create, number reload/sender selection/delivery status callback. | Explicit company-row `sms_twilio_auth_token` + Account SID and phone numbers; default is paid Odoo SMS IAP, not Twilio. Status URL `/sms_twilio/status/<uuid>` HMAC-SHA1. Not verified generic incoming SMS/conversational channel or voice. |
| LinkedIn Marketing Cards | `marketing_card`: actual visitor-recipient card sharing/OAuth upload/`ugcPosts` limited workflow. | Not scheduled general Social Marketing, agency-wide OAuth persistence or engagement readback. |
| Gelato | `sale_gelato`: actual print-on-demand order API with order/webhook records. | Per-company API/Webhook secret; transactional order semantics only. |

For native Google/Outlook payment/shipping/carrier requests, credential proxying is not a bearer-copy shortcut: provider protocol signatures and return callbacks must be demonstrably compatible. Where native Odoo directly holds credentials, it becomes the named protected credential owner for that connector, with no corresponding worker visibility or copied Paperclip token storage.

### Native connector count and method

A source-verifiable bounded inventory identifies **56 provider-facing implementation manifests**, combining:

- **22** named online-payment provider addons (excluding the `payment_custom`, `payment_demo`, and shared `payment` framework);
- **16** communication/productivity/website/shared-infrastructure addons;
- **17** POS/vendor/device categories and integrations;
- **1** Snailmail IAP addon.

These are **not 56 ready-to-enable Layi customer connectors**, and this is a **bounded inventory, not a claim of exhaustively cataloging all possible Odoo integrations**. It is useful because every counted module was inspected for actual call endpoints/provider configuration rather than a name alone. Payment separates own provider modules (22 named implementation families); count of shipping carriers is not inflated because the base carrier addons only provide fixed-price/hooks and do not provide direct FedEx/UPS/DHL transports in this checkout.

Additional expansion modules also use real Google Maps/Places/geocoding, Cloudflare Turnstile/recaptcha, Unsplash, Google/Azure object storage, Google Translate/Klipy GIF, webhooks, generic SMTP/IMAP, Odoo IAP lead generation/enrichment/reveal/SMS/print, and provider-specific implementations such as POS device/vendor drivers. These are all enabled/configured separately. Marketing Card is real but narrow.

**IAP credits, public-api capabilities, webhooks, third-party marketplace/OCA connectors and native Enterprise connectors are distinct categories.** No HubSpot, WordPress, general AI provider, Google/Meta Ads publisher, Meta/Instagram/TikTok scheduled publishing, shipping carrier or cross-social stream connector was verified as an ordinary bundled native Community application. `auth_oauth`/generic JSON-2 support infrastructure is not a provider-connection string shared automatically with customer accounts.

See [Odoo's Gmail Gmail OAuth documentation](https://www.odoo.com/documentation/20.0/applications/general/email_communication/google_oauth.html) and [Twilio setup](https://www.odoo.com/documentation/20.0/applications/marketing/sms_marketing/twilio.html) when implement those connectors.

### Required connector ownership matrix

| Decision | Provider/credentials owner | Odoo role | Paperclip↔Ankole rule |
| --- | --- | --- | --- |
| Native Gmail/Outlook operation | Separate explicit Odoo grant and encrypted mail record config; redirect/callback exact db/user mapping | Own secret/token and email transport; recipient permissions and sender validation | Only domain action/receipt to existing integration owner; model/worker sees no Google credential/token |
| Native Twilio SMS | Separate tenant-specific company secret + outbound callback secret | Send + provider status readback; narrow own service bot | Native status verifies signatures and matches immutable expected sender + callback URL; scope inbound SMS separately, never fake one |
| Existing managed Social/Ads/Directory | Existing Paperclip provider connector owner and consents | Domain planning/status/reference records, not raw provider OAuth | Governed call through project scoped `tools:invoke` catalog/receipt; exact connection/account/task/current grants + replay |
| Google calendar/contact via Layi chosen tool catalog | Existing connector owner | Domain action request and provider event references | Provider operation called through the same allowed adapter; no new Odoo token owner claim |
| Ordinary read-only external data | Named source owner | Relevant records | Requested by bounded function; untrusted output schema validated; freshness/partial/empty distinct |
| AI/Agent tools/models | Ankole/model-connection existing owners | Business outcomes/context, not inference | Through normal Paperclip business authorization → Ankole → scoped tool operation. Never browser/from-customer broad credentials |

**Commit no exact provider token fields in this North Star**; adapter-specific schema names follow the chosen native addons' authoritative fields. Identity owner in Layi does not imply secret shared with Odoo. Odoo is not by default allowed to fetch external network URLs whenever an agent returns text; declare transport-specific egress allowlists with bounded response/timeout/retry contracts.

## 5. How Odoo Marketing actually works

Odoo has **separate applications**, not one monolithic marketing engine. They share database models for `res.partner` (people/organization), contacts/list counterparts, UTMs, link tracking, chatter/activities, templates, mail/SMS delivery records and views.

```text
Website + business form
       ↓
website_crm creates or augments crm.lead with source/team/owner
       ↓
crm.lead assigned/staged → res.partner/customer record
       ↓
mass_mailing / sms / campaign flows with selected filtered recipients
       ↓
mailing_trace / link_tracker / UTMs / notes/activities
       ↓
lead qualification → sales order/invoice/retail result (where selected)
       ↓
reporting per provenance; Layi evaluates accepted business outcome
```

`mass_mailing` owns campaign mailings, contact/list/segment targeting, design/schedule/cancel/tracking. `mass_mailing_sms` adds SMS marketing. These are not the same as triggering multi-step Email→SMS→response branch participant paths, which is the absent **Marketing Automation** application. `base_automation` and cron are lower-level building blocks, not already configured conversion journeys.

`crm.lead` is the original lead/opportunity model and `crm.stage` the assignable stages; `res.partner` is not erased or copied as one application passes to another. Generic web forms produce model-based records for permitted target models and **must not** be used as unrestricted anonymous create APIs. `utm.campaign` models source attribution, not a Google/Meta campaign execution manager. `marketing_card` creates designs/engaging sharable cards, not general scheduled posts.

### Where operator UI stops and customer product begins

Use ordinary native Odoo screens for configuration/support initially. For ordinary business owners or their customers, make a curated app shell over the Odoo customer deployment:

- Preinstall exact permitted app manifest and configure simple defaults server-side.
- Provide own branding/layout/design tokens and simple Odoo backend themes where sensible.
- Use a separate authenticated customer portal/role filter for customer self-service; preserve actual authenticated authorized user per database.
- Configure custom views for common actions—lead capture, enquiries, messages, contacts, appointments, quotes—rather than full model/view designer and admin controls.
- Layi-native agency/supervisor tools are separate authentication domains from business customers but map to the correct customer installation consciously and auditably.
- Brand/config may be shared centrally only through versioned templates; immutable tenant/service mapping cannot be stored in a brand registry or inferred from display branding.

An in-place addon complete per customer may relax ERP-style security after testing; do not do so globally or hide security/auth failures by displaying empty dashboards. Every action remains enforceable server-side, so hiding a button is never authority. Different product skins cannot share one Odoo login session across unrelated DBs.

## 6. `layi-agency` target ownership

Preserve these eight domains from the existing agency platform:

1. **Agency installations/brands/CoS:** multiple names under one Layi company; shared CoS, stable installation IDs, fail-closed host mapping, non-destructive reconnect. Correct current docs/code still assuming one agency per company vs migration031 removal of uniqueness; verify all active routes.
2. **Agency staff identity/delegated authority:** existing company membership revalidated on each staff action; exact installation bounds, no identity-provider-only authorization or new independent staff directory. Agency CoS handoff is ordinary Layi task/chat, no independent agent engine.
3. **Client acquisition/invitations:** share links/QR/invitations/contact matches/business eligibility, relationship owner, approval; stable IDs and redirect definitions. Customer's eventual Odoo staff/self signup/session belongs to Odoo-branded application.
4. **Project/service/workforce provisioning:** approved/customer/project/dedicated-manager mappings plus Odoo DB/service assignee installed/pending/ready/suspended lifecycle. No current dataset `.env` implicit auto-remap.
5. **Reseller commercials:** exact versioned wholesale/retail package, currency/cadence, capped allowances/specialist pricing/capability rights, renewal/termination/audit. Correctly design wholesale custom contract/SaaS/resale/OEM terms and do not count present invoice/assessment UI as payment/settled proof.
6. **White-label agency presentation:** agency public content/site publishing/domains/DNS/TLS/invoice branding distinct from the end customer's Odoo app/server origin.
7. **Delivery governance/support:** selected-client context, actual staff/actor projection, agency-only permission ceilings, consolidated provider/workforce/Odoo evidence, approvals/escalations, analytics projection from canonical source, not second CRM or executor.
8. **Integration/offboarding/migration:** immutable key crosswalks, source payload hashes/export/recovery/retention, replay-safety/current-authority updates. Preserve test-only/migration evidence separately from actual customer data.

**No parallel record owners.** Customers in ordinary direct mode log into a permitted Odoo application after onboarding. Agency clients primarily enter the reseller agency workbench/project portal; their scope is projected from Paperclip into tightly confined Odoo views, not an independently scoped Odoo directory. Agency staff operate their central workbench and may enter an explicitly authorized client's operation view with real actor identity retained. Agency support never becomes generic "impersonate any business customer" authority.

### Optional broader migration contract later required

Derive `layi-agency/NORTH_STAR.md` at that repository conversion stage. Until then historical `layi-marketing/NORTH_STAR.md` remains current behavior history with superseding target statements inherited from this document; don't declare entire repository rewritten by planning. Customer-authentication/current-staff-role nuances, API/schema compatibility requests, and backup/migration consolidation belong to that implementation wave.

## 7. Identity, execution and lifecycle contract

### Authentication

- Agency staff: existing Layi company membership and Paperclip/Better Auth/Entra admission; never Odoo email matching alone. Ordinary end customers: Odoo separately configured customer identity/session/roles with association back to the agency/project. If Entra federated auth is selected for ordinary Odoo users, verify exact `auth_oauth`, issuer/audience/redirect/state/tenant membership binding per DB; do not make membership-read user token a permanent DB-wide authority.
- Consumer does not select valid project/db credentials from browser. Resolve current agency/customer/project/Odoo mapping server-side. Block unknown config. Native Odoo login/session strictly per DB; operator maps actual current staff+selected customer agent context.
- Native machine bot credentials: per db/tenant/revocable operation permission; passwords disabled for machine-only API users and least privilege. A dedicated native service key can authorize Layi callback but is not Google/provider token or Paperclip project key. Do not bypass ORM/model restrictions with admin `sudo()` except audited private helpers with explicit invariants.
- Person-reserved approvals, production/service activation, provider spend/commitment and elevated system configuration do not inherit from CoS job titles. Separately grant cross-agency and end customer access. All inbound callbacks verify authentic sender/timestamp/idempotency/expected target scope independently.

### Service installation

`requested → provisioning → consent/configuration needed → installed/configured → provider qualification → live → suspended/retired` with fresh readbacks and retry-specific identity. A provisioned DB module cannot be called ready when actual employee/auth/accounts has not been setup. Installing app ≠ sign-in ≠ provider connection ≠ worker capability ≠ membership entitlements ≠ correct tenant data migration.

**Owner-directed distinction, 2026-12-13 (supersedes universal customer-per-db inference above):** there are two operating modes. A direct Layi company receives an ordinary operational Odoo database/application; a reseller agency receives one shared service-layer Odoo database for its selected service manifest. Agency end-clients remain existing Paperclip customer projects, not Odoo companies/databases and not fake member companies. Each graph node has exact $(agency customer)↔project↔allowed service context. Odoo has no generic magical `project_id` isolation everything rule; an extension must bind each read/write/attachment/return/relation/source relation in the currently enabled service to the actor's resolved customer project. Ordinary stock contact pipelines, CRM fields, public lists/forms, reports, calendars, generic `sudo()`, scheduling, re invitations and unattributed search may leak by assuming one company/db. Before activating them inside an agency database prove enforcement on actual models, controllers and every route. Until this gate passes, those unvalidated sources must not host mixed unrelated-client data under an agency DB. Output this as `reseller_requires_domain_confined` not pretend stock implementation already has subtenant support.

**Registry cardinalities are non-negotiable:** binding identity is `(Layi company, service key, direct|resell mode)`, not `(company, customer project, service)`. A reseller binding references the agency's one shared service database; do not put a customer project in that binding just to distinguish agency clients. Selecting a customer invokes a separate current delegated project admission checked against Paperclip's active project/key/agent/actor ceilings and current service binding. Direct and resell can coexist as independently activated service bindings. A project cannot choose a database or manifest, create another Odoo row/company, or upgrade into service ownership. A direct-mode call never accepts an agency project, while a resell-mode business read/write requires a specific currently delegated project—this is an operation-level scope, not a database/company identity. Hosting and controller public/native constraints in the early addon are still under verification and must not be treated as approved native UI project isolation.

An Odoo company/**reseller-company** row is not interchangeable with a Paperclip `customer project`; conflict stance choose Paperclip project ceiling first, map Odoo's company/record ownership through versioned references explicitly if used. Agency members operate at agency scope with delegated exact projects and external workforce constraint; client-facing users active only their mapped client project, not unrestricted Odoo backend. Browser source records may not change scope by editing query/body host or an integer ID.

### Execution cycle

1. Agency/customer through permitted Odoo UI or Layi/Agency issue worker task → Paperclip authority, exact agency/project/actor reference, action budget.
2. Odoo business request uses authorized narrow Odoo module action; if needing agent reasoning, create durable intake/work intent by existing Paperclip task/routine/input admission with bound reference.
3. Integration translates valid versioned request; Ankole owns actual execution and expresses it through ordinary tool path.
4. Paperclip returns one valid target domain operation through `layi-odoo` (no arbitrary RPC). Odoo computes/save/sql transactional readback; any provider follow-on effect follows one authorized provider gateway/owned protocol only.
5. Record/correlate limited Odoo operation id, existing durable `operation_id`, task/run ids, native provider ids and event ids. Do not collapse different primary keys.
6. Odoo/controller and provider callback both validate signatures/current source/record/revision/installation; inbox dedup/reconcile following idempotency, uncertain/pending nature.
7. Integration delivery feeds native await/receipt/workflow projection/evidence. Odoo terminal record proof does not conclude business outcome accepted. Paperclip owns paperclip budget/approval/goals and UI projection; Ankole execution waits/continues safely with actual latest-authorized capability.

**For compound writes/Odoo provider follow-up effects use one Odoo model private business transaction or record intent+receipt/outbox with explicit settlement; never multiple independent JSON-2 requests assumed as one SQL transaction**. No uncertain resend, alternate-provider fallback, arbitrary scheduled retry with a changed connection, or post-deploy mere log "completed". Finish means evidence meets business outcome acceptance, not app installation.

## 8. Work sequence and gates

### Phase 0 — bounded architecture and full source comparison

- [x] Do initial ten-plus-five capability audit on actual Community20 checkout; explicitly identify two full, six partial and two absent core rows.
- [x] Source-inspect native connector families; include exact Twilio SMS/outbound status semantics absence of generic inbound messaging/conversational voice, full native Gmail permission conflict, no native social stream manager or Google/Meta advertising flows.
- [x] Treat marketplace/OCA/Enterprise/IAP as different categories; no connector-count mistake.

### Phase 1 — required approvals before application/runtime changes

- [ ] Approve initial Odoo end-customer Marketing target (the source baseline), selected app modules/core map, migration ID field anchors, and current layi-agency migration/demarketing scope. Write explicit `layi-agency/NORTH_STAR.md` when that domain starts.
- [ ] Decide target Odoo vs OCB/OCA 20/19 version from actually selected resource booking, subscription, DMS/sign/knowledge plus tests/stability/support; don't upgrade blindly for latest. Odoo20 remains default until dependency cannot be proven on 20.
- [ ] Determine first connector ownership: native GoogleCalendar/Twilio configured in Odoo versus scope-preserving provider model specified in parent auth contracts; select exact native individual methods, payload stored record/ref and revocation/export flows.
- [ ] Create narrow versioned Odoo integration/domain adapter prototype with one real customer DB and one fictional tenant, slim frontend scaffold if presented publicly, service-install catalog/manifest module-owned controllers.
- [ ] Bind agency/project and native actor against existing key/grant/tools interfaces; incorporate audit joining existing operation_audit. No app UI parallel custom store unless registered owner selected.
- [ ] Tests-first two agency/customer wrong-db/membership/spoof/provider request denial; actual core transitive ACLs/public route only data intended; replay/conflict/uncertain status; migration copy integrity; audit all effect points. No actual effects on real accounts unless independently authorized.
- [ ] Harden container/database/SSL/assets/mail/callback/ outbound transport config before any actual customer activation. All provider users whose credentials/tokens it handles have separate clear data-hosting terms/costs policy.

### Phase 2 — end-customer app and replacement migration

- [ ] Ship narrowly relevant branded Website+CRM+Email flows and selected communication/calendar/booking path. Compare workflow outcome parity (not pixel match) against current active customer journeys.
- [ ] Migrate contact/pipeline/appointments/contracts/status/history in bounded export/import/reconciliation waves with source id crosswalk/report, current customer ownership clearly selected and safe rollback.
- [ ] Move customer public/auth/workspace UX into corresponding Odoo views/routes. Retire end-customer records/screens from agency after explicit acceptance, turn legacy domains/public booking into temporary supported redirect/update key rules not silent close.
- [ ] Convert existing agency features in task-specific contracts; add pure agency objective docs/contracts/brands/worker provisioning/admin service per-client no cross install leak.
- [ ] Composed actual Paperclip→Ankole→Odoo full activity including provider consent, approved dry-run scoped effects only if authorized, readback, cancellation/revocation/restart and correct worker continue. No synthetic-qualified model-only proof.
- [ ] Only later add Sales/HR/other services using same service activation, audit and migration discipline; no explosion of all Odoo apps as company entitlement.

## 9. Approved end-to-end connector → reseller workbench → Odoo journey (owner flow, 2026-12-13)

This is the target interaction contract for the first enabled service (Sales as example; same lifecycle applies to Marketing when its actual manifest is offered). "Odoo app available" means app installed and safe for that agency's resell/customer use, not just a successful Python module install or name appearing in Odoo dashboard.

```text
1. Agency already provisioned in Paperclip; owner/admin and team existing
2. Connections → Sales (or Marketing) → resell mode
3. Layi provisioning collects all exact Odoo/settings/consent needed
4. Server-only manifest enables the service on that agency's Odoo DB, config and portal mappings
5. Connections displays the actual provisioning/retry/waiting/ready state
6. Agency owner/admin opens "Go to agency"
7. Layi validates current human session + membership + installation scope; one-time handoff
8. Layi agency workbench loads agency identity/current staff role/company clients/service health
9. Click customer → existing customer project/manager/worker/service binding is resolved
10. Verify current agency staff permitted to operate that exact customer (delegated action)
11. Same customer-facing template/project screen loads for staff as for actual client owner
12. Odoo application appears inside the authorized template/secure portal,
    branded for the reseller; backend navigation/admin not indiscriminately exposed
13. Human manual action and Ankole worker action share narrow Odoo business operations
14. Receipts and evidence flow via Layi integration back to workbench and waiting execution
```

### Detailed actor/handoff rules

- **Already a genuine Paperclip user/agency:** a customer agency is onboarded through the existing Paperclip/teams/auth route (never rebuilt in the new workbench). Staff roles and team management remain canonical there. This is different from business end-clients, who remain existing Layi customer projects.

- **Connector provisioning is operator intake plus service install, not a registration flow variation per Odoo module.** A versioned manifest specifies which required fields it legitimately needs: business/human/service origin, selected module set, domain, acceptors, required native provider credential and possible billing plan optional capability. Validate required terms/choices on server; can resume pending state. Do not infer shipping address, tax settings, custom-data permissions, phone or email delivery permission from module requirements unasked.

- **Admin "Go to agency" is not on-click company switching:** issue a short-lived one-time handoff at native Layi auth owner bound exact issuer/subject/current agency/installation/return path and short redemption expiry. Workbench verifies server-side; URL is never lasting identity or permission. Existing better-auth/Entra authentication owns current human identity. Revocation/membership demotion denies fresh issuance and next guarded operation, not just login page display. Handoff cannot mint new company, impersonate another tenant, or exchange company token for an unrelated Odoo issuer/user claim.

- **Agency launch preserves Odoo native per-DB service boundary:** map trusted target DB internally, not browser changeable names. Odoo may be rendered in agency-branded customer-facing context using authorized Odoo OIDC bridge or native dedicated user session when actually qualified; otherwise only use project-scoped Layi domain views from Odoo records. Do not force an iframe-based Odoo backend embedding if cross-origin SSO and frontend integration are unsafe or unestablished; `sales.layi.ai` may be a dedicated service-branded frontend/gateway to that company's applied Odoo models. The data/route authority is the same not duplicated by presentation choice. Each app path and authentication return route must be versioned, explicitly allowlisted and preserve exact client/service boundary. Do not copy user passwords or existing agency service bearer into frontend/web browser/Odoo.

- **Customer click = delegated operation with accountability, not identity takeover or blanket admin.** Retain real staff ID, authorized agency/customer/project, role/purpose, restricted permitted actions and explicit badge "Acting for [customer]" + return control. Operator is not recorded as customer owner and must not become a hidden global Odoo superadmin. Use same customer view but enforce intersection of available customer operations and the agency staff's assigned project/service/action grants.

- **Business-owner customer access:** owner with its own verified customer session sees the same shared customer workspace/template for its mapped Layi project service. It does not inherit agency administration/staff or cross-client permissions. Customer/staff account bearer cannot be exchanged into agency or different project auth. Navigation filtering is presentation; backend ACL/domain gateway enforces every read/action.

- **Project confinement remains a prerequisite in the shared agency DB mode:** a customer-facing page/project call cannot return another client's CRM/history/chat/attendees/files/evidence by editing ID, host or filter. Every read/mutation returns through current project-bound proxy scopes or specific native Odoo ACL/module—explicitly verified not assumed. Failed/dangling bindings hard fail clear owned unavailable state. Current staff can only access agency clients currently assigned to agency; its existence in Paperclip alone does not supply every customer project access.

- **Customer workspace → Layi agents:** normal task/customer-worker discovery maps project to the dedicated manager/allowlisted specialist, operation budgets/approval/current auth. No new "admin impersonation" advisor shortcut. Same actual action API used manually with non-human identity; request is additionally bound to task/run/permitted tool. Odoo simply provides read/write domain records/method and subdomain transaction result; Ankole determines agent execution already owns wait/receipt in that ordinary session.

- **End of loop:** readback record/evidence stored canonically in Odoo; event/receipt transported with existing `operation_id` + request identity + actual task/run as required. Paperclip updates business goal/evidence/views without duplicating Odoo record truth or runtime status; workbench sees project-service progress/source freshness. No "Sales activated" or client-ready word if configuration, provider/cross-client auth or baseline acceptance failed.

### First concretely authorized technical vertical

The next bounded proof plan is **Sales connector → actual agency handoff → agency shared workbench client selection → customer sales module/contacts/opportunities/vanity path + actual current agent can read/create qualified opportunity in exact customer scope**. Begin with isolated sample agency + two sample end-clients and disabled external provider effects. Verify:

1. Authentic agency admin allowed through connector/handoff; ordinary member/other-agent denied both workbench admin and cross-customer.
2. One-time handoff cannot be replayed, be accepted after expiry, or be used for a different user/agency; revoked agency membership makes next write reject.
3. Unprivileged business owner sees only its customer view; agency operator view preserves actor badge and scoped command restrictions.
4. Arbitrary URL/project/id changes, database header overrides, spoofed claims, cross-client record references/reports/files are denied; there is no fallback to agency-wide or all project records.
5. Customer owner personnel authorized Odoo current user/membership, staff delegated role, agents run-scoped permitted tool have distinct actual auth, no shared admin login.
6. The same read/create opportunity action through public customer UI and authorized Layi worker calls uses matching postconditions/revision/replay receipts. No separate backchannel '/internal/admin/execute'.
7. Genuine Ankole admitted execution either completes with worker-visible durable receipt or preserves evidence-pending state; uncertain timeout reconciles old request no second effect.
8. All external messages, spend, financial commitments and exports default off. No live data migration, no user deletion resets, no external sending/billing for local proof.

### Reuse the existing agency investment and bind Odoo authentication to it (owner clarification 2026-12-13)

The owner confirmed `layi-marketing` becomes the visibly rebranded **Layi Agency**, not a throwaway second portal. Keep and independently retest the agency-sign-in on fresh current membership, agency/multi-install assignment, staff roles, agency workbench, client invitations/partial provisioning and agency admin delegation. Complete remaining customer status/project-linked service activation and resolve documented contradictions (legacy single-agency lookup despite multi-agency migration, frozen role/member or synthetic runtime assertions) per actual source/release evidence before treating it as turnkey.

#### Proven auth mechanisms to reuse

| Existing mechanism | Reusable responsibility | Required revision for generic Odoo service |
| --- | --- | --- |
| `src/lib/agency-portal.ts` `AgencyPortalStore` / `agencyPortalConfiguration` | Exact trusted Layi base & target allowed origin, browser approval redirect, `POST /api/cli-auth/challenges` using narrow `membership_read`; encrypted membership-only token, browser transaction consumed once, session issuer/scoped company/ref readback. Replace hard-coded "Marketing agency setup" wording/IDs with versioned generic agency/odoo connector registration. Do not create the directory of agency users again. Multiple agencies under same company require explicit selection with verified mounting not single row assumptions. | Generic semantic `layi.agency.v1` handoff config + secret registration bound installation/current client but not current project; preserve current member/subject readback on protected call. |
| `src/lib/auth/agency.ts` `readAgencyMembership` + `currentAgencyMembership` | Existing `/api/cli-auth/me` validates scoped bearer, freshness, actual member company identity/role; never blindly accepts native-session string/customer email. Require exact company, role actor from current response and membership still active. | Same reusable named membership guard for direct company admins accessing Odoo and agency staff to agency workbench. Project/customer scopes do not come from membership_read; must independently resolve/proof restricted project delegation and permitted actions. |
| `src/lib/auth/oidc.ts` + `auth/native-client.ts` + `auth/store.ts` | Authorization code, discovery, PKCE/state/nonce, exact selected account/current validated issuer ID, local revocable session. | Customer auth remains an explicitly selected browser/OIDC issuer session for end-client channel—not automatically agency's membership bearer. Reuse only generic code as appropriate with auth transaction's selected service/project scope. |
| `src/lib/auth/agency-customer.ts` | Verified selected configured customer provider and context derives from persisted origin/partner crosswalk rather than user url. Bind customer auth/no stale context; same page can compute backend scope but cannot self-assert assignment. | Customer entry to shared Odoo project page needs a supported purpose-bound Odoo IdP session or constrained native user projected after customer auth. Do not mix native customer portal account with agency-member user directory by username/email. |
| `src/lib/conversation-handoff-model.ts` | Contains navigation-only exact fixed project manager/company with native handoff service does authority; raw ids are no auth themselves. | Initial quick app-button deep handoff origin uses this pattern with short-lived auth, never public query personal data or permanent secret. Enforce target project/service permission inside actual destination. |

**Service-to-Odoo login adapter:** Odoo must not invent a generic "trust Layi user id" auth header. Use existing `auth_oauth` only with validated OIDC authorization-code/issuer/audience/state/nonce/PKCE (and exact-db mapping after existence readback), or a small `layi_identity` auth adapter implementing one-use short-lived Layi exchange proof limited to that registered app/instance/db/subject. Paperclip remains membership/role issuer and admission owner; Odoo uses its least-privilege local mapped service user for native UI session. No native Odoo password, name-equal-email matching, shared agency administrator creds or broad body header `X-Layi-Company-Id`.

For ordinary direct mode, subject maps to exactly one current Paperclip company product binding and that company's Odoo record role as authorized. For workbench project mode, the immutable verified agency→project binding selects the customer-confined Odoo scope and actor event—not the same global Agency Administrator role. Store current actor in each domain record/effect and check actual target project at next read/write, not only on SSO login. Agencies' **global admin designation is not automatically a global Odoo admin role**.

Ankole worker tool calls are never laid through browser SSO. Separate signed service-to-service constrained operation/replay contracts apply as described below; Odoo user authorization still tied to assigned project worker/machine or executed human scope only. UI portal credentials have expiration/current session revocation; stale worker/run permissions reject subsequent effects.

### Application-specific hostnames and dual launch paths (owner selection 2026-12-13)

Adopt a layered-public service-host pattern. Default domains reflect application, not baking client tenant identity into a hostname:

```text
sales.layi.ai           # direct-company service, properly installed
marketing.layi.ai       # later marketing namespace (use exact `marketing` spelling)
hr.layi.ai              # later HR service, not initially authorized
agency.example.com      # customer reseller-branded workbench (existing resolver)
app.agency.example.com  # optional customer operator project portal
```

Top-level `layi-agency` still fits the agency custom-domain onboarding workflow; "sales.*" is normal product surface rendered through either own service frontend/gateway or eventually native branded Odoo screens behind an application identity—do not use this to bypass per-db scope or create one shared public Odoo db for all customers and agencies. Cookie stays host/DB scope, never a `.layi.ai` universal browser session across services/clients origins. API/federation proof is bound per service/application and uses explicit CSRF defenses rather than an ambient parent-domain cookie.

Connector service setup selects at least one:

- **For my organization** (default checked) = direct internal operations on direct-company Odoo instance.
- **Resell to clients** (optional checked) = resell mode, creates service for agency per shared-db *confinement required* rule; also requires workbench + project auth/project isolation. Not another company/CoS parity default.

Checking both yields **Open Agency** (hands off to verified agency workbench) and **Open Sales/Marketing/HR** (authorized direct service destination), only after each target has verified `ready`. For single mode only the applicable ready destination is shown; do not link Agency button to direct-company UI and do not enable unfinished/unnamed HR.

Choices are independent service entitlements, not identity role. One company may operate its own sales app and be agency for others; do not let one global mixed-company CRM record leak into another client group. The agency's own direct sales app must be isolated from its reseller clients with a separately approved direct-operations DB/tenant boundary or independently proven project-confined operations. Its agency administration context is not itself sales data. Service manifests must state the intended binding and isolation explicitly rather than activating an ambiguous company-wide app.

The "automatic sign-in" is authorization-code/one-time proof exchange normally fulfilled opportunistically if existing valid current session plus latest company membership/role, else normal Layi login/approval then return path. Direct mode `role intact` = proper Paperclip current member role translated through exact target Odoo portal/group management, not member always administrator. Agency workbench `role intact` = current admin/owner trusted at native membership checker. Customer owner = independent verified end-client member with exact `project:...` scope to render its client workspace. Multi-agency initialization selects explicit allowed brand by verified handshake/map, not browser-chosen brand tab impersonating original company association.

### Agency repo transition to preserve

Keep existing agency branding/domain DNS/provision receipts and four-to-eight umbrella domains [documented above](<#6-layi-agency-target-ownership>). Migrate wholesale transactions without dropping IDs, original plan version/service entitlements/invite/provision/actor crosswalks. As end-customer modules retire, default agency route lands on workbench from `agency.portal...`, not legacy business-CRM full "customer ops". UI Brand name is **Layi Agency**; `layi-marketing` remains actual physical repository until owned companion migration creates/renames it with safe deploy/repository bindings. Do not hardcode permanent marketing-only UI copy into generic reusable "sales/HR" route/modules.

## 10. Research-first proof batch (started and verified 2026-12-14)

This batch verified actual selective deployment, current source auth/access contracts and agent-loop gaps. It did not authorize production migration or mixed-client real data. Isolated research containers used system-local temporary sample credentials never shared beyond local execution. No live Layi DB/service credentials were used.

### A. Selective Odoo app deployment is proven in real service/browser

Canonical source is Community 20.0 `ef61dbd2e967a67f3e094a4bdbf1d054d92f99ee`, private isolated Docker network, ephemeral Postgres17 with tmpfs data, Python3.12 exact manifest dependencies. No production resources touched; no raw default admin route exposed any secret to external network. Local UI http://127.0.0.1:8069 entered by reader for instruction/manual UI.

Observed `odoo-bin -d layi_research -i crm --stop-after-init --no-http`:

- **CRM installed** plus **50 declared dependent modules**; `sale_management`, `hr` remained **uninstalled**.
- `contacts`, `calendar`, `sales_team`, `utm`, `mail` and minimum declared CRM dependencies installed; `website`, `marketing_automation`, `social` were not mere transitive add-ons.
- **Zero `crm_lead` demo records** evidenced via database read after initialization.
- UI Apps navigation showed **Discuss, Calendar, Contacts, CRM, Email Marketing, Apps, Settings**, not every Odoo app. Real pipeline rendered at `/odoo/crm`. Plain guessed `/odoo/sales` redirected to Discuss; use action/native real route not guessed route semantics.
- Independently installing `mass_mailing` added Email Marketing successfully while sales_management/hr still uninstalled. Its live route is `/odoo/email-marketing` with Mailings/Recipients/Templates/Reporting/Configuration.
- Sample-looking entries in Email Marketing onboard UI had **zero `mailing_mailing` (0)** actual DB rows; demonstrates presence of presentation previews ≠ persisted business authority and needs labeled samples or removal in customer app.

**Verdict:** test server module installation per *selected service manifest* allowed. Infrastructure needed disposable DB + configured createdb limited role (startup refused `postgres` superuser and root warning (adopt unprivileged runtime + isolated bootstrap for explicit demos only)). Dependencies were large but selective. No need every Odoo app/module or sample dataset for basic operational app.

### B. Auth/tenant research result — duplicate authority must be avoided

- `res.company` is an Odoo internal legal/business entity. `company_id` and `company_ids` on `res.users` are that native company membership, unrelated to Paperclip UUID.
- Direct Layi company maps to **one explicitly registered Odoo database** and one actual internal `res.company` row, whose **int DB ID** is stored in server-side crosswalk. Existing persona fixed IDs/mandatory local users not automatically Paperclip company ID.
- End agency client = Paperclip `customer_projects.project_id`. Not another Odoo company or its raw integer exposed on client inputs. `Layi project key indicates operation name/read scope only; no service/browser/project membership privilege closed in it`.
- `membership_read` from layi-marketing today proves actual human company membership for agency admission but says nothing about target DB, client project, agent run, named Business tool access, spending, Odoo role. Same browser token not used as Odoo service token.
- Existing auth method active current better auth user session returns membership role but clients follow `/cli-auth` fragment redemption and their backend revocable cookie. Use *registered generic service agreement* preserving current user|company|installation|callback scope. Layi customer native/OIDC login is separate actor. No migration based on same email alone or attaching company global membership into customer's project role.
- `res.users` is both actual local interactive session identity and API-key-bound bot identity. Distinct low-privileged machine keys and traceable human operator/delegating agent/person natural ident keys with existing native public/partner group model; disable password for non UI bot users. Do not permanent prompt global run/service admin.
- New versioned contracts needed for db/provision and user mapping once exact schema anchor selected. No existing `layi_odoo` provider/tool/method/connector implementation yet. Current native auth access model uses Open ID code/claims; stock auth_oauth may invite/auto provision so disallow auto user for our exact contract.

### C. Project confinement technical result — possible but has required enforcement layer

Stock Odoo doesn't understand Paperclip customer project. First business operation narrow extension `layi_crm_scope` (candidate module name not installed). It maps immutable Layi project to explicit DTO and row security:

1. `company_id` remains one agency legal company; **not** reassignable from request. Immutable `layi_customer_project_id` with database-uniqueness/id reference and database authority revision tracks a customer. Every model/node in selected CRM flow gets same work due highest trusted parent/invariant check.
2. **Global access constraints (`ir.access` without group_id)** are mandatory: ordinary group privileges combine with additional unrestricted Sales/partner rules so per-group alone unsafe.
3. Custom Context includes exact authenticated session user, current company, allowed service/project, permitted action IDs/role; flagged cache context ensures no inherited unscoped cached read/prefetch. Never `sudo()` public arbitrary calls.
4. Minimum two operations: read **contacts** and create **opportunity**. For contacts/opportunity the guards cover projects/stage filters, assigned owners, `crm.lead` team company derivation, `res.partner` commercial child hierarchy, messages+followers, attachments (public or access tokens must disabled for scoped assets), duplicate email matching, de-duped partner creation/per-project constraint. Odoo stock `res.partner.email` and normalization has no unique constraint.
5. Deny grouped-all-stages from `_read_group_stage_ids(sudo)`, native cross items partner/email matches, merge/mass convert/import bulk/native mail `thread.sudo().message_post`, arbitrary subscription action/act doc bypass res_model/res_id, href attachment/raw `/web/content` and `/web/image` bypass of unscoped public owning.
6. Leads → messages → attachment graph includes proper parent all the way. Failing to resolve consistent owned project denies operation/reports payload; raw `Store` action/DTO/filter export not trusted unvalidated metadata. No empty set to imply "on behalf all subjects" multi plied manager/agent members under role.
7. Stock Odoo UI not safe wholesale for shared multiple unrelated customer data until complete report/route/controller graph incl attachment's Public deep URLs, exports, digest and followings tested. Default curated project gated view/operations until acceptance full. Full stock generic ORM model/method browser public api/dbo exposed is **not acceptable project confinement**.
8. For larger customer 200 project size regression indexes and two customer adversarial negative case on all relation read/write/export stages/files shared people endpoint; zero direct/private cross project data. Otherwise business app not licensed for an agency reseller DB, direct company default baseline unaffected.

### D. Agent driving ODoo current found missing contract and implementation

- Current `NATIVE_PROVIDER_CATALOGS` includes **no Odoo provider**. Registration of arbitrary RPC proxy on a toolConnection for generic model/methods would allow nonlinear graphs and unsafe cross customer IDs. Should named Own knowledge typed operations such as `odoo.crm.contacts.read` and `odoo.crm.opportunities.create` from actual registered catalog with static input/output schemas authority.
- `layi-odoo` adapter maps authenticated `company_id|project_id?|agent_id|task_id|operation_id|request_id|release_revision|authority revision` (conditional agency project) to exact bound DB and operation. End customer agent and ordinary company agent via separate allow scopes. Human **cannot** choose Odoo user, DB, role, budget, `res.country`, or raw methods via from request.
- Transitional operations use `POST /json/2/<model>/<method>` with **noninteractive bot user key scope rpc**; exact allow-listed public Odoo model method not `_private`. One call = single SQL transaction. If receipt/log/outbox rows all belong same write transaction then transaction commit event allowed out of actual DB await completion asynchronous gateway; chain separate HTTP calls never atomic. Side effects provider call only via original established paperclip credential tool owner or explicit new dedicated one (never copied).
- Consume in-memory regular Ankole HTTP MCP same joined action paths low level tool aggregator existing tools invoke: real agent cannot simply own `pcp_project…` permanent admin secrets. New tool admissible envelope binds exact active/dedicated manager, customer project param/goal budget current tool grant plus request-digest to execute. `GET` receipts `by-request` path ensures replay no new effect; `invocationId` no universal persistent opaque credential.
- Own operation IDs from Paperclip runtime `operation_audit` stay correlation only, not Odoo site tenant/project identity or tool share universal initial. Additional task/runtime jobs IDs might not universal supplied in existing customer Project tools impl (`runId:null`), need specific one if require spent-run revocation exact application processor.
- Odoo native operation creates human/case contact record+notes, reads back scoped DTO; typed callback includes `operation_id`, request id, scoped result/pending/out err and lineage actual lineage restrict. Result verified domain inputs filtered on trusted receipt then post to Paperclip ordinary event/projection/evidence bridge does not classify native state to execution state. `layi-integration` messages persist retry/dedup only not new canonical company goal executor.
- No instant success after function returns / API HTTP 202. Should have long pending will await genuine executor result event plus independently reported source revision/destination deliver idempotent commits. Business outcome acceptance separate normal Paperclip owner.

### Exact upcoming prototype order

1. Propose one **sales direct company** narrow Odoo identity map + one **reseller agency with two isolated customer projects**. Author contracts after binding to Paperclip current actual schema (e.g current active customer_project_id/new operator database-map rather than hand-waving registry not exists). Mark docs not deployed until these actually created.
2. Write failure-first tests using customer actors: wrong membership/tenant/project/revoked agents/cached search cross-record and attachment blocks, duplicate mail/csv imports, changes input on replay, updated versions use actual local Odoo rpc calls in temporary fixture. Do minimal project local user metadata/setup actual rule unit/transport scope.
3. Build only **narrow Odoo `layi_crm_scope` module** and tiny layi-odoo broker service for scoped contact/read and create opportunity via own facade + synchronous business readback. No large ERP adapter start.
4. Re-use existing Paperclip controlling connector owner+Ankole tool path to execute test action against listing catalog, one typed allowed tool and serialize validated/public receipt. Then agent detect evidence waiting/other tool notification? Current command pub/sub callback owner requires new registered adapter method; do not manufacture until bound.
5. Direct SaaS mode tests first additive; mixed-client mode restricted until global row security/attachment/project reports complete as above. Turn eventual two customer buttons only after each selected mode's actual readiness checked.
6. After this prototype actual `layi-agency` frontend stability/components reused by migration with UI expectation; conversation/project tools update only future contracts declared. No client/business current marketing migration by this educational proof.
7. Research container and ephemeral data must be destroyed end of UI verification after evidence/results recorded immediately below, unless explicit owner requests local manual access to 8069. Stop local dev server gracefully and prune only the named research db/app/network helpers that belong this batch; never global data prune. `.git status` source only new `NORTH_STAR.md`; upstream Odoo source patches no changes.

## 9. Reseller workbench component evaluation (owner supplied candidate list 2026-12-13)

**Conclusion: no candidate supplies Layi's agency portal/control plane.** Do not replace current agency identity/project work with a marketing-tagged product; the thin agency workbench remains project-aware and needs a new safer lifecycle/UI contract rather than trusting the active broken path. These are auxiliary tools, not tenanted authority.

| Candidate | Correct role and decision |
| --- | --- |
| **Appsmith Community** | Optional internal/read-only reporting renderer over scoped Layi view APIs. Not end-customer portal base: official branding, private embedding, OIDC and granular access control are paid commercial tiers. Its CE roles have no agency-project-on-behalf model. Do not direct Appsmith to Odoo with shared DB/API secrets or trust query filters as tenant security. |
| **Lago CE** | Strong candidate as separately qualified metering/billing engine only. Connect exact immutable Paperclip project/client billing mapping, plan entitlement lifecycle/wallet/invoice receipts and no automatic financial claim. Lago organizations, roles, multiple billing entities/premium features and price books do not become Layi identity/permissions. Must audit AGPL obligations and invoice ownership if both Odoo and Lago issue documents. Not a branding/onboarding/control plane. |
| **BoxyHQ Jackson → Ory Polis** | Optional enterprise federation/SAML+OIDC/SCIM interoperability when real agency customer requests it. This is current BoxyHQ Jackson path; maps verified claims into existing Paperclip current memberships, exact agency/project role constraints. Not a white-label customer portal. Polis `/ee` branding restricted-brand decision; no EE source inferred freely under Apache. Directory sync does not itself grant worker tool/project/DB capability. |
| **Retraced** | Optional if durable audit-log search/export gap cannot be fulfilled in current existing owner receipts; specialized audit service not auditorily proven business readiness. Extra processor, search/db/cron infra not justified while existing transactions/audit path unresolved. |
| **Frappe Press** | Passing study only. Frappe Cloud-oriented site/team/bench/server/billing/payment-support-role structures demonstrate support access/non-destructive delegated access patterns, not Odoo/Layi project pipeline. Deployed to operate Frappe hosting/Agent/Ansible and tied Frappe plans/sites/certifications; would displace existing control plane, not complement it. Do not use as agency portal. |
| **Chatwoot CE** | Specialized option for helpcenter/customer-support conversations only if separately selected as a product capability; CC core licensing separate from restricted enterprise dir. Not sign-up/reseller-project/lifecycle app; end-user operator/admin role not same as agency project scopes. No candidate placed at core service execution path. |

### Direct company vs reseller company end-user flow
1. Paperclip already handles agency/team permissions, ordinary tool enabling and CoS/provision/member hierarchy; these are reused.
2. Staff selects existing connector "Marketing" or "Sales" and chooses a labeled service package and **operating mode = own operations (direct) or resell (agency)**; no entire company stack activation.
3. Versioned service manifest activates selected Odoo modules, credentials, health checks and actual ready states on the company's designated DB/application. Direct mode has same operator/customer scope—not artificial extra service layer.
4. Agency uses own workbench to brand website/host, invite companies/users, set project/local roles and approved service entitlements. Each client creates existing Paperclip customer project and dedicated manager via existing idempotent call, not another company and not another native company directory.
5. Actual associated client OAuth/provider/token is assigned only to exact current project/agent with scope; large-scale agency Odoo DB mode only passes `reseller_requires_domain_confined`. Before that gate, direct company flows and agency project/status/project-intake configuration may proceed without enabling cross-client native data paths.
6. Project-specific views/evidence are rendered in workbench/from domain API; do not give customers unrestricted Odoo navigation or allow hidden tenancy to leak via portal, agency view, report or generated file.

## 9. External technical references

- [Odoo Email Marketing documentation](https://www.odoo.com/documentation/20.0/applications/marketing/email_marketing.html)
- [Odoo Google Gmail connector setup](https://www.odoo.com/documentation/20.0/applications/general/email_communication/google_oauth.html)
- [Odoo Twilio SMS documentation](https://www.odoo.com/documentation/20.0/applications/marketing/sms_marketing/twilio.html)
- [Odoo Marketing Card documentation](https://www.odoo.com/documentation/20.0/applications/marketing/marketing_card.html)
- [Odoo General Matrix for Community vs Enterprise](https://www.odoo.com/page/editions)
- [Odoo external API / atomicity and bot-user recommendations](https://www.odoo.com/documentation/20.0/developer/reference/external_api.html)
- [OCA resource-booking 19 baseline, explicit migration needed](https://github.com/OCA/calendar/tree/19.0/resource_booking)
- Existing scoped provider operations contract: [`layi-marketing/contracts/marketing-live.md`](../layi-marketing/contracts/marketing-live.md)
- Existing customer-project authentication/negotiated capabilities: [`layi-integration/docs/customer-projects.md`](../layi-integration/docs/customer-projects.md)

*No database/service deployment, migration, network/provider registration, enterprise modules or OCA dependencies installed during the baseline authoring. This document sets what to do and what not to do; before implementation bind each new method/type to the actual chosen schema anchor and run focused TypeScript/Python/Postgres/authorization/UI validation.*
