# Third-party notices

## Financial Industry Business Ontology (FIBO)

BankLab includes reference ontology files and selective extracts derived from FIBO, published by the Enterprise Data Management Council and its contributors.

- Upstream repository: https://github.com/edmcouncil/fibo
- Ontology site: https://spec.edmcouncil.org/fibo/
- Retained licence and copyright notice: [`reference/fibo_source/LICENSE`](reference/fibo_source/LICENSE) (MIT; copyright © 2020 Enterprise Data Management Council, as stated in the bundled licence).
- Relevant assets include `reference/fibo_source/`, the pinned source files and selective FIBO JSON-LD under `reference/stage4_fluree/`, and FIBO-derived bridge/slice material under `ontology/`. The Stage 4 manifest records the selected release, modules and source hashes. Local BankLab mappings and annotations are not official FIBO assertions.

The upstream copyright and permission notice applies to the incorporated FIBO material, including substantial excerpts; it is preserved in the linked licence. No endorsement by the upstream project is implied.

## Dependencies and external services

PostgreSQL, Fluree, Streamlit and the Python dependencies retain their respective upstream licences. The Gemini API is an external service subject to its own terms. Dependency requirements identify packages used by BankLab; the repository does not grant rights to those third-party services or software.

These notices document the identifiable bundled material; they are not an independent legal audit of every upstream dependency.
