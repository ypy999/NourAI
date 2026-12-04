# Stage K — Model Scaling & Advanced Training

**Status:** `BLOCKED`  
Scale data and model only against measured compute and budget.

## Entry criteria

- Prior stage exit gate accepted in the status database.
- Scope and evidence identified; stage entry is not inferred from sequence.

## Tasks

| ID | Phase / subphase | Task | Status | Priority | Dependencies | Verification cue |
|---|---|---|---|---|---|---|
| K-01 | K.P1 / K.P1.S1 | Scaling assumptions | `NOT_STARTED` | P2 | J-04 | target design |
| K-02 | K.P2 / K.P2.S1 | Resource feasibility | `NEEDS_REVIEW` | P1 | J-04 | historical hardware snapshot |
| K-03 | K.P2 / K.P2.S2 | Scaling experiments | `BLOCKED` | P1 | J-04 | B and F gates |
| K-04 | K.P3 / K.P3.S1 | Distributed training research | `NOT_STARTED` | P3 | J-04 | hardware and budget |

## Stage gate

**Acceptance criteria:** all required P0/P1 criteria have current evidence; limitations are explicit.

**Automated tests:** identify existing tests and side effects; record exact command, commit, and result before relying on them. This baseline did not run tests.

**Manual verification:** independently inspect evidence and current source/artifact hashes.

**Evidence:** link dated records in `PROJECT_STATUS.json` and `EVIDENCE_INDEX.md.

**Exit:** required tasks accepted; blocking findings closed or formally accepted; evidence reproducible.

**Approval status:** `NOT APPROVED`. A report or passing test alone does not close this stage.
