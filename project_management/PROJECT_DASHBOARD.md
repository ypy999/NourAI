# NourAI — Project dashboard

> **YOU ARE HERE** · Stage **A** / Phase **A.P2 — Technical verification and reconciliation** / Task **A-02 — Claims versus current evidence** (`NEEDS_REVIEW`)
>
> Last verified update: **2026-11-24** · Overall status: **NEEDS_REVIEW** · **10.4% strictly verified**

## At a glance

| Field | Evidence-led value |
|---|---|
| Project | NourAI independent LLM; repository also contains JABRIX AI hybrid product |
| Goal | Train a small model from scratch, then research gradual capability growth |
| Versions | Package 1.2.0; active v1.2.0; docs JABRIX v3.x — relationship unresolved |
| Current stage/task | A / A-02 evidence reconciliation |
| Completed stages | None accepted under this refreshed baseline |
| Blocked stage | J production gate; downstream gates also depend on unresolved B/F |
| Task counts | 48 mapped; 5 verified; 3 limitation-only; 16 review; 7 partial; 7 blocked; 10 not started; 38 dependency gaps |
| Latest reported tests | 535 passed, 2 skipped in report dated Nov 23; not rerun on current dirty tree |

## Overall progress · strict acceptance only

5/48 verified · **10.4%** · ██░░░░░░░░░░░░░░░░░░

This roadmap task ratio is not model-quality progress. Limited, partial, and review-pending work does not count.

| Stage | Strict verified tasks | State |
|---|---:|---|
| A · Project Audit & Architecture Assessment | █░░░ 1/4 | `NEEDS_REVIEW` |
| B · Dataset Infrastructure & Readiness | ░░░░ 0/4 | `PARTIALLY_COMPLETE` |
| C · Small LLM Architecture | ███░ 3/4 | `NEEDS_REVIEW` |
| D · Training Infrastructure | █░░░ 1/4 | `NEEDS_REVIEW` |
| E · Small Model Pretraining | ░░░░ 0/4 | `NEEDS_REVIEW` |
| F · Evaluation & Quality | ░░░░ 0/4 | `BLOCKED` |
| G · Inference & Conversation Engine | ░░░░ 0/4 | `PARTIALLY_COMPLETE` |
| H · Backend & API | ░░░░ 0/4 | `BLOCKED` |
| I · User Applications | ░░░░ 0/4 | `PARTIALLY_COMPLETE` |
| J · Security & Production Readiness | ░░░░ 0/4 | `BLOCKED` |
| K · Model Scaling & Advanced Training | ░░░░ 0/4 | `BLOCKED` |
| L · General-Purpose LLM | ░░░░ 0/4 | `NOT_STARTED` |
## What is established

- Source contains a byte tokenizer, decoder-only Transformer, training/evaluation/inference, corpus tools, checkpoints, API, and UI. Historical reports record 0.843M, 4.871M, and 25.615M parameter presets.
- Historical v1.2 records claim balanced small splits and short CPU training; an independent audit also reports degenerate open-ended generations and conflicting data/training lineage. Treat the checkpoint as experimental, not a useful general language model.
- Latest security audit says **NOT PRODUCTION READY**.
- Git is dev/v3.7, four commits ahead, with 17 tracked modified files and untracked files. Current tests/security claims are not tied to a clean reviewed revision.

## Critical blockers

| ID | Blocker | Effect |
|---|---|---|
| BL-01 | Uncommitted project changes undermine reproducible baseline | 17 tracked files modified plus untracked files; branch is four commits ahead. Current audit/test claims may describe another tree. |
| BL-02 | Independent LLM scope conflicts with hybrid JABRIX product behavior | Repository contains external AI provider routing, conflicting with the independent-model principle. |
| BL-03 | Current corpus readiness is not re-certified | Older Phase 10 limitations conflict with later v1.2 corpus certification. |
| BL-04 | Language generation quality remains unproven | Historical final audit reports degenerate free generations despite favorable metrics. |

## Next actions

1. Reconcile working-tree changes with report/test revisions; identify active checkpoint hash and canonical version.
2. Define the independent-model boundary versus JABRIX hybrid paths.
3. Re-certify corpus manifests, provenance, licenses, quality, and splits; keep training closed until Stage B passes.
4. Establish held-out human-reviewed multilingual generation baseline; historical evidence says quality is inadequate.
5. Close production findings only if deployment is in scope.

## Resources and time to small model

Last hardware snapshot: i3-10110Y, 7.9 GB RAM, CPU-only/no CUDA, 33.27 GB free disk (Nov 11). Current headroom unknown. A 4.87M checkpoint exists; time to a quality-accepted small model is unknown because B and F gates are unresolved. Indicative small-track disk envelope: 20–100 GB. See RESOURCE_PLAN.md for RAM/VRAM/disk assumptions.

## Road to a general-purpose model

A→B→C→D→E→F→G→H→I→J→K→L, with every gate accepted in sequence. Early priority is provenance and measured language quality, then scaling. General-purpose capability may require substantially more data, compute, evaluation, and research than this machine supports; success and duration are not guaranteed. See TIMELINE.md, DEPENDENCIES.md, and MILESTONES.md; dates are not invented.

## Status key

- Green: VERIFIED_COMPLETE · Yellow: IN_PROGRESS · Red: BLOCKED · Gray: NOT_STARTED · Blue: NEEDS_REVIEW
- COMPLETE_WITH_LIMITATIONS and PARTIALLY_COMPLETE remain explicit and never count green.



Task Kanban: [KANBAN.md](KANBAN.md).
