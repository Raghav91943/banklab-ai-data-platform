# BankLab Redesign v0.3 — Stage 2: Gold Metadata & FIBO Mapping

**Stage 1 (Bronze/Silver/Gold + DQ) remains functional. Stage 2 adds the complete Gold column catalogue and proposed ontology mappings.** The older `app_poc.py` and its v4.5.1 agent are not replaced or modified by this archive.

## What you will see in Streamlit (Tab 2)

### 2A · Gold Metadata Catalogue

- Self-explanatory introduction: what this is, why it matters, how BankLab will use it.
- Every accessible `gold` table/view discovered from **live PostgreSQL information_schema** — not a fixed list of columns coded into the agent.
- One complete register of **all Gold headers**, PostgreSQL type, draft business name/definition, stable field reference, semantic role, review status.
- Detailed drill-down per dataset: description, grain, proposed owner, individual field details, DQ rule references, lineage notes. Optional live Gold data sample.
- An explicit indicator for approved join paths. **No join is approved by default.** A borrower ID or a parent ID does not authorise a SQL join or certify corporate group ownership.

### 2B · Gold Metadata ↔ FIBO Mapping

- **Always-visible, plain-English explanation** of Class, Object Property, Datatype Property, IRI, what a Gold mapping claims, and the distinction between verifying an IRI and approving a semantic equivalence.
- Three cautious mapping **proposals** (all `PROPOSED`, all `RELATED`, none approved):
  - `commitment_amount` → FIBO monetary amount context (`hasMonetaryAmount`)
  - `drawn_amount` → FIBO monetary amount context (`hasMonetaryAmount`)
  - `borrower_party_id` → FIBO borrower relationship context (`hasBorrower`)
- A selected mapping's full exact FIBO IRI, proposed OWL element type, rationale, ledger and validation status.
- **Check exact IRI in Fluree** button: queries the **dedicated** `bank/fibo` ledger read-only. If the IRI is absent from our selected ontology slice, the app does **not** infer that the IRI doesn't exist in the complete FIBO.
- Explicit fallback principles: approved metadata can be used without FIBO; ambiguous/unreviewed meaning cannot; rejected mappings are not trusted.

**Important limitations:** The initial annotation file is *draft business content*, not a bank's certified data dictionary. A field like `commitment_amount` is a number, not literally an OWL `ObjectProperty`. Stage 2 uses explicit `RELATED` mapping relations, never asserts a false OWL equivalence. Stage 2 does not implement an AI agent or an OWL reasoner. The FIBO ledger itself is loaded in your existing environment; the full ontology visualiser is Stage 3.

## Local install on Mac (Stage 1 already applied)

Download the Stage 2 v0.3 ZIP into `~/Downloads`, then from Terminal:

```bash
cd ~/bank-data-lab
unzip -o ~/Downloads/BankLab_Redesign_Stage2_v0_3_Metadata_FIBO.zip -d ~/bank-data-lab
cd banklab_poc_addon
source .venv/bin/activate
```

**Preview all Gold assets/headers without modifying the database:**

```bash
python -m banklab_poc.redesign_catalog
```

**Register the metadata** — this **creates/updates only separate `meta.banklab_v2_catalog_*`, `meta.banklab_v2_fibo_mappings`, and `meta.banklab_v2_gold_relationships` metadata objects**:

```bash
python -m banklab_poc.redesign_catalog --apply
```

This never changes existing Bronze, Silver, Gold facilities or v4.5.1 SQL, measures or code. It does require PostgreSQL permissions to create/insert/update the **new metadata tables**. The Stage 1 Gold view must already exist; the command refuses to register against an unbuilt Stage 1.

**Run relevant offline tests:**

```bash
python -m pytest -q tests/test_redesign_medallion_stage1.py tests/test_redesign_visible_layers_v0_2.py tests/test_redesign_stage2_gold_metadata.py
```

**Restart Streamlit:**

```bash
streamlit run app_redesign.py --server.port 8504
```

Open http://localhost:8504 and choose **2 · Metadata & FIBO Mapping**. All six tabs remain visible; only Tabs 1 and 2 are implemented.

## Optional: verify mapping IRIs against real Fluree

The UI has a non-persistent **Check exact IRI in Fluree** button. If you'd also like to **store the purely technical `IRI_VERIFIED`/`UNRESOLVED` status** in the new registry:

```bash
python -m banklab_poc.redesign_catalog --verify-mappings
```

This performs network requests to your configured local Fluree service **before** updating any registry statuses. A connection error stops this command: it does not invent a successful verification. The check distinguishes expected ontology element type from what was found in the ledger. **It cannot elevate a mapping to `SEMANTICALLY_APPROVED`**, and none of these three proposals are pre-approved.

Default ledger: `bank/fibo`; configure a different ontology-only ledger using `BANKLAB_FIBO_LEDGER` in `.env`. The Fluree endpoint is currently the legacy Fluree v1 `POST /fdb/<ledger>/query` contract used by earlier BankLab ontology imports. It may need adapting if your local Fluree API uses a newer query interface.

## Editing the initial draft business metadata

The file `reference/redesign_gold_annotations.yaml` contains draft definitions for the **16 detailed facility Gold columns** and **6 currency-summary Gold columns** present in Stage 1. You can edit descriptions, semantic roles, lineage and DQ references, then run `--apply` again. The sync updates **draft** annotations but does not overwrite reviewed/approved registry entries. Any other Gold table/view/column is discovered with technical schema metadata even if there is no business annotation; it remains `DRAFT` / `TECHNICAL_ONLY` pending review.

The YAML proposals are *starting hypotheses*; do not edit an ontology target IRI simply to make a check pass. Confirm the actual FIBO definition and appropriate relationship/path before semantic approval.

## Stable IDs and renamed Gold fields

Stable `GOLD-DS-<uuid>` and `GOLD-ATTR-<uuid>` identifiers are stored in PostgreSQL; **they are not generated from the table/column names**. Running sync twice preserves these IDs and does not duplicate mapping proposals. A new Gold column is automatically inventoried as draft, not automatically authorised.

If a column was explicitly renamed in Gold and has not yet been synced under the new header, use a **reviewed physical rebind** to preserve its stable ID:

```bash
python -m banklab_poc.redesign_catalog \
  --rebind-field 'GOLD-ATTR-<existing-id>' \
  --to-column 'approved_credit_limit' \
  --reason 'Reviewed physical rename of commitment_amount in Gold view'
```

The command checks the actual Gold schema and unchanged data type; the old physical field must no longer exist. It resets metadata and mapping approvals to draft/proposed and leaves an audit row. It does **not** infer that a similar new field has equivalent financial meaning. If the new field was already registered by a previous `--apply`, review the two catalogue records before trying to merge them; the command intentionally refuses a conflicting rebind.

## Quality / safety boundary

- The Gold catalogue is an **inventory**, not a certificate that every field is fit for agent consumption.
- Unmapped fields can eventually be used through **approved unambiguous business metadata**; missing ontology mappings do not by themselves block approved local metadata.
- Exact IRI existence is **not** semantic approval. We do not auto-approve any FIBO mapping or data access.
- Physical joins are distinct governed metadata. **No existing PostgreSQL parent-key or Fluree ontology property is silently approved as a join.**
- Stage 1 transformation, baseline v4.5.1 and independent £679.35M benchmark are untouched by these scripts.
- The stable registry is a foundation for Stages 4–6. **No dynamic agent, governed measure compiler or policy enforcement is claimed in this release.**

## Validation performed here

33 focused offline tests passed (Stage 1 and Stage 2). The build environment lacked real `psycopg`, `streamlit` and `google-genai` libraries and had no access to the user's Mac, PostgreSQL or Fluree. An isolated import-only `psycopg` test stub was used to run the offline tests; **that stub is not distributed**. Real DB schema sync, UI runtime and Fluree lookup must be checked on your Mac. The wider historical agent suite was **not** executable here due to missing `google-genai`.
