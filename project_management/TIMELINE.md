# Timeline and critical path

No calendar dates are committed. Task estimates are low-confidence ranges (1–4 person-hours per evidence task), not a delivery forecast. Hardware, legal review, and quality outcomes dominate uncertainty.

| Segment | Range | Confidence | Dependency |
|---|---:|---|---|
| Stage A baseline/scope | 1–3 working days | Low | Dirty tree and conflicting reports |
| Stage B data certification | 2–10+ working days | Low | Legal and corpus review |
| C–F small-model quality | 1–6+ weeks | Very low | B accepted; CPU/human review |
| G–J local app/production | 2–8+ weeks | Very low | F accepted; scope/deployment |
| K–L scaling/general purpose | Months to years; unbounded | Very low | New compute/budget/research |

A small checkpoint already exists; time to a quality-accepted small model is unknown. Dependency bars show sequence only, not dates.

```mermaid
gantt
    title Relative gate sequence only
    dateFormat X
    axisFormat %s
    section Roadmap
    A :a, 0, 1
    B :b, after a, 1
    C-D :cd, after b, 1
    E-F :ef, after cd, 1
    G-J :gj, after ef, 1
    K-L :kl, after gj, 1
```
