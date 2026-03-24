# execution Development Guidelines

Auto-generated from all feature plans. Last updated: 2026-03-24

## Active Technologies
- Python 3.x (matching `../optimal_execution/.venv/`), Node.js 20+ for frontend + FastAPI, uvicorn, pydantic, aiosqlite (backend); React 18, TypeScript, Vite, react-plotly.js (frontend) (002-child-order-analysis)
- SQLite (`monitor/monitor.db`) for run/task metadata; YAML result files (`results/{version}/results_{date}.yaml`) for backtest outputs (002-child-order-analysis)
- Python 3.x (matching `../optimal_execution/.venv/`) + XGBoost, pandas, numpy, joblib, PyYAML (003-adaptive-twap-v1)
- Parquet files for training datasets; joblib model files (`models/*.pkl`); jsonl decision logs (003-adaptive-twap-v1)
- Python 3.x (matching `../optimal_execution/.venv/`) + XGBoost, pandas, numpy, joblib, PyYAML — all present in the venv; `hdb` module available via `optimal_execution/.venv/` (003-adaptive-twap-v1)
- Parquet for training datasets; joblib `.pkl` for model files; jsonl for decision logs; YAML for config snapshots (003-adaptive-twap-v1)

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

# ── Adaptive TWAP v1 (003-adaptive-twap-v1) ──────────────────────────────────

# Install adaptive dependencies (one-time)
pip install xgboost joblib

# Build fill training dataset (requires HDB access)
python training/build_fill_dataset.py --date 20251219

# Build drift training dataset (requires HDB access)
python training/build_drift_dataset.py --date 20251219

# Train fill model
python training/train_fill_model.py --dataset-glob "training/datasets/fill_dataset_*.parquet" --output models/fill_model_v1.1.pkl

# Train drift model
python training/train_drift_model.py --dataset-glob "training/datasets/drift_dataset_*.parquet" --output models/drift_model_v1.1.pkl

# Enable adaptive mode: set adaptive.enabled: true + version: v1.1 in config/strategy.yaml
# Then run adaptive backtest
python run_backtest.py --workers 4

# Validate decision log after adaptive backtest
python training/validate_decision_log.py --date 20251219
```

## Code Style

Python 3.x (matching `../optimal_execution/.venv/`); Node.js 20+ for frontend build: Follow standard conventions

## Recent Changes
- 003-adaptive-twap-v1: Added Python 3.x (matching `../optimal_execution/.venv/`) + XGBoost, pandas, numpy, joblib, PyYAML — all present in the venv; `hdb` module available via `optimal_execution/.venv/`
- 003-adaptive-twap-v1: Added Python 3.x + XGBoost, pandas, numpy, joblib — adaptive Fill/Drift models for TWAP action scoring
- 002-child-order-analysis: Added Python 3.x (matching `../optimal_execution/.venv/`), Node.js 20+ for frontend + FastAPI, uvicorn, pydantic, aiosqlite (backend); React 18, TypeScript, Vite, react-plotly.js (frontend)


<!-- MANUAL ADDITIONS START -->

## 回测监控规则

### 编写回测代码/脚本

任何新增或修改的回测脚本，必须支持通过 `MONITOR_SERVER_URL` 环境变量接入监控服务：
- 使用 `monitor.client.MonitorClient` 上报事件（`task_started`、`heartbeat`、`task_completed`/`task_failed`）
- 若 `MONITOR_SERVER_URL` 未设置，静默跳过，不影响回测本身
- 参考实现：`twap_strategy.py`（策略侧）、`run_backtest.py`（runner 侧）

### 执行回测前

在启动任何回测之前，必须先检查监控服务是否正在运行：

```bash
curl -s http://localhost:8765/health
```

- 若返回 `{"status": "ok"}`，说明监控服务已启动，**必须以接入监控的方式运行回测**：
  ```bash
  set MONITOR_SERVER_URL=http://localhost:8765
  python run_backtest.py --workers 4
  # 或
  python twap_strategy.py --date 20251219
  ```
- 若无响应或连接拒绝，说明监控服务未启动，可直接运行回测（不带 `MONITOR_SERVER_URL`），但应告知用户当前未接入监控。

<!-- MANUAL ADDITIONS END -->
