# Task 49 T1 + T5 evidence — `app_tool_action` witness & auto-extension

Disposable, reproducible evidence for ADR-027 §7 acceptance items **1** (T1) and **2** (T5).
Nothing here is product code: the fixture addons are **test-only** and the reader
(`layi_app_tool_action/models/derivation.py`) is **never** modified.

## What it proves

* **T1 — the same derived `app_tool_action` shape across ≥3 apps.** The witness
  derives `sale`, `calendar`, `crm` from the committed reader and asserts every row
  carries the identical key set
  `{app, model, verb, args, description, authority_class}` and every `args[]` entry
  the identical arg-key set
  `{name, ttype, label, help, required, readonly, relation, choices}` — so only the
  app and the values differ. It reports per-app action counts, the shared
  `app.<app>.read|write|transition` authority-class naming, and the declared
  (non-CRUD) verb counts.

* **T5 — auto-extension with zero code change.** A `res.partner` field
  (`m49t5_partner_ref`) is added by installing a **metadata-only** module
  (`m49t15-partner-field`, which declares no reader logic) through Odoo's own
  installer. Before: the field is absent from the derived `args[]` and the app
  derivation digest is `X`. After: the field **appears** verbatim in
  `args[]`, and the derivation `digest` **and** `revisionDigest` change. The
  runner also proves the mounted reader file is **byte-identical** to the working
  tree (`sha256` compare), i.e. **no repository source file was edited** for the
  field to appear.

## Run

```bash
bash odoo/layi_addons/layi_app_tool_action/tests/evidence/t1_t5_witness/run_t1_t5_probe.sh
```

Requires Docker and the local image `layi-m42-qualified-native:configured`. The
runner builds a disposable addons dir (working-tree addons + the two fixtures),
starts a disposable Postgres on loopback `5598` and a disposable database
`module49_t1_t5`, runs three `odoo-bin shell` phases, then removes ONLY its own
`m49t15-*` containers and its scratch dir. No commit, no push, no deploy.

`last_run_before.log` / `last_run_after.log` are the raw transcripts of the most
recent run.

## Note on app ownership

`res.partner` is owned by the alphabetically-first **installed** module that
declares it (`account` in the qualified stack), not `base`; the witness resolves
the owning app dynamically via the reader's own `_app_for_model`, so it stays
true as the fixture set changes.
