# Quickstart: Child-Order Analysis Feature

**Date**: 2026-03-23
**Feature**: Completed Backtest Child-Order Analysis
**Branch**: `002-child-order-analysis`

---

## Overview

This guide walks through setting up the child-order analysis feature for both backend and frontend.

---

## Prerequisites

- Python 3.x (matching `../optimal_execution/.venv/`)
- Node.js 20+
- Existing monitor dashboard working (`python -m monitor.server` + `npm run dev`)

---

## Backend Setup

### Step 1: Create Service Files

Create `monitor/services/analysis_service.py`:
```python
"""Parent order analysis service — assembles analysis payloads."""

from __future__ import annotations
from typing import List, Optional, Tuple
from datetime import datetime, timedelta
import pandas as pd

from monitor.models import (
    ParentOrderSummary, ChildOrderRecord, PriceTick,
    ExecutionProgressPoint, AnalysisResponse
)


async def get_parent_orders_for_run(
    run_id: str,
    task_id: Optional[str] = None
) -> List[ParentOrderSummary]:
    """
    Load all parent orders for a completed run.

    Args:
        run_id: The run ID to fetch orders for
        task_id: Optional task ID filter (for multi-worker runs)

    Returns:
        List of ParentOrderSummary, sorted by start_time ascending

    Raises:
        ValueError: If run not found or not in terminal state
    """
    # Implementation:
    # 1. Get run from DB, verify status is "complete" or "error"
    # 2. Load results YAML for the run's trade date
    # 3. Join with task metadata to get task_id for each order
    # 4. Filter by task_id if provided
    # 5. Sort by start_time, return as ParentOrderSummary list
    pass


async def get_parent_order_analysis(
    parent_order_id: str,
    include_tca: bool = True,
    tca_tolerance_sec: int = 5
) -> AnalysisResponse:
    """
    Get complete analysis data for a parent order.

    Args:
        parent_order_id: The parent order to analyze
        include_tca: Whether to load TCA data (default True)
        tca_tolerance_sec: Fuzzy time matching tolerance in seconds

    Returns:
        AnalysisResponse with price series, child orders, and progress

    Raises:
        ValueError: If parent order not found
    """
    # Implementation:
    # 1. Load parent order metadata
    # 2. Load price series from HDB for [start_time, end_time]
    # 3. Load our child orders from parquet
    # 4. Load TCA child orders if include_tca=True
    # 5. Apply fuzzy time matching for TCA orders
    # 6. Compute cumulative progress series
    # 7. Return AnalysisResponse
    pass
```

Create `monitor/services/tca_service.py`:
```python
"""TCA data loading and fuzzy time matching."""

from __future__ import annotations
from typing import List, Optional
import pandas as pd
from datetime import datetime, timedelta

TCA_DIR = "D:/tca_data"


def load_tca_child_orders(
    trade_date: str,
    parent_order_id: str,
    symbol: str,
    start_time: datetime,
    end_time: datetime,
    tolerance_sec: int = 5
) -> Optional[List[dict]]:
    """
    Load TCA child orders matching a parent order.

    Args:
        trade_date: YYYYMMDD format
        parent_order_id: Parent order identifier for matching
        symbol: Stock symbol (e.g., "SZ.300815")
        start_time: Parent order start time
        end_time: Parent order end time
        tolerance_sec: Fuzzy time matching tolerance

    Returns:
        List of TCA child order dicts, or None if no TCA data available
    """
    # Implementation:
    # 1. Load tca_info_{date}.paquet to find algo_inst_id
    # 2. Load tca_{date}.paquet, filter by algo_inst_id
    # 3. Apply time window filter with tolerance
    # 4. Convert to dict format for ChildOrderRecord
    pass
```

### Step 2: Create Router

Create `monitor/router/analysis.py`:
```python
"""GET /api/analysis endpoints for child-order analysis."""

from __future__ import annotations
from typing import Optional
from fastapi import APIRouter, HTTPException, Query

from monitor.models import ParentOrderListResponse, AnalysisResponse
from monitor.services.analysis_service import (
    get_parent_orders_for_run,
    get_parent_order_analysis
)

router = APIRouter()


@router.get("/api/analysis/{run_id}/parent-orders", tags=["analysis"])
async def list_parent_orders(
    run_id: str,
    task_id: Optional[str] = Query(default=None)
) -> ParentOrderListResponse:
    """List all parent orders for a completed run."""
    try:
        orders = await get_parent_orders_for_run(run_id, task_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

    # Get run status from DB
    from monitor import db
    run_row = await db.get_run(run_id)
    if not run_row:
        raise HTTPException(status_code=404, detail="Run not found")
    if run_row["status"] not in ("complete", "error"):
        raise HTTPException(
            status_code=400,
            detail="Run is not completed (analysis only available for completed runs)"
        )

    return ParentOrderListResponse(
        parent_orders=orders,
        run_id=run_id,
        run_status=run_row["status"],
        total_count=len(orders)
    )


@router.get("/api/analysis/{parent_order_id}", tags=["analysis"])
async def get_analysis(
    parent_order_id: str,
    include_tca: bool = Query(default=True),
    tca_tolerance_sec: int = Query(default=5)
) -> AnalysisResponse:
    """Get analysis data for a specific parent order."""
    try:
        return await get_parent_order_analysis(
            parent_order_id,
            include_tca=include_tca,
            tca_tolerance_sec=tca_tolerance_sec
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
```

### Step 3: Register Router

Update `monitor/server.py`:
```python
# Add after existing router imports
from monitor.router import analysis as analysis_router

app.include_router(analysis_router.router)
```

### Step 4: Install Dependencies

```bash
cd D:/GTHT/execution
D:/GTHT/optimal_execution/.venv/Scripts/activate
pip install pandas pyarrow  # If not already installed
```

---

## Frontend Setup

### Step 1: Install Plotly Dependencies

```bash
cd D:/GTHT/execution/monitor-ui
npm install react-plotly.js plotly.js
```

### Step 2: Create Components

Create `monitor-ui/src/components/ParentOrderSelector.tsx`:
```typescript
import React from 'react';

interface ParentOrderSummary {
  parent_order_id: string;
  symbol: string;
  side: number;
  total_qty: number;
  start_time: string;
  end_time: string;
}

interface ParentOrderSelectorProps {
  parentOrders: ParentOrderSummary[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  onPrevious: () => void;
  onNext: () => void;
  isFirst: boolean;
  isLast: boolean;
}

export function ParentOrderSelector({
  parentOrders,
  selectedId,
  onSelect,
  onPrevious,
  onNext,
  isFirst,
  isLast
}: ParentOrderSelectorProps) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 24 }}>
      <button
        onClick={onPrevious}
        disabled={isFirst}
        style={{
          padding: '8px 16px',
          cursor: isFirst ? 'not-allowed' : 'pointer',
          opacity: isFirst ? 0.5 : 1
        }}
      >
        Previous
      </button>

      <select
        value={selectedId || ''}
        onChange={(e) => onSelect(e.target.value)}
        style={{ flex: 1, padding: '8px', fontSize: 14 }}
      >
        {parentOrders.map((order) => (
          <option key={order.parent_order_id} value={order.parent_order_id}>
            {order.symbol} | {order.side === 1 ? 'BUY' : 'SELL'} | {order.total_qty} shares | {order.start_time.slice(11, 19)} - {order.end_time.slice(11, 19)}
          </option>
        ))}
      </select>

      <button
        onClick={onNext}
        disabled={isLast}
        style={{
          padding: '8px 16px',
          cursor: isLast ? 'not-allowed' : 'pointer',
          opacity: isLast ? 0.5 : 1
        }}
      >
        Next
      </button>
    </div>
  );
}
```

Create `monitor-ui/src/components/ExecutionChart.tsx`:
```typescript
import React from 'react';
import Plot from 'react-plotly.js';

interface ChildOrderRecord {
  submit_time: string;
  price: number;
  volume: number;
  fill_status: string;
  is_ours: boolean;
}

interface PriceTick {
  timestamp: string;
  price: number;
}

interface ExecutionChartProps {
  priceSeries: PriceTick[];
  ourOrders: ChildOrderRecord[];
  tcaOrders: ChildOrderRecord[] | null;
  title?: string;
}

export function ExecutionChart({
  priceSeries,
  ourOrders,
  tcaOrders,
  title = 'Execution Chart'
}: ExecutionChartProps) {
  const data: Partial<Plotly.PlotData>[] = [
    {
      type: 'scatter',
      mode: 'lines',
      name: 'Price',
      x: priceSeries.map(t => t.timestamp),
      y: priceSeries.map(t => t.price),
      line: { color: '#333', width: 1.5 }
    },
    {
      type: 'scattergl',
      mode: 'markers',
      name: 'Our Orders',
      x: ourOrders.map(o => o.submit_time),
      y: ourOrders.map(o => o.price),
      marker: {
        color: '#2563eb',
        size: ourOrders.map(o => Math.max(5, Math.min(15, o.volume / 100))),
        symbol: 'circle'
      },
      hovertemplate: 'Time: %{x}<br>Price: ¥%{y:.2f}<br>Qty: %{marker.size}<extra></extra>'
    }
  ];

  if (tcaOrders && tcaOrders.length > 0) {
    data.push({
      type: 'scattergl',
      mode: 'markers',
      name: 'TCA Orders',
      x: tcaOrders.map(o => o.submit_time),
      y: tcaOrders.map(o => o.price),
      marker: {
        color: '#dc2626',
        size: tcaOrders.map(o => Math.max(5, Math.min(15, o.volume / 100))),
        symbol: 'diamond'
      },
      hovertemplate: 'Time: %{x}<br>Price: ¥%{y:.2f}<br>Qty: %{marker.size}<extra></extra>'
    });
  }

  const layout: Partial<Plotly.Layout> = {
    title: title,
    xaxis: {
      title: 'Time',
      type: 'date',
      tickformat: '%H:%M:%S'
    },
    yaxis: {
      title: 'Price (¥)',
      fixedrange: false
    },
    showlegend: true,
    legend: { x: 0, y: 1 }
  };

  return (
    <div style={{ marginBottom: 24 }}>
      <Plot
        data={data}
        layout={layout}
        style={{ width: '100%', height: 400 }}
        useResizeHandler
      />
      {(!tcaOrders || tcaOrders.length === 0) && (
        <div style={{ textAlign: 'center', color: '#666', fontSize: 13, marginTop: 8 }}>
          TCA data unavailable for this parent order
        </div>
      )}
    </div>
  );
}
```

Create `monitor-ui/src/components/ProgressChart.tsx`:
```typescript
import React from 'react';
import Plot from 'react-plotly.js';

interface ExecutionProgressPoint {
  timestamp: string;
  cumulative_qty: number;
  cumulative_pct: number;
  is_ours: boolean;
}

interface ProgressChartProps {
  ourProgress: ExecutionProgressPoint[];
  tcaProgress: ExecutionProgressPoint[] | null;
  title?: string;
}

export function ProgressChart({
  ourProgress,
  tcaProgress,
  title = 'Execution Progress'
}: ProgressChartProps) {
  const data: Partial<Plotly.PlotData>[] = [
    {
      type: 'scatter',
      mode: 'lines+markers',
      name: 'Our Progress',
      x: ourProgress.map(p => p.timestamp),
      y: ourProgress.map(p => p.cumulative_pct),
      line: { color: '#2563eb', width: 2 },
      marker: { size: 4 },
      hovertemplate: 'Time: %{x}<br>Progress: %{y:.1f}%<extra></extra>'
    }
  ];

  if (tcaProgress && tcaProgress.length > 0) {
    data.push({
      type: 'scatter',
      mode: 'lines+markers',
      name: 'TCA Progress',
      x: tcaProgress.map(p => p.timestamp),
      y: tcaProgress.map(p => p.cumulative_pct),
      line: { color: '#dc2626', width: 2, dash: 'dash' },
      marker: { size: 4 },
      hovertemplate: 'Time: %{x}<br>Progress: %{y:.1f}%<extra></extra>'
    });
  }

  const layout: Partial<Plotly.Layout> = {
    title: title,
    xaxis: {
      title: 'Time',
      type: 'date',
      tickformat: '%H:%M:%S'
    },
    yaxis: {
      title: 'Cumulative Fill %',
      range: [0, 100],
      fixedrange: false
    },
    showlegend: true,
    legend: { x: 0, y: 0 }
  };

  return (
    <div style={{ marginBottom: 24 }}>
      <Plot
        data={data}
        layout={layout}
        style={{ width: '100%', height: 300 }}
        useResizeHandler
      />
      {(!tcaProgress || tcaProgress.length === 0) && (
        <div style={{ textAlign: 'center', color: '#666', fontSize: 13, marginTop: 8 }}>
          TCA data unavailable for this parent order
        </div>
      )}
    </div>
  );
}
```

### Step 3: Create Page

Create `monitor-ui/src/pages/ChildOrderAnalysis.tsx`:
```typescript
import React, { useEffect, useState, useCallback } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { ParentOrderSelector } from '../components/ParentOrderSelector';
import { ExecutionChart } from '../components/ExecutionChart';
import { ProgressChart } from '../components/ProgressChart';
import { fetchParentOrders, fetchAnalysis } from '../services/api';

interface ParentOrderSummary { /* ... */ }
interface AnalysisResponse { /* ... */ }

export function ChildOrderAnalysis() {
  const { runId } = useParams<{ runId: string }>();
  const navigate = useNavigate();

  const [parentOrders, setParentOrders] = useState<ParentOrderSummary[]>([]);
  const [selectedOrderId, setSelectedOrderId] = useState<string | null>(null);
  const [analysis, setAnalysis] = useState<AnalysisResponse | null>(null);
  const [loading, setLoading] = useState(true);

  // Load parent orders on mount
  useEffect(() => {
    if (!runId) return;
    fetchParentOrders(runId).then((data) => {
      setParentOrders(data.parent_orders);
      if (data.parent_orders.length > 0) {
        const firstId = data.parent_orders[0].parent_order_id;
        setSelectedOrderId(firstId);
        loadAnalysis(firstId);
      }
      setLoading(false);
    });
  }, [runId]);

  // Load analysis when selection changes
  const loadAnalysis = useCallback((orderId: string) => {
    fetchAnalysis(orderId).then(setAnalysis);
  }, []);

  const handleSelect = useCallback((orderId: string) => {
    setSelectedOrderId(orderId);
    loadAnalysis(orderId);
  }, []);

  const handlePrevious = useCallback(() => {
    const idx = parentOrders.findIndex(o => o.parent_order_id === selectedOrderId);
    if (idx > 0) {
      const prevId = parentOrders[idx - 1].parent_order_id;
      setSelectedOrderId(prevId);
      loadAnalysis(prevId);
    }
  }, [parentOrders, selectedOrderId]);

  const handleNext = useCallback(() => {
    const idx = parentOrders.findIndex(o => o.parent_order_id === selectedOrderId);
    if (idx >= 0 && idx < parentOrders.length - 1) {
      const nextId = parentOrders[idx + 1].parent_order_id;
      setSelectedOrderId(nextId);
      loadAnalysis(nextId);
    }
  }, [parentOrders, selectedOrderId]);

  const currentIndex = parentOrders.findIndex(o => o.parent_order_id === selectedOrderId);
  const isFirst = currentIndex <= 0;
  const isLast = currentIndex >= parentOrders.length - 1;

  if (loading) return <div>Loading...</div>;
  if (!analysis) return <div>No data available</div>;

  return (
    <div style={{ padding: 24, maxWidth: 1400, margin: '0 auto' }}>
      <h1 style={{ fontSize: 20, marginBottom: 24 }}>Child-Order Analysis</h1>

      <ParentOrderSelector
        parentOrders={parentOrders}
        selectedId={selectedOrderId}
        onSelect={handleSelect}
        onPrevious={handlePrevious}
        onNext={handleNext}
        isFirst={isFirst}
        isLast={isLast}
      />

      <ExecutionChart
        priceSeries={analysis.price_series}
        ourOrders={analysis.our_orders}
        tcaOrders={analysis.tca_orders}
        title={`Execution: ${analysis.parent_order.symbol} (${analysis.parent_order.side === 1 ? 'BUY' : 'SELL'})`}
      />

      <ProgressChart
        ourProgress={analysis.our_progress}
        tcaProgress={analysis.tca_progress}
        title="Cumulative Execution Progress"
      />
    </div>
  );
}
```

### Step 4: Add API Service Functions

Update `monitor-ui/src/services/api.ts`:
```typescript
export async function fetchParentOrders(runId: string) {
  const res = await fetch(`/api/analysis/${runId}/parent-orders`);
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function fetchAnalysis(parentOrderId: string) {
  const res = await fetch(`/api/analysis/${parentOrderId}`);
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}
```

### Step 5: Add Route

Update `monitor-ui/src/App.tsx`:
```typescript
import { ChildOrderAnalysis } from './pages/ChildOrderAnalysis';

function App() {
  return (
    <Routes>
      <Route path="/" element={<Dashboard />} />
      <Route path="/analysis/:runId" element={<ChildOrderAnalysis />} />
    </Routes>
  );
}
```

### Step 6: Add Link from Dashboard

Update `monitor-ui/src/pages/Dashboard.tsx` to add a link to the analysis page for completed runs.

---

## Running the Feature

### Backend

```bash
cd D:/GTHT/execution
D:/GTHT/optimal_execution/.venv/Scripts/activate
python -m monitor.server
```

Server starts on `http://localhost:8765`

### Frontend (dev mode)

```bash
cd D:/GTHT/execution/monitor-ui
npm run dev
```

Frontend dev server starts (check port in output, typically `http://localhost:5173`)

### Access

Navigate to: `http://localhost:5173/analysis/{run_id}`

---

## Testing

1. Run a backtest with child-order instrumentation enabled
2. Verify run appears in dashboard with "complete" status
3. Navigate to `/analysis/{run_id}`
4. Verify dropdown populates with parent orders
5. Verify charts render with price series and child orders
6. Test Previous/Next navigation
7. Verify TCA overlay appears when TCA data is available

---

## Troubleshooting

**"Run not found"**: Ensure run has status "complete" or "error" in monitor DB.

**"No child order data"**: Backtest was run before child-order instrumentation was added. Re-run backtest.

**"TCA data unavailable"**: TCA parquet files not found at `D:/tca_data/`. Check file paths.

**Charts not rendering**: Verify `react-plotly.js` is installed: `npm list react-plotly.js`

**404 on API endpoints**: Verify `analysis_router` is registered in `server.py`.
