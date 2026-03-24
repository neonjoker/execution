# Data Model: Child-Order Analysis

**Date**: 2026-03-23
**Feature**: Completed Backtest Child-Order Analysis
**Branch**: `002-child-order-analysis`

---

## Overview

This document defines the data models for the child-order analysis feature. Models are specified as Pydantic classes for backend validation and TypeScript interfaces for frontend consumption.

---

## Core Entities

### ParentOrderSummary

**Purpose**: Lightweight metadata for a single parent order, used in dropdown selection.

**Pydantic Model** (`monitor/models.py`):
```python
class ParentOrderSummary(BaseModel):
    parent_order_id: str          # Unique identifier (e.g., "SZ.300815_1_13:00:00")
    symbol: str                   # Stock symbol (e.g., "SZ.300815")
    side: int                     # 1=BUY, 2=SELL
    total_qty: int                # Total parent order quantity
    start_time: str               # ISO-8601 (e.g., "2025-12-19T13:00:00")
    end_time: str                 # ISO-8601 (e.g., "2025-12-19T14:30:00")
    run_id: str                   # Associated backtest run ID
    trade_date: str               # YYYYMMDD format
    task_id: str                  # Worker task that executed this order
```

**TypeScript Interface** (`monitor-ui/src/types.ts`):
```typescript
interface ParentOrderSummary {
  parent_order_id: string;
  symbol: string;
  side: number;
  total_qty: number;
  start_time: string;
  end_time: string;
  run_id: string;
  trade_date: string;
  task_id: string;
}
```

**Source**: Reconstructed from result files (`results/{version}/results_{date}.yaml`) joined with task metadata from monitor DB.

---

### ChildOrderRecord

**Purpose**: Individual child order placement and execution details.

**Pydantic Model**:
```python
class ChildOrderRecord(BaseModel):
    cl_id: str                    # Child order unique ID
    parent_order_id: str          # FK to parent order
    symbol: str
    side: int                     # 1=BUY, 2=SELL
    volume: int                   # Ordered quantity
    price: float                  # Limit price ( Yuan )
    submit_time: str              # ISO-8601 with microseconds
    fill_status: str              # "active" | "filled" | "cancelled" | "rejected"
    filled_volume: int            # Cumulative filled quantity (0 if unfilled)
    filled_turnover: float        # Total value of fills (0 if unfilled)
    is_ours: bool = True          # True = our order, False = TCA benchmark
```

**TypeScript Interface**:
```typescript
interface ChildOrderRecord {
  cl_id: string;
  parent_order_id: string;
  symbol: string;
  side: number;
  volume: number;
  price: number;
  submit_time: string;
  fill_status: string;
  filled_volume: number;
  filled_turnover: number;
  is_ours: boolean;
}
```

**Source**:
- Our orders: NEW instrumentation in `twap_strategy.py` (emit via `child_order_placed` event or write to `child_orders_{date}.parquet`)
- TCA orders: Loaded from `D:/tca_data/tca_{date}.paquet` with fuzzy time matching

---

### PriceTick

**Purpose**: Single price tick for the stock price path chart.

**Pydantic Model**:
```python
class PriceTick(BaseModel):
    timestamp: str                # ISO-8601 with microseconds
    price: float                  # Mid price = (bid1 + ask1) / 2
    bid_price: float              # Best bid
    ask_price: float              # Best ask
    volume: int                   # Tick volume (optional)
```

**TypeScript Interface**:
```typescript
interface PriceTick {
  timestamp: string;
  price: number;
  bid_price: number;
  ask_price: number;
  volume: number;
}
```

**Source**: Loaded from HDB (`D:/hdb_data`) for the parent order time window.

---

### ExecutionProgressPoint

**Purpose**: Cumulative execution progress at a point in time.

**Pydantic Model**:
```python
class ExecutionProgressPoint(BaseModel):
    timestamp: str                # ISO-8601
    cumulative_qty: int           # Total filled quantity up to this point
    cumulative_pct: float         # 0.0 to 100.0
    is_ours: bool = True          # True = our progress, False = TCA progress
```

**TypeScript Interface**:
```typescript
interface ExecutionProgressPoint {
  timestamp: string;
  cumulative_qty: number;
  cumulative_pct: number;
  is_ours: boolean;
}
```

**Source**: Computed by aggregating child order fill events over time.

---

## Composite Response Models

### AnalysisResponse

**Purpose**: Complete analysis payload for a selected parent order.

**Pydantic Model** (`monitor/models.py`):
```python
class AnalysisResponse(BaseModel):
    # Parent order metadata
    parent_order: ParentOrderSummary

    # Price path
    price_series: List[PriceTick]

    # Child orders
    our_orders: List[ChildOrderRecord]
    tca_orders: Optional[List[ChildOrderRecord]] = None  # None if unavailable

    # Execution progress
    our_progress: List[ExecutionProgressPoint]
    tca_progress: Optional[List[ExecutionProgressPoint]] = None

    # Metadata
    has_tca_data: bool            # False if TCA data unavailable
    tca_unavailable_reason: Optional[str] = None  # e.g., "no matching parent", "file not found"
    fuzzy_match_tolerance_sec: int = 5  # Applied for TCA matching
```

**TypeScript Interface**:
```typescript
interface AnalysisResponse {
  parent_order: ParentOrderSummary;
  price_series: PriceTick[];
  our_orders: ChildOrderRecord[];
  tca_orders: ChildOrderRecord[] | null;
  our_progress: ExecutionProgressPoint[];
  tca_progress: ExecutionProgressPoint[] | null;
  has_tca_data: boolean;
  tca_unavailable_reason: string | null;
  fuzzy_match_tolerance_sec: number;
}
```

**Endpoint**: `GET /api/analysis/{parent_order_id}`

---

### ParentOrderListResponse

**Purpose**: Response for listing parent orders in a completed run.

**Pydantic Model**:
```python
class ParentOrderListResponse(BaseModel):
    parent_orders: List[ParentOrderSummary]
    run_id: str
    run_status: str               # "complete" | "error" (only completed runs allowed)
    total_count: int
```

**TypeScript Interface**:
```typescript
interface ParentOrderListResponse {
  parent_orders: ParentOrderSummary[];
  run_id: string;
  run_status: string;
  total_count: number;
}
```

**Endpoint**: `GET /api/analysis/{run_id}/parent-orders`

---

## Validation Rules

### ParentOrderSummary
- `symbol`: MUST match pattern `^(SH|SZ)\.\d{6}$`
- `side`: MUST be 1 (BUY) or 2 (SELL)
- `total_qty`: MUST be > 0
- `start_time`: MUST be < `end_time`
- `run_id`: MUST reference an existing run with status "complete" or "error"

### ChildOrderRecord
- `volume`: MUST be > 0
- `price`: MUST be > 0
- `filled_volume`: MUST be >= 0 and <= `volume`
- `fill_status`: MUST be one of: "active", "filled", "cancelled", "rejected"
- `filled_turnover`: MUST be >= 0

### PriceTick
- `price`: MUST be > 0
- `bid_price`: MUST be <= `ask_price`

### ExecutionProgressPoint
- `cumulative_qty`: MUST be >= 0
- `cumulative_pct`: MUST be between 0.0 and 100.0

---

## State Transitions

Child order fill status transitions:
```
active → filled      (on complete fill)
active → cancelled   (on cancel request)
active → rejected    (on order rejection)
active → partial     (on partial fill, internal state only)
```

**Note**: `fill_status` is terminal once set to "filled", "cancelled", or "rejected".

---

## Data Persistence Strategy

### Our Child Orders

**Recommended**: Write to parquet file alongside result files.

**File naming**: `child_orders_{trade_date}.parquet` in `results/{version}/`

**Schema**:
```python
import pyarrow as pa

child_order_schema = pa.schema([
    ('cl_id', pa.string()),
    ('parent_order_id', pa.string()),
    ('symbol', pa.string()),
    ('side', pa.int8()),
    ('volume', pa.int64()),
    ('price', pa.float64()),
    ('submit_time', pa.timestamp('us')),
    ('fill_status', pa.string()),
    ('filled_volume', pa.int64()),
    ('filled_turnover', pa.float64()),
])
```

**Rationale**:
- Parquet is columnar, efficient for time-range queries
- Consistent with TCA data format
- Smaller file size than YAML for large datasets
- pyarrow already available in venv

### Price Series

**Strategy**: Load from HDB post-hoc, do NOT persist.

**Loading pattern**:
```python
def load_price_series(symbol: str, start_time: str, end_time: str) -> List[PriceTick]:
    """Load ticks from D:/hdb_data for the given time window."""
    # HDB structure: D:/hdb_data/{YYYYMMDD}/{symbol}.parquet (or similar)
    # To be documented in HDB data spec
    pass
```

### TCA Child Orders

**Strategy**: Load from `D:/tca_data/` parquet files with fuzzy time matching.

**Loading pattern**:
```python
def load_tca_child_orders(
    parent_order_id: str,
    trade_date: str,
    symbol: str,
    start_time: str,
    end_time: str,
    tolerance_sec: int = 5
) -> List[ChildOrderRecord]:
    """Load TCA child orders matching the parent order, with fuzzy time matching."""
    # 1. Load tca_info_{date}.paquet to find algo_inst_id for parent
    # 2. Load tca_{date}.paquet, filter by algo_inst_id
    # 3. Filter by time window [start_time - tolerance, end_time + tolerance]
    # 4. Convert to ChildOrderRecord with is_ours=False
    pass
```

---

## Indexes and Query Patterns

### Expected Queries

1. **List parent orders by run_id**:
   ```sql
   SELECT ... FROM results WHERE run_id = ?
   ```
   → No index needed; results loaded from YAML files.

2. **Get child orders by parent_order_id**:
   ```python
   # Load parquet, filter by parent_order_id
   df = pd.read_parquet(f"child_orders_{trade_date}.parquet")
   df = df[df["parent_order_id"] == parent_order_id]
   ```
   → Parquet predicate pushdown provides efficient filtering.

3. **Get TCA child orders by parent + time window**:
   ```python
   # Filter by algo_inst_id and time range
   df = df[(df["algo_inst_id"] == parent_id) &
           (df["timestamp"] >= start - tolerance) &
           (df["timestamp"] <= end + tolerance)]
   ```

---

## Migration Notes

**Current State**: Child orders are NOT persisted.

**Required Changes**:
1. Add `child_order_placed` event type to strategy → monitor pipeline, OR
2. Write child orders directly to parquet in `twap_strategy.py` shutdown

**Recommended**: Option 2 — direct parquet write to avoid event volume explosion.

**Back-compat**: Feature will show "No child order data available" for backtests run before instrumentation.
