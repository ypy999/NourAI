# NourAI — Installation & Operations Guide

## 1. Environment Setup
```powershell
python -m pytest tests/
```

## 2. Starting the Production Server
Use `deployment.production.start_live_http_server` with `NourAIBackend` and `ProductionDatabase` (supports HTTP and TLS 1.3 HTTPS with bounded 4 MiB request limits).
Database backups are written atomically to `data/production/backups/` with SHA-256 verification sidecars.
