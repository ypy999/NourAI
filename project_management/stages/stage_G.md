# Stage G — Inference & Conversation Engine

**Status:** `PARTIALLY_COMPLETE`  
Verify local generation, sampling, context, memory, and streaming.

## Entry criteria

- Prior stage exit gate accepted in the status database.
- Scope and evidence identified; stage entry is not inferred from sequence.

## Tasks

| ID | Phase / subphase | Task | Status | Priority | Dependencies | Verification cue |
|---|---|---|---|---|---|---|
| G-01 | G.P1 / G.P1.S1 | Inference implementation | `PARTIALLY_COMPLETE` | P1 | F-04 | inference engine |
| G-02 | G.P2 / G.P2.S1 | Checkpoint compatibility | `NEEDS_REVIEW` | P0 | F-04 | active release and checkpoint |
| G-03 | G.P2 / G.P2.S2 | Conversation and memory boundaries | `PARTIALLY_COMPLETE` | P1 | F-04 | RAG and backend |
| G-04 | G.P3 / G.P3.S1 | Inference quality boundary | `COMPLETE_WITH_LIMITATIONS` | P1 | F-04 | independent audit |

## Stage gate

**Acceptance criteria:** all required P0/P1 criteria have current evidence; limitations are explicit.

**Automated tests:** identify existing tests and side effects; record exact command, commit, and result before relying on them. This baseline did not run tests.

**Manual verification:** independently inspect evidence and current source/artifact hashes.

**Evidence:** link dated records in `PROJECT_STATUS.json` and `EVIDENCE_INDEX.md.

**Exit:** required tasks accepted; blocking findings closed or formally accepted; evidence reproducible.

**Approval status:** `NOT APPROVED`. A report or passing test alone does not close this stage.
