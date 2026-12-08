# Release freeze — original v0.8.2 demonstration baseline

**Freeze date:** 2026-12-03. **Status:** locally smoke-tested with representative questions; the entire regression suite has not been live-run. Do not merge later experimental v0.8.3/v0.9/v0.10 agent or ontology changes into this baseline.

## Provenance

- Source: `BankLab_Original_Demo_GitHub_Ready_Model_Fix.zip`, based on `banklab_backup_before_v083_20261119_174149` and containing the Gemini model-default compatibility adjustment made before the successful live recovery.
- **No existing `.py`, `.sql`, `.json`, `.jsonld`, `.rdf`, or test source file was edited in this freeze.** The release only adds a Mac launcher, local runbook, freeze hash manifest and supporting documentation; the top-level README and `.env.example` received documentation/configuration updates.
- The recovered source is *pre-v0.8.3* and the best available presentation-era baseline; byte-for-byte equality with the exact 19 November demonstration has not been established.
- Each preserved source file's SHA-256 is recorded in `BASELINE_FILE_SHA256.json` to detect drift. The manifest covers files present in the previous model-fix archive, even if subsequently supplemented by documents.

## What was shown to work on the user's Mac

- Persistent Fluree v4.2.7 with named volume and synthetic ledger `banklab-stage4-sandbox-v052:main` at transaction `t:4` after a container restart.
- Synthetic group committed exposure **£679,350,000.00** for Williams and Sons Group PLC and its subsidiaries at 2026-09-30, with caveat on unverified ownership dates.
- Date validation rejecting 2026-10-31 requests for an unsupported snapshot.
- Some additional representative queries with satisfactory responses (not an exhaustive pass record).

## Boundaries

- No claim of production readiness, unrestricted agent exploration, complete FIBO import closure, or real legal-ownership evidence.
- PostgreSQL and Fluree contents are not embedded in this package; existing local deployment is necessary for full execution.
- A static secrets scan and offline tests cannot replace an independent pre-push review and employer IP/policy approval.

**Do not make code changes in this frozen package.** Make future development in a separate branch/repository after capturing a clean source baseline.

## Public-facing documentation revision — 2026-12-07

The frozen application and calculation code remain unchanged. The two historical YAML reference files received illustrative labelling and contact/certification-label changes only; all metric formulas and other data-product values are preserved. Public-facing documentation and attribution were updated. The original `BASELINE_FILE_SHA256.json` is deliberately retained as a historical baseline, not a checksum manifest for these revised documents. See `PUBLIC_RELEASE_REVIEW.md` for the exact revision scope and remaining local checks.
