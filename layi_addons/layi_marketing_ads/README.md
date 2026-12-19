# Optional Marketing Ads handoff

Install `layi_marketing_ads` with `layi_marketing_workspace` and `layi_workbench_context`. The current direct-session overview includes the shared workbench panel even when Ads is unavailable. No new HTTP endpoint, login bridge, provider call or Ads data store. The original controller checks the native person and direct-company Marketing grants; the inherited layout shows links only for a current native session with a matching server binding.

## Server configuration

Default: unavailable. Set `LAYI_MARKETING_ADS` on the Odoo process to **one JSON object** only after an administrator independently confirms the customer UUID on the trusted agency host belongs to this exact direct company and service. Use the following schema (placeholders intentionally invalid):

```json
{
  "database": "<native database reference UUID>",
  "company": "<layi_company_uuid>",
  "application": "<Marketing application UUID>",
  "binding": "<workspace service binding UUID>",
  "origin": "https://agency.example.test",
  "customer": "<Marketing customer UUID>",
  "verified": true,
  "evidence": "<UUID of the administrator's verification record>",
  "expires": 0
}
```

Use canonical lowercase UUIDs, a bare lowercase HTTPS DNS origin (no port/path), and a future integer Unix timestamp in seconds. Only one binding per process; all other scopes fail closed. The verification record is an operator attestation, **not** fetched or independently proven by Odoo. Remove or replace the environment value and restart workers on revocation or reassignment. Never derive the customer from a company ID or supply credentials. The customer UUID is visible in the browser URL.

## Destination

`layi-marketing/src/lib/portal-navigation.ts` accepts `/portal/advertising?customer=<uuid>`; extra plan/create parameters are not supported. `src/app/portal/[[...path]]/page.tsx` checks its own session, exact authorized customer, access state and role. `AdsWorkspace` mounts setup and existing local campaign planning. `#campaign-planning` targets the planning section. Authorized editors choose **New campaign plan** there. No draft is created on navigation. If redirected to login, return to the Odoo link after signing in. `src/lib/ads-setup-config.ts` disables real-data setup and allows only explicitly enabled synthetic local HTTP previews. The HTTPS handoff cannot enable setup or paid activity.

Run standalone checks from the add-on directory with `python3 -m unittest discover -s tests -p test_destination.py`. Run Odoo tests with the add-on installed and `--test-tags /layi_marketing_ads` in the isolated test database.
