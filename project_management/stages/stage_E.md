# Stage E — Small Model Pretraining

**Status:** `NEEDS_REVIEW`  
Track readiness-gated pretraining and checkpoint lineage.

## Entry criteria

- Prior stage exit gate accepted in the status database.
- Scope and evidence identified; stage entry is not inferred from sequence.

## Tasks

| ID | Phase / subphase | Task | Status | Priority | Dependencies | Verification cue |
|---|---|---|---|---|---|---|
| E-01 | E.P1 / E.P1.S1 | Training run provenance | `NEEDS_REVIEW` | P1 | D-04 | event logs and checkpoints |
| E-02 | E.P2 / E.P2.S1 | Small-model run evidence | `NEEDS_REVIEW` | P0 | D-04 | v1.2 events and release metadata |
| E-03 | E.P2 / E.P2.S2 | Data gate compliance | `NEEDS_REVIEW` | P0 | D-04 | dataset manifests and run config |
| E-04 | E.P3 / E.P3.S1 | Pretraining acceptance limits | `COMPLETE_WITH_LIMITATIONS` | P1 | D-04 | independent audit |

## Stage gate

**Acceptance criteria:** all required P0/P1 criteria have current evidence; limitations are explicit.

**Automated tests:** identify existing tests and side effects; record exact command, commit, and result before relying on them. This baseline did not run tests.

**Manual verification:** independently inspect evidence and current source/artifact hashes.

**Evidence:** link dated records in `PROJECT_STATUS.json` and `EVIDENCE_INDEX.md.

**Exit:** required tasks accepted; blocking findings closed or formally accepted; evidence reproducible.

**Approval status:** `NOT APPROVED`. A report or passing test alone does not close this stage.


