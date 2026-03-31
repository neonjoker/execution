# execution Development Guidelines

Auto-generated from all feature plans. Last updated: 2026-03-30

## Active Technologies
- Python 3.x (matching `../optimal_execution/.venv/`), Node.js 20+ for frontend + FastAPI, uvicorn, pydantic, aiosqlite (backend); React 18, TypeScript, Vite, react-plotly.js (frontend) (002-child-order-analysis)
- SQLite (`monitor/monitor.db`) for run/task metadata; YAML result files (`results/{version}/results_{date}.yaml`) for backtest outputs (002-child-order-analysis)
- Python 3.x (matching `../optimal_execution/.venv/`) + XGBoost, pandas, numpy, joblib, PyYAML (003-adaptive-twap-v1)
- Parquet files for training datasets; joblib model files (`models/*.pkl`); jsonl decision logs (003-adaptive-twap-v1)
- Python 3.x (matching `../optimal_execution/.venv/`) + XGBoost, pandas, numpy, joblib, PyYAML — all present in the venv; `hdb` module available via `optimal_execution/.venv/` (003-adaptive-twap-v1)
- Parquet for training datasets; joblib `.pkl` for model files; jsonl for decision logs; YAML for config snapshots (003-adaptive-twap-v1)
- Python 3.x matching `../optimal_execution/.venv/` + XGBoost, pandas, numpy, joblib, PyYAML — all in venv; `hft_py` (HDB access), `hdb` module via venv (004-adaptive-twap-v12)
- Parquet for training datasets; `.pkl` (joblib) for model artifacts; JSONL for decision logs; YAML for config snapshots; SQLite for backtest engine (per-process isolation) (004-adaptive-twap-v12)
- Python 3.x (matching `../optimal_execution/.venv/`) + XGBoost, pandas, numpy, joblib, PyYAML — all present in venv; `hft_py` / `hdb` for HDB access (006-adaptive-twap-v14-repair)
- YAML config, Parquet child_orders, JSONL decision logs, joblib `.pkl` model files, SQLite for backtest engine (006-adaptive-twap-v14-repair)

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
# Multi-date parallel build (recommended)
python training/build_fill_dataset.py --dates 20251215,20251216,...,20251231 --workers 4

# Build drift training dataset (requires HDB access)
python training/build_drift_dataset.py --date 20251219
# Multi-date parallel build (recommended)
python training/build_drift_dataset.py --dates 20251215,20251216,...,20251231 --workers 4

# Train fill model
python training/train_fill_model.py --dataset-glob "training/datasets/fill_dataset_*.parquet" --output models/fill_model_v1.1.pkl

# Train drift model
python training/train_drift_model.py --dataset-glob "training/datasets/drift_dataset_*.parquet" --output models/drift_model_v1.1.pkl

# Enable adaptive mode: set adaptive.enabled: true + version: v1.1 in config/strategy.yaml
# Then run adaptive backtest
python run_backtest.py --workers 4

# Validate decision log after adaptive backtest
python training/validate_decision_log.py --date 20251219

# ── Adaptive TWAP v1.2 (004-adaptive-twap-v12 / Ledger) ─────────────────────

# Build v1.2 fill dataset (enhanced with StepOrder features)
python training/build_new_order_fill_v2.py --dates 20251215,20251216,...,20251231 --workers 4

# Build resting-order keep-value dataset
python training/build_resting_keep_dataset.py --dates 20251215,...,20251231 --workers 4

# Build toxicity/drift v2 dataset
python training/build_toxicity_dataset_v2.py --dates 20251215,...,20251231 --workers 4

# Train RestingOrderKeepModel
python training/train_resting_keep_model.py --dataset-glob "training/datasets/resting_keep_*.parquet" --output models/resting_keep_model_v1.2.pkl

# Train ToxicityModel
python training/train_toxicity_model.py --dataset-glob "training/datasets/toxicity_v2_*.parquet" --output models/toxicity_model_v1.2.pkl

# Retrain fill model on v1.2 features
python training/train_fill_model.py --dataset-glob "training/datasets/new_order_fill_v2_*.parquet" --output models/fill_model_v1.2.pkl

# Run v1.2 backtest (version: v1.2 in config/strategy.yaml)
python run_backtest.py --workers 4

# Validate v1.2 decision log (safety + behaviour report)
python training/validate_decision_log.py --date 20251219 --results-dir results/v1.2
```

## Code Style

Python 3.x (matching `../optimal_execution/.venv/`); Node.js 20+ for frontend build: Follow standard conventions

## Recent Changes
- 006-adaptive-twap-v14-repair: Added Python 3.x (matching `../optimal_execution/.venv/`) + XGBoost, pandas, numpy, joblib, PyYAML — all present in venv; `hft_py` / `hdb` for HDB access
- 004-adaptive-twap-v12: Implemented v1.2 Ledger — InventoryLedger + OrderStateMachine + SafetyChecks (execution/ package), unified action space (generate_unified), MarketEventBuilder, RestingOrderKeepModel, ToxicityModel, extended StateBuilder, v1.2 validate_decision_log with safety report
- 004-adaptive-twap-v12: Added Python 3.x matching `../optimal_execution/.venv/` + XGBoost, pandas, numpy, joblib, PyYAML — all in venv; `hft_py` (HDB access), `hdb` module via venv


<!-- MANUAL ADDITIONS START -->

## child_orders 生成流程

`child_orders_{date}.parquet` 是训练数据集的核心输入，由回测产生，**不是直接来自真实市场数据**。完整流程如下：

### 第一步：从 TCA 数据生成母单

```bash
python generate_parent_orders.py --date 20251219
# 输出：
#   config/parent_orders_{date}.yaml   — 母单列表（symbol/side/total_volume/start_time/end_time）
#   config/tca_benchmarks_{date}.yaml  — 机构真实 VWAP 基准（用于 eval.py）
```

- 数据来源：`D:/tca_data/tca_info_{date}.paquet` + `D:/tca_data/tca_{date}.paquet`
- 过滤条件：A股主板、order_qty ≥ 1000、duration ≥ 300s、real_completion ≥ 50%、HDB 行情可用
- 抽样模式：`--sample-mode legacy`（买卖平衡，每只股票最多 2 单，默认最多 2000 单）

### 第二步：运行基础 TWAP 回测

```bash
# 先检查监控服务（见"回测监控规则"）
set MONITOR_SERVER_URL=http://localhost:8765
python run_backtest.py --workers 4
```

- 每个日期启动独立子进程运行 `twap_strategy.py --date YYYYMMDD`
- 输出到 `results/{version}/`（由 `config/strategy.yaml` 的 `version` 字段决定）：
  - `results_{date}.yaml` — 聚合绩效指标
  - `decision_log_{date}.jsonl` — 逐笔决策日志
  - `child_orders_{date}.parquet` — 每笔子单记录（schema 见下）

### child_orders parquet schema

| 列名 | 类型 | 说明 |
|------|------|------|
| `cl_id` | int | 子单序号（当日唯一） |
| `parent_order_id` | str | 母单 ID（`{symbol}_{side}_{start_time}`） |
| `symbol` | str | 如 `SH.600000` |
| `side` | int | 1=买，2=卖 |
| `volume` | int | 委托量（股） |
| `price` | float | 委托价（元） |
| `submit_time` | datetime | 子单提交时刻 |
| `fill_status` | str | `filled` / `partial` / `rejected` / `cancelled` |
| `filled_volume` | int | 实际成交量 |
| `filled_turnover` | float | 成交金额（元） |

### 训练数据集对 child_orders 的依赖

- `build_new_order_fill_v2.py` — 读 `results/v1.1/child_orders_{date}.parquet`
- `build_resting_keep_dataset.py` — 同上
- `build_drift_dataset.py` / `build_toxicity_dataset_v2.py` — 读 `config/parent_orders_{date}.yaml`（不依赖 child_orders）

**因此：如需构建 fill/resting_keep 数据集，必须先完成对应版本的回测。**

---

## HDB 数据读取规范

**禁止使用** `hdb.read(...)` 或任何模块级函数——该 API 不存在，会导致 `AttributeError`。

### 正确用法（必须严格遵循）

```python
import os
import numpy as np
from hdb import DB

# DLL bootstrap（必须在 import hdb 之前）
_venv_dir = os.path.abspath(os.path.join(_BASE, '..', 'optimal_execution', '.venv'))
_dll_path = os.path.join(_venv_dir, 'Lib', 'site-packages', 'hft_py', 'hft_c_lib', 'lib', 'release')
if os.path.exists(_dll_path):
    os.add_dll_directory(_dll_path)

HDB_DIR = "D:/hdb_data"

db = DB(HDB_DIR)
hdb_file = db.open_file(f"marketdata/tick_{date_str}", mode="r")
try:
    task = hdb_file.open_read_task(symbols=[symbol], types=["SecurityTick"])
    items = task.read()
    task.close()
    if items is not None and len(items) > 0:
        data = hdb_file.data_types[items["type_id"][0]].items_data(items["data"])
        # data 是 numpy 结构体数组（numpy record array），不是 DataFrame
        # 字段：time（hhmmssmmm int）、bid_price（2D array）、ask_price（2D array）
        #       bid_vol（2D array）、ask_vol（2D array）
finally:
    try:
        hdb_file.close()
    except Exception:
        pass
```

### 数据格式

HDB 返回 **numpy record array**，不是 pandas DataFrame：

| 类型 | 时间字段 | 价格单位 | 注意事项 |
|------|----------|----------|----------|
| `SecurityTick` | `time` (hhmmssmmm int) | raw × 10000 = 元 | `bid_price`/`ask_price` 是 2D array（10档） |
| `SHStepTrade` | `trade_time` (hhmmssmmm) | `trade_price` raw/10000 | `bs_flag`: 66=买方主动, 83=卖方主动 |
| `SZStepTrade` | `transact_time` (hhmmssmmm) | `last_px` raw/10000 | `exec_type==67` 为撤单，必须过滤 |
| `SHStepOrder` | `order_time` (hhmmssmmm) | `order_price` raw/10000 | `order_type` 字段区分限价/市价 |
| `SZStepOrder` | `transact_time` | `order_price` raw/10000 | `side` 字段 |

### 时间转换

```python
def hhmmssmmm_to_sec(t: int) -> float:
    """HHMMSSmmm 整数 → 秒数（float）"""
    t = int(t)
    return (t // 10000000) * 3600 + ((t // 100000) % 100) * 60 + \
           ((t // 1000) % 100) + (t % 1000) / 1000.0
```

### 高效索引（不要用 DataFrame mask）

```python
# 二分查找取 t_sec 时刻之前最近的 tick
idx = int(np.searchsorted(tick_times_sec, t_sec, side='right')) - 1

# 取 [t_sec - window, t_sec) 区间的成交
lo = int(np.searchsorted(trade_times_sec, t_sec - window_sec, side='left'))
hi = int(np.searchsorted(trade_times_sec, t_sec, side='left'))
trades_in_window = trades_list[lo:hi]
```

### 参考实现

完整的 HDB 读取 + trade list 构建模式见：
- `training/build_fill_dataset.py` → `_load_symbol_data()`
- `training/build_drift_dataset.py` → `_load_symbol_data()` + `_build_trade_list()`
- `training/build_new_order_fill_v2.py` → `_load_symbol_hdb_data()` + `_build_trade_list()`（v1.2 标准模板）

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
