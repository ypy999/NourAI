# Stage J — Security & Production Readiness

**Status:** `BLOCKED`  
Verify security, deployment, privacy, recovery, and production evidence.

## Entry criteria

- Prior stage exit gate accepted in the status database.
- Scope and evidence identified; stage entry is not inferred from sequence.

## Tasks

| ID | Phase / subphase | Task | Status | Priority | Dependencies | Verification cue |
|---|---|---|---|---|---|---|
| J-01 | J.P1 / J.P1.S1 | Security finding status | `COMPLETE_WITH_LIMITATIONS` | P0 | I-04 | final security audit |
| J-02 | J.P2 / J.P2.S1 | Deployment configuration | `BLOCKED` | P0 | I-04 | Render, storage, SMTP, CSP |
| J-03 | J.P2 / J.P2.S2 | External production verification | `NOT_STARTED` | P0 | I-04 | deployed browser and recovery evidence |
| J-04 | J.P3 / J.P3.S1 | Production exit gate | `BLOCKED` | P0 | I-04 | final security audit |

## Stage gate

**Acceptance criteria:** all required P0/P1 criteria have current evidence; limitations are explicit.

**Automated tests:** identify existing tests and side effects; record exact command, commit, and result before relying on them. This baseline did not run tests.

**Manual verification:** independently inspect evidence and current source/artifact hashes.

**Evidence:** link dated records in `PROJECT_STATUS.json` and `EVIDENCE_INDEX.md.

**Exit:** required tasks accepted; blocking findings closed or formally accepted; evidence reproducible.

**Approval status:** `NOT APPROVED`. A report or passing test alone does not close this stage.
