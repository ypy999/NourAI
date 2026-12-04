# Master roadmap

Goal: train an independent small language model from scratch and research gradual capability growth. External AI APIs are not the final model core. ChatGPT-level capability is a long-term research goal, not guaranteed.

| Stage | Name | Status |
|---|---|---|
| A | Project Audit & Architecture Assessment | NEEDS_REVIEW |
| B | Dataset Infrastructure & Readiness | NEEDS_REVIEW |
| C | Small LLM Architecture | COMPLETE_WITH_LIMITATIONS |
| D | Training Infrastructure | COMPLETE_WITH_LIMITATIONS |
| E | Small Model Pretraining | NEEDS_REVIEW |
| F | Evaluation & Quality | NEEDS_REVIEW |
| G | Inference & Conversation Engine | COMPLETE_WITH_LIMITATIONS |
| H | Backend & API | COMPLETE_WITH_LIMITATIONS |
| I | User Applications | PARTIALLY_COMPLETE |
| J | Security & Production Readiness | BLOCKED |
| K | Model Scaling & Advanced Training | NOT_STARTED |
| L | General-Purpose LLM | NOT_STARTED |

Dependency order A→B→C→D→E→F→G→H→I→J→K→L; downstream gates open only after prior acceptance. Stage A is a forensic refresh, not a claim that historical work does not exist. Training remains closed until Stage B passes. See stages/stage_*.md for criteria, tests, review and exits.

