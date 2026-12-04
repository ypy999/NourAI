# Stage H — Backend & API

**Status:** `BLOCKED`  
Verify backend routes, persistence, security, and independent-model boundaries.

## Entry criteria

- Prior stage exit gate accepted in the status database.
- Scope and evidence identified; stage entry is not inferred from sequence.

## Tasks

| ID | Phase / subphase | Task | Status | Priority | Dependencies | Verification cue |
|---|---|---|---|---|---|---|
| H-01 | H.P1 / H.P1.S1 | Backend implementation inventory | `PARTIALLY_COMPLETE` | P1 | G-04 | API backend and V4 platform |
| H-02 | H.P2 / H.P2.S1 | Local versus external routing | `NEEDS_REVIEW` | P0 | G-04 | web search, UI, API |
| H-03 | H.P2 / H.P2.S2 | API verification evidence | `NEEDS_REVIEW` | P0 | G-04 | security audit and dirty test tree |
| H-04 | H.P3 / H.P3.S1 | Independent-model policy compliance | `BLOCKED` | P0 | G-04 | external provider paths |

## Stage gate

**Acceptance criteria:** all required P0/P1 criteria have current evidence; limitations are explicit.

**Automated tests:** identify existing tests and side effects; record exact command, commit, and result before relying on them. This baseline did not run tests.

**Manual verification:** independently inspect evidence and current source/artifact hashes.

**Evidence:** link dated records in `PROJECT_STATUS.json` and `EVIDENCE_INDEX.md.

**Exit:** required tasks accepted; blocking findings closed or formally accepted; evidence reproducible.

**Approval status:** `NOT APPROVED`. A report or passing test alone does not close this stage.
