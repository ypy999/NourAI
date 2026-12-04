# Stage C — Small LLM Architecture

**Status:** `NEEDS_REVIEW`  
Verify tokenizer, Transformer, configuration, model factory, and parameter counts.

## Entry criteria

- Prior stage exit gate accepted in the status database.
- Scope and evidence identified; stage entry is not inferred from sequence.

## Tasks

| ID | Phase / subphase | Task | Status | Priority | Dependencies | Verification cue |
|---|---|---|---|---|---|---|
| C-01 | C.P1 / C.P1.S1 | ByteTokenizer behavior | `VERIFIED_COMPLETE` | P1 | B-04 | tokenizer and Stage C evidence |
| C-02 | C.P2 / C.P2.S1 | Transformer and presets | `VERIFIED_COMPLETE` | P1 | B-04 | model source and architecture evidence |
| C-03 | C.P2 / C.P2.S2 | Architecture test evidence | `NEEDS_REVIEW` | P1 | B-04 | architecture tests and current tree |
| C-04 | C.P3 / C.P3.S1 | Architecture acceptance limits | `VERIFIED_COMPLETE` | P1 | B-04 | independent audit |

## Stage gate

**Acceptance criteria:** all required P0/P1 criteria have current evidence; limitations are explicit.

**Automated tests:** identify existing tests and side effects; record exact command, commit, and result before relying on them. This baseline did not run tests.

**Manual verification:** independently inspect evidence and current source/artifact hashes.

**Evidence:** link dated records in `PROJECT_STATUS.json` and `EVIDENCE_INDEX.md.

**Exit:** required tasks accepted; blocking findings closed or formally accepted; evidence reproducible.

**Approval status:** `NOT APPROVED`. A report or passing test alone does not close this stage.
