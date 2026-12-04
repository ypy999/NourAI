# Dependencies and critical path

```mermaid
flowchart LR
  A[A: Project Audit & Architecture Assessment] --> B
  B[B: Dataset Infrastructure & Readiness] --> C
  C[C: Small LLM Architecture] --> D
  D[D: Training Infrastructure] --> E
  E[E: Small Model Pretraining] --> F
  F[F: Evaluation & Quality] --> G
  G[G: Inference & Conversation Engine] --> H
  H[H: Backend & API] --> I
  I[I: User Applications] --> J
  J[J: Security & Production Readiness] --> K
  K[K: Model Scaling & Advanced Training] --> L
  L[L: General-Purpose LLM]
```

Critical path: A baseline/scope → B data certification → C/D foundations → E run → F quality → G–J local product/security → K scaling → L capability. Downstream gates do not open by sequence alone. Estimates are low-confidence.
