# Stage F — Evaluation & Quality

**Status:** `BLOCKED`  
Measure held-out metrics and multilingual language quality independently.

## Entry criteria

- Prior stage exit gate accepted in the status database.
- Scope and evidence identified; stage entry is not inferred from sequence.

## Tasks

| ID | Phase / subphase | Task | Status | Priority | Dependencies | Verification cue |
|---|---|---|---|---|---|---|
| F-01 | F.P1 / F.P1.S1 | Metric artifact audit | `NEEDS_REVIEW` | P0 | E-04 | evaluation reports and checkpoint hashes |
| F-02 | F.P2 / F.P2.S1 | Human multilingual generation quality | `BLOCKED` | P0 | E-04 | independent audit reports degenerate output |
| F-03 | F.P2 / F.P2.S2 | Leakage and memorization | `NEEDS_REVIEW` | P0 | E-04 | leakage tests and splits |
| F-04 | F.P3 / F.P3.S1 | Model release acceptance | `NOT_STARTED` | P1 | E-04 | held-out evaluation protocol |

## Stage gate

**Acceptance criteria:** all required P0/P1 criteria have current evidence; limitations are explicit.

**Automated tests:** identify existing tests and side effects; record exact command, commit, and result before relying on them. This baseline did not run tests.

**Manual verification:** independently inspect evidence and current source/artifact hashes.

**Evidence:** link dated records in `PROJECT_STATUS.json` and `EVIDENCE_INDEX.md.

**Exit:** required tasks accepted; blocking findings closed or formally accepted; evidence reproducible.

**Approval status:** `NOT APPROVED`. A report or passing test alone does not close this stage.
