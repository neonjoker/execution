# Implementation Plan: Adaptive TWAP v1 (Pulse)

**Branch**: `003-adaptive-twap-v1` | **Date**: 2026-03-24 | **Spec**: `specs/003-adaptive-twap-v1/spec.md`
**Input**: Feature specification from `/specs/003-adaptive-twap-v1/spec.md`

---

## Summary

Adaptive TWAP v1 ("Pulse", v1.1) adds two XGBoost prediction models (Fill + Drift) to the existing TWAP skeleton and replaces the fixed mid-price passive order in `_process_twap_slot` with a score-based action selection. The baseline TWAP path (v1.0) is preserved behind an `adaptive.enabled: false` config flag. Training data is constructed offline from real child orders (HDB SecurityTick + StepTrade); online inference runs in the engine's `on_security_tick` / `on_timer` callbacks.

---

## Technical Context

**Language/Version**: Python 3.x (matching `../optimal_execution/.venv/`)
**Primary Dependencies**: XGBoost, pandas, numpy, joblib, PyYAML — all present in the venv; `hdb` module available via `optimal_execution/.venv/`
**Storage**: Parquet for training datasets; joblib `.pkl` for model files; jsonl for decision logs; YAML for config snapshots
**Testing**: Manual end-to-end validation (dataset builders → train → adaptive backtest → eval → log inspection)
**Target Platform**: Windows 11 desktop, same environment as existing backtest pipeline
**Project Type**: Strategy ML pipeline (offline training + online inference inside `twap_strategy.py`)
**Performance Goals**: Online inference < 5 ms per `on_timer` tick (batch across all parent orders); offline dataset construction acceptable up to 30 min / full date range
**Constraints**: Zero change to `adaptive.enabled: false` behavior; no new mandatory venv packages beyond xgboost + joblib
**Scale/Scope**: ~13 trading days × ~N parent orders; dataset < 500k rows; online: ≤ 30 concurrent parent orders per timer tick

---

## Constitution Check

| Article | Gate | Status |
|---------|------|--------|
| I — Baseline-First | Baseline: `twap_strategy.py` v1.0. Improvement: TWAP saving (bp) ≥ 0 vs v1.0. Measurement: `eval.py` after adaptive backtest. | ✅ |
| II — Template | Template: `twap_strategy.py` v1.0. Changed: `_process_twap_slot` adaptive branch, `__init__` model loading, `_execute_strategy` batch submission. Unchanged: `_collect_stale_cancels`, `_prepare_child_order`, `_process_tail_fill`, `run_backtest.py`, `eval.py`. | ✅ |
| III — Eval Plan | Post-run eval: `eval.py` produces TWAP saving, completion rate, child order count vs v1.0 baseline. Fill model: AUC/logloss. Drift model: MAE/sign accuracy. | ✅ |
| IV — Environment | `../optimal_execution/.venv/`. `hdb` module and `xgboost`/`joblib` already available there. | ✅ |
| V — Versioning | Version `v1.1`, codename `Pulse`, result dir `results/v1.1/`. | ✅ |
| VI — Archival | Config snapshot: `results/v1.1/strategy_v1.1.yaml`. Decision logs, result YAMLs, eval summary all in `results/v1.1/`. | ✅ |
| VII — README Rules | File lookup priority unchanged. `adaptive.enabled: false` preserves v1.0 behavior exactly. Per-process DB isolation unaffected. | ✅ |
| VIII — Future README | No conflicts with current README conventions. | ✅ |
| IX — Benchmark Delta | Primary: TWAP saving ≥ 0 bp vs v1.0. Completion constraint: ≥ 99% of v1.0. Permitted trade-offs: cancel rate may rise slightly in aggressive scenarios. | ✅ |

---

## Project Structure

### Documentation (this feature)

```text
specs/003-adaptive-twap-v1/
├── plan.md                  # This file
├── spec.md                  # Feature spec with clarifications
├── research.md              # HDB field mappings, design decisions
├── data-model.md            # State, Action, dataset schemas
├── quickstart.md            # End-to-end validation guide
├── contracts/
│   └── internal_interfaces.md  # Python interface contracts (Contracts 1–6)
└── tasks.md                 # Task breakdown (speckit.tasks output)
```

### Source Code

```text
execution/
├── twap_strategy.py             # Modified: adaptive branch added (minimal)
├── config/strategy.yaml         # Modified: adaptive: section added
├── features/
│   └── state_builder.py         # NEW: StateBuilder (online + offline)
├── models/
│   ├── fill_model.py            # NEW: FillModel wrapper
│   ├── drift_model.py           # NEW: DriftModel wrapper
│   ├── fill_model_v1.1.pkl      # GENERATED (gitignored)
│   └── drift_model_v1.1.pkl     # GENERATED (gitignored)
├── strategy/
│   ├── action_generator.py      # NEW: ActionGenerator + Action dataclass
│   └── action_scorer.py         # NEW: ActionScorer + decision log writer
├── training/
│   ├── build_fill_dataset.py    # NEW: offline fill dataset builder
│   ├── build_drift_dataset.py   # NEW: offline drift dataset builder
│   ├── train_fill_model.py      # NEW: XGBoost fill model training
│   ├── train_drift_model.py     # NEW: XGBoost drift model training
│   ├── validate_decision_log.py # NEW: post-backtest log validator
│   └── datasets/                # GENERATED (gitignored)
│       ├── fill_dataset_{date}.parquet
│       └── drift_dataset_{date}.parquet
└── results/v1.1/
    ├── strategy_v1.1.yaml       # Config snapshot (archival)
    ├── results_{date}.yaml      # Backtest outputs
    ├── child_orders_{date}.parquet
    └── decision_log_{date}.jsonl
```

**Structure Decision**: Single-project layout. All new Python modules are pure (no side effects on import). `features/`, `models/`, `strategy/`, `training/` directories under repo root.

---

## Data Access Architecture

### Dual-Path Design (Critical for Alignment)

The `StateBuilder` must serve two contexts:

| Context | Data Source | Field Access |
|---------|------------|--------------|
| Online (backtest) | `on_security_tick` engine callback dict | `tick['bid_vol']`, `tick['ask_vol']` |
| Offline (training) | HDB SecurityTick numpy structured array row | `row['bid_vol']`, `row['ask_vol']` |

**Key finding**: Both `hft_py`'s `SecutiryTickData` type annotation and the live `execution_strategy.py` usage confirm the engine callback uses `bid_vol` / `ask_vol` (not `bid_size` / `ask_size`). The HDB SecurityTick dtype also uses `bid_vol` / `ask_vol`. The StateBuilder tick input dict must use these field names in both paths.

### HDB Access Pattern (offline training only)

```python
# DLL bootstrap required (same as generate_parent_orders.py)
_dll_path = "..../optimal_execution/.venv/Lib/site-packages/hft_py/hft_c_lib/lib/release"
if os.path.exists(_dll_path):
    os.add_dll_directory(_dll_path)

from hdb import DB

db = DB("D:/hdb_data")
hdb_file = db.open_file(f"marketdata/tick_{date_str}", mode="r")

# SecurityTick
task = hdb_file.open_read_task(symbols=[symbol], types=["SecurityTick"])
items = task.read()
task.close()
tick_data = hdb_file.data_types[items["type_id"][0]].items_data(items["data"])

# SHStepTrade or SZStepTrade (same file)
task = hdb_file.open_read_task(symbols=[symbol], types=["SHStepTrade"])  # or SZStepTrade
items = task.read()
task.close()
trade_data = hdb_file.data_types[items["type_id"][0]].items_data(items["data"])

hdb_file.close()
```

### HDB SecurityTick Field Reference

| Field | Type | Unit | Notes |
|-------|------|------|-------|
| `time` | int32 | HHMMSSmmm integer | Parse with `hhmmssmmm_to_sec(t)` |
| `bid_price` | uint32[10] | ×10000 (yuan) | Divide by 10000 for yuan |
| `ask_price` | uint32[10] | ×10000 (yuan) | Divide by 10000 for yuan |
| `bid_vol` | uint32[10] | shares | Direct use |
| `ask_vol` | uint32[10] | shares | Direct use |
| `match` | uint32 | ×10000 | Last traded price |
| `volume` | int64 | shares | Cumulative daily |

### HDB StepTrade Field Reference

**SHStepTrade**:

| Field | Type | Unit | Notes |
|-------|------|------|-------|
| `trade_time` | int | HHMMSSmmm | Parse with `hhmmssmmm_to_sec` |
| `trade_price` | int | ×10000 | Divide by 10000 for yuan |
| `trade_qty` | int | shares | |
| `bs_flag` | int | — | 66=buy initiative, 83=sell initiative, 78=neutral/cancelled |

**SZStepTrade**:

| Field | Type | Unit | Notes |
|-------|------|------|-------|
| `transact_time` | int | HHMMSSmmm | Parse with `hhmmssmmm_to_sec` |
| `last_px` | int | ×10000 | Divide by 10000 for yuan |
| `last_qty` | int | shares | |
| `exec_type` | int | — | 52=filled, 67=cancelled (skip 67) |
| `bid_appl_seq_num` | int | — | 0 = sell initiative |
| `offer_appl_seq_num` | int | — | 0 = buy initiative |

### Time Parsing

```python
def hhmmssmmm_to_sec(t: int) -> float:
    t = int(t)
    hh = t // 10000000
    mm = (t // 100000) % 100
    ss = (t // 1000) % 100
    mmm = t % 1000
    return hh * 3600 + mm * 60 + ss + mmm / 1000.0
# Example: hhmmssmmm_to_sec(92500370) → 34500.370 (09:25:00.370)
```

### Available HDB Dates

20251215, 20251216, 20251217, 20251218, 20251219, 20251222, 20251223, 20251224, 20251225, 20251226, 20251229, 20251230, 20251231 (13 trading days)

---

## Key Design Decisions

### StateBuilder Tick Input Format

The `StateBuilder.build()` `latest_tick` parameter is `dict[symbol → tick_dict]`. The tick_dict must have:
- `bid_price`: list of raw ×10000 integer values — 10 levels
- `ask_price`: list of raw ×10000 integer values — 10 levels
- `bid_vol`: list of int (shares) — 10 levels
- `ask_vol`: list of int (shares) — 10 levels

**Both paths use identical format** — engine callback and HDB numpy arrays both provide prices in raw ×10000 units. StateBuilder divides by 10000 internally.

For **offline path**: `{'bid_price': row['bid_price'].tolist(), 'ask_price': row['ask_price'].tolist(), 'bid_vol': row['bid_vol'].tolist(), 'ask_vol': row['ask_vol'].tolist()}`

For **online path**: `dict(tick_data)` — engine already stores prices as ×10000 raw integers.

### Fill Label Source (FR-004)

Per FR-004 and clarification Q2, fill labels are computed from HDB StepTrade within `[submit_sec, submit_sec+5]`:

- For a **buy** order at price P (yuan): count StepTrade volume where `trade_price_raw ≤ P × 10000` in the 5s window; cap at `order_qty`
- For a **sell** order at price P: count StepTrade volume where `trade_price_raw ≥ P × 10000`; cap at `order_qty`

This correctly handles both passive (price inside spread) and aggressive (price crosses best) orders. For SH, skip `bs_flag=78` (cancelled). For SZ, skip `exec_type=67` (cancelled).

`fill_qty_5s = min(matched_volume, order_qty)`
`fill_prob_5s = int(fill_qty_5s > 0)`
`fill_ratio_5s = fill_qty_5s / order_qty`

### Drift Label Computation

`signed_drift_10s_bp = side_sign * (mid_{t+10s} - mid_t) / mid_t * 10000`

where `mid_t = (bid1_t + ask1_t) / 2`, obtained from the nearest SecurityTick snapshot at `t` and `t+10s`.

### Per-Symbol HDB Query (Performance)

Each symbol's SecurityTick and StepTrade data is loaded once per date per script run. All parent orders for that symbol on that date share the same numpy arrays. Index with `np.searchsorted` for O(log N) time lookup.

---

## Component Implementation Notes

### `features/state_builder.py`

- `build(po, now, latest_tick, active_pending_qty, recent_trades, trading_date) → dict | None`
- Reads `tick['bid_vol']`, `tick['ask_vol']` (not `bid_size`/`ask_size`)
- Outputs state dict with standardized field names (`bid1_size`, `ask1_size`, etc. — internal naming)
- `recent_trades` items: `{trade_time: datetime, price: float, volume: int, direction: int}`

### `training/build_fill_dataset.py`

1. Load child orders parquet (`results/v1.0/child_orders_{date}.parquet`)
2. Group by symbol; for each symbol load HDB SecurityTick + SHStepTrade/SZStepTrade once
3. Convert tick times to seconds array; use `np.searchsorted` for O(log N) lookup
4. For each child order: get tick snapshot → build state → infer action_type → compute labels
5. Fill labels from child order `filled_volume`; StepTrade used only for `recent_trades` features

### `training/build_drift_dataset.py`

1. Load parent orders YAML for date
2. For each symbol: load HDB SecurityTick + StepTrade once
3. For each parent order: iterate decision points every 3s within execution window
4. At each decision point t0: get tick snapshot, build state, compute mid_t0 and mid_{t0+10s}
5. Drop samples crossing lunch break (11:30–13:00) or lacking tick coverage

### `strategy/action_scorer.py` — Decision Log

Buffered jsonl writer. Each record (per data-model.md §5):
```json
{
  "ts": "...", "symbol": "...", "parent_order_id": "...",
  "state_summary": {"completion_ratio": 0.12, "schedule_gap_ratio": -0.05,
                    "time_ratio": 0.3, "urgency_score": 0.8,
                    "spread_bp": 4.2, "imb_l1": 0.15, "ret_10s": -1.2},
  "candidates": [{"action": "PASSIVE_BEST", "fill_hat": 450, "drift_hat": 0.8,
                  "cost_hat_bp": 2.1, "total_score": 0.72, "blocked": false}, ...],
  "chosen_action": "PASSIVE_BEST",
  "child_qty": 500
}
```

---

## Complexity Tracking

No constitution violations.

---

## Post-Design Constitution Re-check

All Articles I–IX confirmed compliant after design phase. No new violations introduced by the dual-path StateBuilder or HDB access layer.
