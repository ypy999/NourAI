# NourAI project management system

Evidence-led management record for NourAI — Independent Large Language Model Project. The repository also contains JABRIX AI hybrid product paths; their external-provider routes and release ambiguity are tracked as risks. The independent model must not rely on external AI APIs as its core. General-purpose capability is a research goal, not guaranteed.

## Start here

1. PROJECT_DASHBOARD.md — current position, progress, blockers, and next actions.
2. PROJECT_STATUS.json — machine-readable phases, tasks, evidence, dependencies, estimates, and dates.
3. MASTER_ROADMAP.md and stages/ — scope and stage gates.
4. EVIDENCE_INDEX.md — historical evidence and its limitations.
5. KANBAN.md — task board.

VERIFIED_COMPLETE requires current evidence, satisfied criteria, verification method, reviewer, and date. COMPLETE_WITH_LIMITATIONS and NEEDS_REVIEW do not pass a gate. Tests do not prove language quality.

## Record a verified task

After human evidence review, use the controlled updater. Evidence paths are relative to D:\NourAI:

```powershell
D:\NourAI\.venv\Scripts\python.exe D:\NourAI\project_management\scripts\refresh_status.py --task A-01 --status VERIFIED_COMPLETE --evidence project_management/reports/FORENSIC_BASELINE_2026-11-24.md --reviewer "Reviewer name" --acceptance-met
```

The updater checks evidence paths and prerequisite tasks, stores evidence/reviewer/date, appends a history event, recalculates progress, updates the dashboard/Kanban, and writes a dated snapshot. It never sets a stage to complete. Stage approval remains a separate manual gate.

## Check or refresh derived records

```powershell
D:\NourAI\.venv\Scripts\python.exe D:\NourAI\project_management\scripts\refresh_status.py --check
D:\NourAI\.venv\Scripts\python.exe D:\NourAI\project_management\scripts\refresh_status.py --refresh
```

CHECK is read-only. REFRESH recalculates derived counts and reports from human-maintained task statuses; it does not infer task truth or close stages. Direct JSON edits must include evidence/reviewer/date for verified tasks. Review diffs after updates.

Hardware data is a historical snapshot dated 2026-11-11. No training, CUDA, data generation, dependency install, or tests were run for this baseline.
