# Stage I — User Applications

**Status:** `PARTIALLY_COMPLETE`  
Assess web/desktop/mobile clients, history, settings, and offline operation.

## Entry criteria

- Prior stage exit gate accepted in the status database.
- Scope and evidence identified; stage entry is not inferred from sequence.

## Tasks

| ID | Phase / subphase | Task | Status | Priority | Dependencies | Verification cue |
|---|---|---|---|---|---|---|
| I-01 | I.P1 / I.P1.S1 | Current application inventory | `PARTIALLY_COMPLETE` | P1 | H-04 | UI and repository inventory |
| I-02 | I.P2 / I.P2.S1 | Offline operation evidence | `NEEDS_REVIEW` | P0 | H-04 | provider-free local end-to-end run |
| I-03 | I.P2 / I.P2.S2 | Conversation and model controls | `NEEDS_REVIEW` | P2 | H-04 | current UI |
| I-04 | I.P3 / I.P3.S1 | Client platform acceptance | `NOT_STARTED` | P2 | H-04 | Windows/Android requirements |

## Stage gate

**Acceptance criteria:** all required P0/P1 criteria have current evidence; limitations are explicit.

**Automated tests:** identify existing tests and side effects; record exact command, commit, and result before relying on them. This baseline did not run tests.

**Manual verification:** independently inspect evidence and current source/artifact hashes.

**Evidence:** link dated records in `PROJECT_STATUS.json` and `EVIDENCE_INDEX.md.

**Exit:** required tasks accepted; blocking findings closed or formally accepted; evidence reproducible.

**Approval status:** `NOT APPROVED`. A report or passing test alone does not close this stage.
