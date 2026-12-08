# BankLab — Governed AI data consumption for financial services

**A personal, AI-assisted research and learning project exploring how business semantics, metadata and governance controls can enable reliable AI-driven consumption of financial data.**

BankLab is a local proof of concept using synthetic corporate-lending data. It demonstrates a practical architecture in which an AI agent interprets a business question, discovers registered semantic metadata, and uses a controlled execution layer to obtain traceable financial results. It is not a production application or an employer-sponsored product.

## Why BankLab?

Enterprise AI needs more than access to data. It also needs consistent business meaning, reliable dataset relationships, approved calculations and evidence that the resulting answer respects the requested scope. BankLab explores how these components can work together without allowing an LLM to independently generate and execute unrestricted financial SQL.

## Architecture

```mermaid
flowchart TD
    U[Business question] --> A[Gemini intent routing]
    A --> P[Python discovery and orchestration]
    P <--> F[Fluree v4: local ontology, governed measures and field mappings]
    P <--> M[Registered relationship metadata and measure contracts]
    P <--> G[Legacy Fluree: observed counterparty relationships]
    P --> V[Python governance and validation gateway]
    V --> S[PostgreSQL Silver and Gold: controlled reads]
    S --> R[Deterministic calculation and evidence]
```

The graph toggle changes the observed group-relationship lookup; Fluree v4 semantic discovery remains part of the governed workflow. Physical join declarations are registered metadata, not automatically inferred from FIBO. The AI model routes requests; Python performs bounded discovery, plan construction, independent validation and controlled execution. This release does not claim arbitrary dataset discovery or autonomous multi-hop planning.

## Capabilities

| Area | Demonstrated capability |
| --- | --- |
| Medallion architecture | PostgreSQL Bronze, Silver and Gold with data-quality evidence |
| Metadata and semantics | Physical metadata, local ontology IRIs and selective FIBO mappings |
| Governed measures | Registered committed, drawn and undrawn exposure, facility count and average facility margin |
| Knowledge graph | Fluree ontology and measure discovery; observed counterparty hierarchy traversal |
| Data products | Defined scope, quality and contract metadata |
| Governed agent | Natural-language routing, constrained discovery, deterministic calculation and decision evidence |

**Technology:** Python, Streamlit, PostgreSQL, Fluree, Gemini API, RDF/OWL and selective FIBO reference assets.

## Example demonstration

> What is the total committed exposure in GBP to Williams and Sons Group PLC, including its subsidiaries, as of 30 September 2026?

The recovered local demonstration returned **£679,350,000.00** against synthetic records. The observed hierarchy is not evidence of legal ownership or effective-dated control. An unsupported 31 October 2026 reporting date was also rejected. These are representative smoke tests, not an exhaustive test of all possible questions.

## Running the prototype

**Release:** frozen v0.8.2-era demonstration baseline (recovered pre-v0.8.3 source). The application has not been redesigned for publication. The repository contains application code and reference assets, not a hosted service or a complete synthetic database deployment.

The full application requires existing compatible synthetic PostgreSQL data and metadata, a legacy Fluree graph, a persistent Fluree v4 ledger and your own Gemini credentials. The supplied launcher reuses configured services; it does not provision those services or populate PostgreSQL. The repository is useful for code and architecture exploration even without that infrastructure.

On an existing configured BankLab Mac, use [the local runbook](LOCAL_MAC_RUNBOOK.md) and:

```bash
./start_banklab_mac.sh --enable-demo-execution
```

Browse at <http://127.0.0.1:8505>. Without the flag, the launcher leaves sandbox execution disabled. For other environments, inspect the requirements files and `.env.example`; never commit actual credentials. Run `app_redesign.py` for the six-tab presentation interface. The configured model can be overridden using `BANKLAB_GEMINI_MODEL`; model availability and behaviour may change.

## Explore the code

| Path | Purpose |
| --- | --- |
| `app_redesign.py` | Six-tab Streamlit demonstration |
| `banklab_poc/` | Agent, discovery, governance and execution modules |
| `reference/stage3_governed_measures.json` | Governed measure definitions |
| `reference/stage4_fluree/` | Synthetic JSON-LD graph assets and manifest |
| `reference/stage7_semantic_relationship_catalogue.json` | Registered physical joins and semantic relationship mappings |
| `ontology/`, `reference/fibo_source/` | Local semantic bridge and third-party FIBO reference material |
| `tests/` | Offline tests and source-level regression checks |
| `app_poc.py`, `pages/` and older READMEs | Historical development material, not the current demo entry point |

See [release freeze](RELEASE_FREEZE.md), [verification notes](VERIFICATION_NOTES.md) and [public-release review](PUBLIC_RELEASE_REVIEW.md) for provenance and limitations.

## Limitations and responsible use

- Synthetic data only. Historical classification, SLA and certification labels are illustrative, not evidence of actual regulatory compliance, service guarantees or institutional certification.
- This prototype uses a selective FIBO subset and local semantic mappings; full FIBO import closure and legal equivalences have not been verified.
- The repository is not a production-ready platform or a complete standalone deployment. Representative local tests and offline tests do not establish exhaustive correctness or security.
- Financial execution is a local, explicitly enabled, read-only sandbox for the synthetic demonstration. Do not use it with real financial data without independent architecture, security, policy and control reviews.

## Author and contact

**Raghav CS** — data strategy and governance leader based in London, exploring AI data enablement, semantic architecture, knowledge graphs and governed AI consumption.

BankLab was developed as a personal, AI-assisted learning project. I welcome professional discussions and feedback on the architecture and lessons learned. For contact details, see my [GitHub profile](https://github.com/Raghav91943).

The project does not represent the views, systems or technology of any employer.

## Copyright and third-party material

© 2026 Raghav CS, for original material to which the author holds rights. No additional licence for commercial use, modification or redistribution of original BankLab material is granted by this repository. Applicable GitHub terms and statutory rights are unaffected. Third-party material retains its own licences; see [third-party notices](THIRD_PARTY_NOTICES.md), including the MIT licence for FIBO.
