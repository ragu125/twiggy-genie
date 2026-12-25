# Twiggy Genie Evaluation Framework (`evals/`)

Reproducible evaluation suites against an isolated, freshly seeded SQLite database and real Streamable HTTP `/mcp` server. Production databases are never touched.

## Commands
```powershell
# Run Direct MCP (18), Adversarial/Guardrail (20), and Official 40 Intents (scripted baseline)
backend\.venv\Scripts\python.exe evals/run_evals.py --suite all --mode scripted

# Run Direct MCP evaluation only (official Python MCP SDK over real HTTP)
backend\.venv\Scripts\python.exe evals/run_evals.py --suite direct_mcp

# Run Adversarial & Prompt-Injection suite only (all 8 flagged restaurants + bypass checks)
backend\.venv\Scripts\python.exe evals/run_evals.py --suite adversarial

# Run a bounded, resumable Live Gemini sample (conserves API quota; never falls back to mocks)
backend\.venv\Scripts\python.exe evals/run_evals.py --suite official --mode live --ids 1,2,3,4,6,10 --max-requests 6 --resume

# Run real Chromium offline/reconnect verification (start backend with accelerated SIM_* intervals first)
backend\.venv\Scripts\python.exe evals/browser/playwright_offline_reconnect.py
```

Reports (`.json`, `.csv`, `.md`) are written under `evals/reports/` (ignored by Git).

Submission-safe sanitized evidence (excluding JWTs, API keys, invitation codes, confirmation IDs, and personal addresses) lives in `evals/submission/`:
- `evals/submission/EVALUATION_SUMMARY.md`
- `evals/submission/aggregate_metrics.json`

## Phase 10 Browser Verification
```powershell
backend\.venv\Scripts\python.exe evals/browser/playwright_phase10.py
```
Captures screenshots under `evals/browser/artifacts/screenshots_phase10/`.

**Live Gemini vs. Scripted Separation**: `--mode scripted` runs a deterministic planner purely to validate the end-to-end backend/MCP/guardrail pipeline across all 40 official intents. It is strictly separated from `--mode live` Gemini metrics.
