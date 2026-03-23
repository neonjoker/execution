# execution Development Guidelines

Auto-generated from all feature plans. Last updated: 2026-03-23

## Active Technologies

- Python 3.x (matching `../optimal_execution/.venv/`); Node.js 20+ for frontend build + FastAPI, uvicorn, pydantic, aiosqlite (backend); Vite, React 18, TypeScript (frontend) (001-runtime-monitor-dashboard)

## Project Structure

```text
execution/
├── twap_strategy.py       # Baseline TWAP strategy (v1.0)
├── run_backtest.py        # Multi-date parallel runner
├── eval.py                # Performance evaluation
├── generate_parent_orders.py
├── config/strategy.yaml   # Version + strategy params
├── results/{version}/     # Versioned backtest outputs (never overwrite)
├── monitor/               # Monitoring backend (FastAPI + SQLite)
├── monitor-ui/            # Dashboard frontend (Vite + React + TypeScript)
└── specs/                 # Feature specs and plans
```

## Commands

```bash
# Activate venv (always required for strategy + monitor backend)
D:/GTHT/optimal_execution/.venv/Scripts/activate

# Run strategy
python twap_strategy.py --date 20251219

# Run multi-date backtest
python run_backtest.py --workers 4

# Install monitor backend dependencies (one-time)
pip install -r requirements-monitor.txt

# Build frontend (one-time, Node.js 20+ required)
cd monitor-ui && npm install && npm run build && cd ..

# Start monitor server (port 8765, http://localhost:8765)
python -m monitor.server

# Run strategy with monitoring enabled
set MONITOR_SERVER_URL=http://localhost:8765
python twap_strategy.py --date 20251219

# Run multi-date backtest with monitoring
set MONITOR_SERVER_URL=http://localhost:8765
python run_backtest.py --workers 4

# Frontend dev server (proxies /api/ and /ws to localhost:8765)
cd monitor-ui && npm run dev
```

## Code Style

Python 3.x (matching `../optimal_execution/.venv/`); Node.js 20+ for frontend build: Follow standard conventions

## Recent Changes

- 001-runtime-monitor-dashboard: Added Python 3.x (matching `../optimal_execution/.venv/`); Node.js 20+ for frontend build + FastAPI, uvicorn, pydantic, aiosqlite (backend); Vite, React 18, TypeScript (frontend)

<!-- MANUAL ADDITIONS START -->
<!-- MANUAL ADDITIONS END -->
