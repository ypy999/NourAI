# Resource plan (indicative)

Planning envelopes, not measured requirements. RAM, VRAM and disk are separate. Data packing, sequence length, precision, optimizer, checkpoint cadence and total tokens change requirements.

| Scale | Assumed parameters | RAM | VRAM | Disk working set | Compute |
|---|---:|---:|---:|---:|---|
| Small | 5M–50M | 8–32 GB; 8 GB restrictive | 4–12 GB if GPU | 20–100 GB | CPU experiments; practical runs may take days/weeks |
| Medium | 0.1B–1B | 32–128+ GB | 16–48+ GB | 100 GB–1 TB | Not practical on inspected laptop |
| Large | 1B–10B | 128–512+ GB aggregate | 80–320+ GB aggregate | 1–10+ TB | Multi-GPU required |
| General-purpose research | 10B+ capability-dependent | 512 GB+ aggregate | Hundreds GB+ | Multi-TB to PB | No credible estimate without design |

| Storage component | Small | Medium | Large | General-purpose |
|---|---:|---:|---:|---:|
| Raw corpus | 1–20 GB | 20–200 GB | 0.2–2 TB | 1–20+ TB |
| Processed corpus | 1–30 GB | 20–300 GB | 0.2–3 TB | 1–30+ TB |
| Tokenized corpus | 1–30 GB | 20–300 GB | 0.2–3 TB | 1–30+ TB |
| FP32 weights | 0.02–0.2 GB | 0.4–4 GB | 4–40 GB | 40 GB+ |
| Optimizer/gradients/temp | 0.05–0.8 GB | 1–16 GB | 8–160 GB | 80 GB+ |
| Checkpoints | 0.2–5 GB | 5–100 GB | 50–500 GB | 0.5 TB+ |
| Logs/backups | 2–20 GB | 10–100 GB | 50–500 GB | 0.5 TB+ |
| Total envelope | 20–100 GB | 100 GB–1 TB | 1–10+ TB | Multi-TB to PB |

Observed historical snapshot in HARDWARE_CAPABILITIES.md: Windows 10 Pro, i3-10110Y (2 physical/4 logical), 7.9 GB RAM, CPU-only PyTorch/no CUDA, 33.27 GB free D: (Nov 11). Current headroom unknown; remeasure before any approved training.
