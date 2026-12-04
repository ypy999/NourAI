# Risks register

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Dirty tree invalidates revision-specific test claims | High | Critical | Identify revision and bind evidence |
| Hybrid provider routes conflict with independent scope | High | Critical | Define provider-free boundary |
| Corpus/legal/provenance unclear | Medium-high | Critical | Reconcile manifests and certify B |
| Poor free generation | High | High | Held-out human evaluation |
| Local compute/storage limited | High | High | Resource/budget gate |
| Production security incomplete | High | High | External verification |
| Version/checkpoint conflict | Medium | High | Verify canonical artifact |


## Risk matrix (likelihood × impact)

| Likelihood \ Impact | Critical | High | Medium |
|---|---|---|---|
| High | Dirty revision evidence; provider/scope conflict | Generation quality; production security | — |
| Medium | Corpus readiness | Version/checkpoint identity; local resource limits | — |
| Low | — | — | — |
