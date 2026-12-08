# BankLab v0.8.2 — local Mac runbook (validated environment)

**Scope:** The recovered *pre-v0.8.3* demonstration source, **not** later v0.8.3/v0.9/v0.10 experiments. This is a local synthetic-data teaching demo; not production, not a self-contained database distribution and not a claim of exhaustive testing. Original Python application code is unchanged relative to the previously tested model-fix ZIP.

## What we confirmed on 3 December 2026

- On the original Mac, PostgreSQL container `bank_postgres`, Fluree v2 container `bank_fluree` (localhost:8090), and Fluree v4.2.7 container `bank_fluree_stage4` (localhost:8091) were present.
- Stage 4 originally used `--memory` and lost its ledger after a process restart. **Never run the Stage 4 demo with `--memory` again.**
- The old memory-only container was renamed `bank_fluree_stage4_memory_backup` (leave it untouched for now).
- The persistent replacement is named `bank_fluree_stage4`, has **Docker volume** `banklab_stage4_persistent:/var/lib/fluree`, publishes `127.0.0.1:8091:8090`, and has no `--memory` command.
- The isolated *synthetic* ledger `banklab-stage4-sandbox-v052:main` was bootstrapped with four graph assets and reached `t:4`. The ledger listing retained it at `t:4` **after `docker restart bank_fluree_stage4`**.
- Local Streamlit answered the known group scenario with **£679,350,000.00** for Williams and Sons Group PLC at 2026-09-30, with the caveat that observed legal hierarchy/ownership dates are synthetic/unverified. Some other questions were sampled successfully; a full automated live regression was not performed.

## One command to run on the ORIGINAL configured Mac

Unzip into its own folder (do not overwrite `~/bank-data-lab`). The archive already includes the scripts. In Terminal:

```bash
cd ~/banklab-demo-frozen/BankLab_Demo_v0.8.2
./start_banklab_mac.sh --enable-demo-execution
```

The command uses your **existing** BankLab Python venv and private `.env` at `~/bank-data-lab/banklab_poc_addon/.env`. It will start **existing** Docker containers if they are stopped, confirm Stage 4 is persistent and the ledger has `t >= 4`, then launch Streamlit at <http://127.0.0.1:8505>. It does not create or alter Fluree ledgers, database records or Docker volumes.

`./start_banklab_mac.sh` without the flag runs in browse/discovery mode with sandbox execution OFF. The execution flag opts in **only** to the existing local read-only synthetic financial demo. Independent Python policy controls still apply. Never use this opt-in on real banking data.

If `.env` is elsewhere, prefix the command with `BANKLAB_PRIVATE_ENV_FILE=/absolute/path/to/private/.env` (do not store this path with credentials in the repository). Optional model override: `BANKLAB_MODEL_OVERRIDE=gemini-3.5-flash-lite`. The launcher overrides the old model from your previous private `.env` because `gemini-2.5-flash` returned HTTP 404. Model availability can change.

To stop Streamlit, press Ctrl+C. Docker containers are intentionally left running to preserve their services.

## Read-only diagnostics

```bash
docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'
docker inspect bank_fluree_stage4 --format '{{json .Config.Cmd}}'
docker inspect bank_fluree_stage4 --format '{{range .Mounts}}{{.Name}} -> {{.Destination}}{{end}}'
curl -sS http://127.0.0.1:8091/health
curl -sS http://127.0.0.1:8091/v1/fluree/ledgers
```

Expected: no `--memory`, named volume `banklab_stage4_persistent`, health `status:ok`, and ledger listing containing an object with `name:banklab-stage4-sandbox-v052`, `branch:main`, `t >= 4`.

### Graph restoration — **only if the persistent ledger is actually missing**

**Do not run bootstrap on an existing, partially loaded or production ledger.** The original ledger cannot be recovered from RAM after process shutdown. The following commands *write* to the new isolated synthetic ledger; obtain appropriate local backup/snapshot first. If the ledger is present, skip this whole section.

```bash
cd ~/banklab-demo-frozen/BankLab_Demo_v0.8.2
source ~/bank-data-lab/banklab_poc_addon/.venv/bin/activate
python -m banklab_poc.redesign_stage4_fluree --preflight-payloads
python -m banklab_poc.redesign_stage4_fluree --probe --url http://127.0.0.1:8091
# ONLY after proving the destination ledger does not exist:
python -m banklab_poc.redesign_stage4_fluree \
  --bootstrap-isolated-test-ledger \
  --ack-isolated-test-write \
  --url http://127.0.0.1:8091
```

The original snapshot assets are under `reference/stage4_fluree/`. The loader writes four synthetic payloads and verifies representative asserted-type readbacks; FIBO import closure remains unverified. It does not restore an exact historical ledger or generate real ownership validation. Confirm ledger `t:4` after a restart. **Never substitute or mount the older v2 Fluree volume for v4.**

## Minimal post-start regression

- [ ] Medallion, metadata, measures, ontology, data-products, and agent tabs load.
- [ ] Group committed exposure: Williams and Sons Group PLC, all subsidiaries, as at 2026-09-30 GBP = £679,350,000.00, with synthetic-hierarchy caveat; independently examine evidence.
- [ ] Unsupported 2026-10-31 reporting date is rejected, not silently replaced; check zero Gold reads where trace available.
- [ ] Basic ontology and governed-measure discovery work within v0.8.2 scope; do not expect v0.8.3 linkage exploration.
- [ ] Run `docker restart bank_fluree_stage4` then confirm ledger listing retains `t >= 4` (already verified 2026-12-03; recheck only if changing infrastructure).

## Safety and sharing

The ZIP contains source and synthetic *reference* files, not your running PostgreSQL dataset, Docker volumes, Fluree commits, or Gemini account. Other users cannot run full financial calculations from the ZIP alone. Keep the repository private until the public-release checklist is complete. Review employment/IP/third-party licensing restrictions before sharing. Use the existing private `.env`, never commit/copy it. See `GITHUB_PUBLISH_CHECKLIST.md`.
