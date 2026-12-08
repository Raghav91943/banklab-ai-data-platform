# Public-release review — v0.8.2 baseline

Prepared 7 December 2026. This is a publication-only revision, not a new application release.

## Scope

- README: public-facing architecture, examples, limitations, author and contact via GitHub profile; no invented LinkedIn URL.
- `reference/dataproduct.yaml`: fictional `.example` contact and synthetic classification; explanatory comments on illustrative SLA and attestations.
- `reference/metrics.yaml`: simulated committee label and explanatory comments. Formulas and all other structured metric values are unchanged.
- `CODE_REVIEW.md`, `LOCAL_MAC_RUNBOOK.md`, `RELEASE_FREEZE.md`: historical provenance, credential hygiene and publication context clarified.
- `THIRD_PARTY_NOTICES.md`: FIBO and external dependency attribution; bundled original FIBO licence unchanged.
- Original Python, SQL, JSON, JSON-LD, RDF, launchers and tests unchanged. `BASELINE_FILE_SHA256.json` records historical baseline hashes, not revised documentation hashes.

The prior private commit will remain in Git history if these changes are committed normally. Its old fictional contact and classification remain historical examples; the revised README and YAML explicitly identify the synthetic context. Do not rewrite history merely to remove illustrative labels. If actual secrets or private personal details are found, stop, rotate credentials as applicable, and resolve the history exposure before going public.

## Before changing visibility

1. Confirm ownership of original code and permission for external publication; synthetic data alone does not establish IP rights. Review third-party licensing and any employer obligations.
2. Ensure the private GitHub repository contains only the intended release and this revision. Review all branches, tags, releases, issues, pull requests, attachments, and actions/artifacts if present, not just the default branch. Check the live `.env` is not tracked.
3. From the local Git repository, `git fetch --all --tags` and inspect `git status --short`, `git log --all --oneline`, and `git branch -a`. Review `git log --all --format='%an <%ae>%n%cn <%ce>' | sort -u` privately; use a GitHub-provided noreply address for future commits if desired. Setting email privacy now does not automatically change existing commits.
4. Install a local secret scanner if needed (`brew install gitleaks`, for Macs with Homebrew). Scan reachable Git history with `gitleaks git --redact --log-opts="--all" .` and review any findings privately. Do not publish a report containing credentials. A clean scan is not proof of absence of all secrets.
5. Run a representative local smoke test after updating metadata. Confirm original group committed exposure and its evidence, and check the rejection of an unsupported date. The public update has not been live-tested against the author's services here.
6. Only after resolving findings and confirming rights, push the reviewed revision while private, confirm the remote contents, and change visibility via GitHub repository Settings → Danger Zone. Public code can be viewed, cloned and forked; later privacy changes cannot recall copies.

For professional contact, configure LinkedIn as a social link on the GitHub profile. No personal email needs to be displayed on the README.
