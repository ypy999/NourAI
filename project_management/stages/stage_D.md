# Stage D — Training Infrastructure

**Status:** `NEEDS_REVIEW`  
Verify data loading, optimization, checkpoint continuity, reproducibility, and CPU limits.

## Entry criteria

- Prior stage exit gate accepted in the status database.
- Scope and evidence identified; stage entry is not inferred from sequence.

## Tasks

| ID | Phase / subphase | Task | Status | Priority | Dependencies | Verification cue |
|---|---|---|---|---|---|---|
| D-01 | D.P1 / D.P1.S1 | Training engine inventory | `PARTIALLY_COMPLETE` | P1 | C-04 | training and hardware docs |
| D-02 | D.P2 / D.P2.S1 | Checkpoint and resume evidence | `NEEDS_REVIEW` | P0 | C-04 | checkpoint manager and Stage D report |
| D-03 | D.P2 / D.P2.S2 | Reproducibility evidence | `NEEDS_REVIEW` | P1 | C-04 | Stage D report |
| D-04 | D.P3 / D.P3.S1 | Infrastructure acceptance | `VERIFIED_COMPLETE` | P1 | C-04 | hardware and training code |

## Stage gate

**Acceptance criteria:** all required P0/P1 criteria have current evidence; limitations are explicit.

**Automated tests:** identify existing tests and side effects; record exact command, commit, and result before relying on them. This baseline did not run tests.

**Manual verification:** independently inspect evidence and current source/artifact hashes.

**Evidence:** link dated records in `PROJECT_STATUS.json` and `EVIDENCE_INDEX.md.

**Exit:** required tasks accepted; blocking findings closed or formally accepted; evidence reproducible.

**Approval status:** `NOT APPROVED`. A report or passing test alone does not close this stage.
