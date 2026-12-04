# Blockers

| ID | Severity | State | Blocker | Evidence reviewed | Closure criteria |
|---|---|---|---|---|---|
| BL-01 | CRITICAL | OPEN | Uncommitted project changes undermine reproducible baseline | git status --short --branch; git diff --stat | Review intended changes and bind refreshed evidence to a clean identified revision. |
| BL-02 | CRITICAL | OPEN | Independent LLM scope conflicts with hybrid JABRIX product behavior | README.md; nourai/web_search.py; ui/index.html | Document scope boundary and verify a provider-free local model path. |
| BL-03 | CRITICAL | OPEN | Current corpus readiness is not re-certified | reports/final_audit/stage_b_corpus_verification.md; reports/phase10/FINAL_REPORT.md | Reconcile hashes, licenses, provenance, quality, splits, and language gates. |
| BL-04 | CRITICAL | OPEN | Language generation quality remains unproven | reports/final_audit/final_audit_summary.md | Obtain held-out human-reviewed multilingual generation evidence. |
| BL-05 | HIGH | OPEN | Production readiness explicitly not established | reports/FINAL_SECURITY_AUDIT.md | Close deployment/security findings with external evidence. |
| BL-06 | HIGH | OPEN | Release/version/checkpoint evidence is inconsistent | pyproject.toml; README.md; releases/active_release.json; reports/final_audit/stage_d_training_verification.md | Identify canonical version and verify active checkpoint hash/config. |

Evidence paths/commands are relative to the repository root. Closure requires dated verification.
