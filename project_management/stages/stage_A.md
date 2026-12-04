# Stage A — Project Audit & Architecture Assessment

**Status:** `NEEDS_REVIEW`  
Refresh a read-only forensic baseline and reconcile historical claims.

## Entry criteria

- Prior stage exit gate accepted in the status database.
- Scope and evidence identified; stage entry is not inferred from sequence.

## Tasks

| ID | Phase / subphase | Task | Status | Priority | Dependencies | Verification cue |
|---|---|---|---|---|---|---|
| A-01 | A.P1 / A.P1.S1 | Repository and Git baseline | `VERIFIED_COMPLETE` | P0 | — | git status and log |
| A-02 | A.P2 / A.P2.S1 | Claims versus current evidence | `NEEDS_REVIEW` | P0 | A-01 | stage reports and current source |
| A-03 | A.P2 / A.P2.S2 | Architecture and scope decision | `BLOCKED` | P0 | A-02 | README, API, provider routes |
| A-04 | A.P3 / A.P3.S1 | Audit acceptance and technical debt | `NOT_STARTED` | P1 | A-03 | current audit checklist |

## Stage gate

**Acceptance criteria:** all required P0/P1 criteria have current evidence; limitations are explicit.

**Automated tests:** identify existing tests and side effects; record exact command, commit, and result before relying on them. This baseline did not run tests.

**Manual verification:** independently inspect evidence and current source/artifact hashes.

**Evidence:** link dated records in `PROJECT_STATUS.json` and `EVIDENCE_INDEX.md.

**Exit:** required tasks accepted; blocking findings closed or formally accepted; evidence reproducible.

**Approval status:** `NOT APPROVED`. A report or passing test alone does not close this stage.
