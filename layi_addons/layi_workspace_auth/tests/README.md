# Operator test configuration

The harness used by local development starts a disposable independent PostgreSQL
database and an HTTP instance on `127.0.0.1`. Configure only test-generated
names/hashes/secrets in the instance environment. No real-customer session,
password, native API token, or Tenant database may be used.

The harness must initialize the reviewed curated roots, a configured company and
its existing/reseller brand, a registered Business integration scope, and a real
native nonadmin `res.users` employee and `layi.workspace.mapping` with exact
operation provenance, member id, and OIDC issuer+subject. The test-only consume
and membership callbacks are explicitly synthetic and require fresh transactions
and generated scoped proofs; they are not package production resolvers.

It must assert an actual mapped native session cookie and subsequent curated GET,
then deny replay, missing scope, wrong agent/user/service, and revoked role. No
mock `Mapping{id,state}` or fixture is sufficient for production approval. The
manual application must separately verify a real BetterAuth session and native
member map for a current active person, and the configured service/provisioner
must show genuine Odoo registration evidence.
