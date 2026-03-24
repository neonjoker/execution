# Phase 0 Research: Child-Order Analysis Data Sources

**Date**: 2026-03-23
**Feature**: Completed Backtest Child-Order Analysis
**Branch**: `002-child-order-analysis`

---

## Research Summary

This document resolves all unknowns from the Technical Context section of `plan.md` regarding data sources, TCA availability, and integration patterns for the child-order analysis feature.

---

## Decision 1: Child-Order Data Source

**Question**: Where are child-order records stored post-backtest?

**Finding**: The current `twap_strategy.py` does **NOT** persist individual child-order records to the monitor database or result files.

**Evidence**:
- `twap_strategy.py` tracks child orders in-memory via `self.pending_orders` dict (lines 658-668)
- Monitor client sends `heartbeat` events with aggregate stats (`pending_child_orders`, `total_filled_volume`) but not per-child-order details
- Result files (`results/v1.0/results_*.yaml`) contain only **parent-order** level aggregates (completion, exec_vwap, filled_vol, twap_saving_bp)
- Events schema (`specs/001-runtime-monitor-dashboard/contracts/event-schema.md`) defines heartbeat fields but no child-order-level event type

**Resolution**: Child-order data must be **newly instrumented** — it does not exist in current backtest outputs.

**Implementation Implication**:
- New event type `child_order_placed` needed to emit per-child-order details
- Alternatively, strategy can write child-order records to a new result file format (e.g., `child_orders_{date}.yaml` or `.parquet`)
- Required fields per child order: `cl_id`, `parent_order_id`, `symbol`, `side`, `volume`, `price_int`, `submit_time`, `fill_status`, `filled_volume`

---

## Decision 2: Market Data (Price Path) Source

**Question**: Is historical price data logged during backtest or must it be reconstructed?

**Finding**: Market data is **available separately** in `D:/hdb_data` (high-frequency historical data).

**Evidence**:
- `config/strategy.yaml` references `his_md_folder: D:/hdb_data`
- `twap_strategy.py` receives tick data via `on_tick()` callbacks (not shown in inspected code but standard hft_py pattern)
- No tick data is currently persisted to monitor DB or result files

**Resolution**: Price path data must be **newly instrumented** for the analysis window.

**Implementation Options**:
1. **Sample ticks during backtest**: Strategy samples and stores ticks for symbols it trades (lightweight, real-time)
2. **Load from HDB post-hoc**: Analysis service loads ticks from `D:/hdb_data` for the parent order time window (no instrumentation needed, but requires HDB access)
3. **Hybrid**: Strategy stores OHLCV bars (lower resolution) during backtest; HDB loaded for detailed charts if needed

**Recommended**: Option 2 — load from HDB post-hoc. This avoids backtest performance overhead and keeps result files small. HDB directory structure should be documented.

---

## Decision 3: TCA Data Format and Location

**Question**: What is the TCA data format and how can child orders be matched?

**Finding**: TCA data exists in parquet format at `D:/tca_data/` with two files per date.

**Evidence**:
- `generate_parent_orders.py` lines 152-163 load TCA data:
  - `tca_info_{date}.paquet` — parent order metadata (algo_inst_id, symbol, side, order_qty, start_time, end_time)
  - `tca_{date}.paquet` — child order fills (algo_inst_id, filled_volume, filled_turnover, timestamps)
- TCA child records have `algo_inst_id` linking to parent
- TCA child timestamps are in microsecond format (`start_time`, `end_time` fields)

**TCA Schema** (inferred from usage):
```python
# tca_info_{date}.paquet
- algo_inst_id: str  # Parent order unique ID
- code: str          # Stock code (6 digits)
- market: int        # 1=SH, 2=SZ
- side: int          # 1=BUY, 2=SELL
- order_qty: int     # Total parent order quantity
- start_time: int    # Microseconds since midnight
- end_time: int      # Microseconds since midnight

# tca_{date}.paquet
- algo_inst_id: str  # FK to parent
- filled_volume: int
- filled_turnover: float
- timestamp: int     # microseconds (inferred)
```

**Resolution**: TCA data is queryable via parquet. Fuzzy time matching can be implemented by:
1. Loading TCA child records for the parent's `algo_inst_id`
2. Converting microsecond timestamps to datetime
3. Matching child orders within ±5 second window of parent order execution times

**Open Question**: TCA child records in `tca_{date}.paquet` appear to be **fills** (executions) rather than **placements**. Need to confirm if placement timestamps are available or if we use fill timestamps as proxy.

---

## Decision 4: Fuzzy Time Matching Tolerance

**Question**: What tolerance should be used for matching TCA child orders?

**Finding**: Spec suggests ±5 seconds. This is reasonable given:
- TWAP slot interval is 30 seconds (`slot_interval_sec: 30`)
- Child orders may be filled over several seconds
- Clock synchronization between systems may vary

**Resolution**: Use **±5 seconds** as default tolerance, configurable via environment variable `TCA_TIME_TOLERANCE_SEC`.

---

## Decision 5: API Design Patterns

**Question**: What response format and error handling patterns to follow?

**Finding**: Existing patterns from `monitor/router/runs.py` and `monitor/router/events.py`:

**Response Envelope**:
```python
# List endpoints return dict with plural key
@router.get("/api/runs")
async def list_runs() -> dict:
    return {"runs": [r.model_dump() for r in runs]}

# Single resource endpoints return dict directly
@router.get("/api/runs/{run_id}")
async def get_run(run_id: str) -> dict:
    return run.model_dump()
```

**Error Handling**:
```python
from fastapi import HTTPException

@router.get("/api/runs/{run_id}")
async def get_run(run_id: str) -> dict:
    run_row = await db.get_run(run_id)
    if run_row is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return ...
```

**Resolution**: Follow existing patterns:
- `GET /api/analysis/{run_id}/parent-orders` → `{"parent_orders": [...]}`
- `GET /api/analysis/{parent_order_id}` → `{...analysis data...}`
- 404 for not found, 400 for invalid parameters, 503 for TCA unavailable

---

## Decision 6: Frontend Charting Best Practices

**Question**: How to handle Plotly performance with hundreds of scatter points?

**Finding**: `react-plotly.js` handles ~1000 points efficiently with WebGL renderer.

**Recommendations**:
1. Use `scattergl` trace type instead of `scatter` for large datasets
2. Downsample only if >5000 points (not expected for single parent order)
3. Enable Plotly's built-in zoom/pan for detailed inspection
4. Tooltip customization via `hovertemplate` property

**Resolution**: Standard `react-plotly.js` with `scattergl` for child-order markers.

---

## Data Flow Summary

```
┌─────────────────────────────────────────────────────────────────┐
│                    BACKTEST EXECUTION                           │
│  twap_strategy.py                                               │
│  - Reads parent orders from config/parent_orders_{date}.yaml   │
│  - Emits child orders to exchange simulator                     │
│  - Tracks pending_orders in-memory (not persisted today)       │
└─────────────────────────────────────────────────────────────────┘
                              │
                              │ (NEW: emit child_order_placed events)
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│                    PERSISTENCE LAYER                            │
│  Option A: events table (monitor.db) — high volume             │
│  Option B: child_orders_{date}.yaml file — simpler             │
│  Option C: child_orders_{date}.parquet — best for analysis     │
└─────────────────────────────────────────────────────────────────┘
                              │
                              │ (query by parent_order_id)
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│                    ANALYSIS SERVICE                             │
│  monitor/services/analysis_service.py                           │
│  - Load our child orders from persistence                       │
│  - Load price path from HDB (D:/hdb_data)                       │
│  - Load TCA child orders from D:/tca_data/*.paquet              │
│  - Apply fuzzy time matching (±5 sec)                           │
│  - Compute cumulative progress series                           │
│  - Return AnalysisResponse                                      │
└─────────────────────────────────────────────────────────────────┘
                              │
                              │ (REST API)
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│                    FRONTEND                                     │
│  monitor-ui/src/pages/ChildOrderAnalysis.tsx                    │
│  - ParentOrderSelector dropdown + prev/next                     │
│  - ExecutionChart (price + our orders + TCA overlay)            │
│  - ProgressChart (cumulative fill %)                            │
└─────────────────────────────────────────────────────────────────┘
```

---

## Open Questions for Phase 1

1. **Child-order persistence format**: YAML vs parquet vs events table?
   - YAML: human-readable, consistent with existing result files
   - Parquet: better performance, smaller size, requires pyarrow
   - Events table: unified query path, but high row count

2. **TCA child placement vs fill timestamps**: Are placement times available in TCA data?

3. **HDB access pattern**: What is the directory structure and file format for historical ticks?

---

## Checklist: NEEDS CLARIFICATION Resolved

- [x] Data source for child orders → **Requires new instrumentation**
- [x] Market data source → **Load from HDB post-hoc**
- [x] TCA data format → **Parquet at D:/tca_data with parent-child linkage**
- [x] Fuzzy time matching tolerance → **±5 seconds default**
- [x] API response patterns → **Follow existing /api/runs patterns**
- [x] Frontend charting approach → **react-plotly.js with scattergl**

---

## Next Steps

1. **Phase 1 Design**: Define `ChildOrderRecord` Pydantic model and persistence format
2. **Phase 1 Design**: Specify `GET /api/analysis/{parent_order_id}` response schema
3. **Phase 1 Design**: Document HDB loading pattern for price series
4. **Phase 2**: Implement child-order instrumentation in `twap_strategy.py`
5. **Phase 2**: Implement `analysis_service.py` with TCA fuzzy matching
