# BankLab Stage 2 v0.3.4 — Gold Metadata ↔ Ontology IRI Mapping

**Purpose:** Give all 22 documented Gold columns explicit, reviewable synthetic semantic IRIs; retain candidate FIBO links separately; provide a self-explanatory Streamlit Tab 2B. This package is a cumulative Stage 1 + Stage 2 overlay, including earlier Streamlit and PostgreSQL syntax fixes.

## What has actually been mapped

Two existing Gold views from Stage 1:

- `gold.banklab_v2_credit_facilities`: 16 columns, each explicitly assigned a draft BankLab datatype-property IRI.
- `gold.banklab_v2_exposure_by_currency`: 6 columns, each explicitly assigned a draft BankLab datatype-property IRI.

Each Gold view also has a draft BankLab OWL class IRI. All 24 local IRIs have an explicit label, definition, mapping rationale and semantic tier (business, derived or technical). The existing 3 FIBO candidate links remain **PROPOSED/RELATED**, not equivalent or semantically approved. None of the local IRIs is yet loaded into Fluree.

Examples:

| Gold metadata | Local semantic IRI | Element |
|---|---|---|
| Credit facility record | `https://banklab.example/ontology/credit/CreditFacilityExposureSnapshot` | OWL Class |
| `commitment_amount` | `https://banklab.example/ontology/credit/hasContractualCommitmentAmount` | OWL Datatype Property |
| `drawn_amount` | `https://banklab.example/ontology/credit/hasDrawnPrincipalAmount` | OWL Datatype Property |
| `borrower_party_id` | `https://banklab.example/ontology/credit/hasBorrowerPartyIdentifier` | OWL Datatype Property |
| `facility_id` | `https://banklab.example/ontology/credit/hasFacilityIdentifier` | OWL Datatype Property |
| `total_commitment_gbp` (summary) | `https://banklab.example/ontology/credit/hasAggregatedCommitmentGBP` | OWL Datatype Property |

The candidate `FIBO .../hasMonetaryAmount` object-property relationship is **not** asserted equivalent to `commitment_amount`. An identifier does not establish a verified physical entity join. The `banklab.example` hostname is reserved for examples, not a public ontology service; for production use, adopt a controlled, dereferenceable organizational namespace.

## Install over an existing Stage 1 / Stage 2 BankLab

1. Stop the Streamlit redesign app (`Control+C`).
2. Download the ZIP, then run:

```bash
cd ~/bank-data-lab
unzip -o ~/Downloads/BankLab_Redesign_Stage2_v0_3_4_Gold_IRI.zip -d ~/bank-data-lab
cd banklab_poc_addon
source .venv/bin/activate
```

3. Preview the local ontology definitions (read-only, no PostgreSQL connection needed):

```bash
python -m banklab_poc.redesign_iri
```

4. **Register the new semantic IRIs in PostgreSQL's separate `meta` schema** (this does not modify Bronze, Silver, Gold data, or Fluree):

```bash
python -m banklab_poc.redesign_catalog --apply
```

You should see output including approximately:

```json
{
  "visible_gold_assets": 2,
  "visible_gold_fields": 22,
  "local_terms_proposed": 24,
  "fibo_candidates_proposed": 3,
  "missing_gold_field_assessments": 0
}
```

Counts can be larger if other Gold assets exist. `iris_registered` is the **number inserted on that run**, so it should be 27 on first registration of this new mapping table and 0 on repeat runs. The existing catalogue field IDs remain stable. Extra unassessed columns do **not** receive fabricated mappings.

5. Restart the redesigned UI:

```bash
streamlit run app_redesign.py --server.port 8504
```

Open http://localhost:8504 → **Tab 2 → 2B Metadata ↔ Ontology IRI Mapping**. It shows one row per Gold column, local IRIs and semantic tier, separate FIBO candidates, draft statuses and a detail inspector. FIBO terms can be checked read-only against Fluree from the inspector.

## Ontology export for Stage 3

The package includes `reference/banklab_gold_local_ontology.jsonld`. It contains 1 synthetic OWL ontology descriptor, 2 OWL class declarations and 22 OWL datatype-property declarations (with draft domain/meaning). To regenerate it without loading Fluree:

```bash
python -m banklab_poc.redesign_iri \
  --export-jsonld reference/banklab_gold_local_ontology.jsonld
```

**This export does not install, publish or load an ontology in Fluree.** We will integrate the local extension alongside the imported FIBO slice in Stage 3 and verify the actual graph there. It does not infer physical joins, validate business measures or grant agent query access.

## Safety and governance constraints

- Existing `meta.banklab_v2_fibo_mappings` remains for compatibility. The new `meta.banklab_v2_iri_mappings` holds local and FIBO candidate links in a source-tagged structure; the new view reads this register.
- All BankLab local IRI mappings are `DRAFT`. All seeded FIBO links remain `PROPOSED`. No auto-approval is implemented, even when a target FIBO IRI is found.
- The registry references **stable Gold asset/field catalogue IDs**, not hardcoded physical column strings in agent logic. Fields added later are discovered technically but left `NOT_ASSESSED` for semantic mapping until explicitly defined.
- The existing Williams Group £679.35M benchmark is not recalculated or changed by this update.
- Offline tests exercise schema coverage, no guessing, syntax, isolation and repeat registration. **Real Mac PostgreSQL/Fluree and Streamlit validation is still required.**

## Included files

- `banklab_poc_addon/banklab_poc/redesign_iri.py` — new semantic registration and JSON-LD export.
- `banklab_poc_addon/reference/redesign_semantic_iris.yaml` — 24 curated draft local definitions.
- `banklab_poc_addon/reference/banklab_gold_local_ontology.jsonld` — export for future Fluree import.
- `banklab_poc_addon/banklab_poc/redesign_catalog.py` — same-transaction registration into the new `meta` table.
- `banklab_poc_addon/banklab_poc/redesign_tab2.py` — updated self-explanatory Tab 2B.
- `banklab_poc_addon/tests/test_redesign_stage2_iri_v0_3_4.py` — new offline tests.
- Cumulative Stage 1 and Stage 2 supporting files and earlier regression tests.
