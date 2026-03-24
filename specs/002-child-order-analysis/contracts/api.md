# API Contracts: Child-Order Analysis

**Version**: 1.0
**Date**: 2026-03-23
**Feature**: Completed Backtest Child-Order Analysis
**Branch**: `002-child-order-analysis`

---

## Overview

This document defines the REST API endpoints for the child-order analysis feature. All endpoints are added to the existing FastAPI monitor server (`monitor/server.py`).

**Base URL**: `http://localhost:8765` (configurable via `MONITOR_PORT`)

---

## Endpoint: List Parent Orders

### GET /api/analysis/{run_id}/parent-orders

**Purpose**: Retrieve all parent orders for a completed backtest run, for display in the dropdown selector.

**Path Parameters**:
| Name | Type | Required | Description |
|------|------|----------|-------------|
| `run_id` | `string` | ✅ | The run ID to fetch parent orders for |

**Query Parameters**:
| Name | Type | Required | Default | Description |
|------|------|----------|---------|-------------|
| `task_id` | `string` | ❌ | — | Filter to parent orders from a specific worker task. If omitted, returns orders from all tasks in the run. |

**Response**: `ParentOrderListResponse` (HTTP 200)

```json
{
  "parent_orders": [
    {
      "parent_order_id": "SZ.300815_1_13:00:00",
      "symbol": "SZ.300815",
      "side": 1,
      "total_qty": 3800,
      "start_time": "2025-12-19T13:00:00.000000",
      "end_time": "2025-12-19T14:30:00.000000",
      "run_id": "run_a1b2c3d4",
      "trade_date": "20251219",
      "task_id": "task_run_a1b2c3d4_20251219_12345"
    }
  ],
  "run_id": "run_a1b2c3d4",
  "run_status": "complete",
  "total_count": 1
}
```

**Error Responses**:
| Status | Condition |
|--------|-----------|
| 404 | Run not found: `{"detail": "Run not found"}` |
| 400 | Run is not in a terminal state (active/stale): `{"detail": "Run is not completed"}` |

**Implementation Notes**:
- Parent orders are extracted from result YAML files (`results/{version}/results_{date}.yaml`)
- Join with task metadata from monitor DB to get `task_id`
- Only runs with status "complete" or "error" are allowed
- Orders should be sorted by `start_time` ascending for intuitive prev/next navigation

---

## Endpoint: Get Parent Order Analysis

### GET /api/analysis/{parent_order_id}

**Purpose**: Retrieve complete analysis data for a selected parent order, including price series, child orders, and execution progress.

**Path Parameters**:
| Name | Type | Required | Description |
|------|------|----------|-------------|
| `parent_order_id` | `string` | ✅ | The parent order ID to analyze (e.g., "SZ.300815_1_13:00:00") |

**Query Parameters**:
| Name | Type | Required | Default | Description |
|------|------|----------|---------|-------------|
| `include_tca` | `boolean` | ❌ | `true` | If false, skip TCA data loading (faster response) |
| `tca_tolerance_sec` | `integer` | ❌ | `5` | Fuzzy time matching tolerance in seconds |
| `price_sample_sec` | `number` | ❌ | `1.0` | Price series sampling interval in seconds (to reduce payload size) |

**Response**: `AnalysisResponse` (HTTP 200)

```json
{
  "parent_order": {
    "parent_order_id": "SZ.300815_1_13:00:00",
    "symbol": "SZ.300815",
    "side": 1,
    "total_qty": 3800,
    "start_time": "2025-12-19T13:00:00.000000",
    "end_time": "2025-12-19T14:30:00.000000",
    "run_id": "run_a1b2c3d4",
    "trade_date": "20251219",
    "task_id": "task_run_a1b2c3d4_20251219_12345"
  },
  "price_series": [
    {
      "timestamp": "2025-12-19T13:00:00.000000",
      "price": 21.98,
      "bid_price": 21.97,
      "ask_price": 21.99,
      "volume": 1500
    }
  ],
  "our_orders": [
    {
      "cl_id": "0",
      "parent_order_id": "SZ.300815_1_13:00:00",
      "symbol": "SZ.300815",
      "side": 1,
      "volume": 500,
      "price": 21.98,
      "submit_time": "2025-12-19T13:00:30.000000",
      "fill_status": "filled",
      "filled_volume": 500,
      "filled_turnover": 10990.0,
      "is_ours": true
    }
  ],
  "tca_orders": [
    {
      "cl_id": "tca_001",
      "parent_order_id": "SZ.300815_1_13:00:00",
      "symbol": "SZ.300815",
      "side": 1,
      "volume": 1500,
      "price": 21.97,
      "submit_time": "2025-12-19T13:01:00.000000",
      "fill_status": "filled",
      "filled_volume": 1500,
      "filled_turnover": 32955.0,
      "is_ours": false
    }
  ],
  "our_progress": [
    {
      "timestamp": "2025-12-19T13:00:30.000000",
      "cumulative_qty": 500,
      "cumulative_pct": 13.16,
      "is_ours": true
    }
  ],
  "tca_progress": [
    {
      "timestamp": "2025-12-19T13:01:00.000000",
      "cumulative_qty": 1500,
      "cumulative_pct": 39.47,
      "is_ours": false
    }
  ],
  "has_tca_data": true,
  "tca_unavailable_reason": null,
  "fuzzy_match_tolerance_sec": 5
}
```

**Error Responses**:
| Status | Condition |
|--------|-----------|
| 404 | Parent order not found: `{"detail": "Parent order not found"}` |
| 503 | TCA data unavailable (if `include_tca=true` but TCA files missing): Response still returns 200 with `has_tca_data: false` |

**Implementation Notes**:
- Price series loaded from HDB for the time window `[start_time, end_time]`
- Our child orders loaded from `results/{version}/child_orders_{trade_date}.parquet`
- TCA child orders loaded from `D:/tca_data/tca_{trade_date}.paquet` with fuzzy matching
- Progress series computed by aggregating child order fills over time
- Response may be large (100KB-1MB depending on order count); consider gzip compression

---

## Endpoint: Health Check

### GET /health

**Purpose**: Check if the monitor server is running (existing endpoint, documented for completeness).

**Response** (HTTP 200):
```json
{
  "status": "ok"
}
```

---

## CORS and Authentication

**CORS**: No special CORS requirements beyond existing dashboard configuration.

**Authentication**: Not required — server runs locally.

---

## Response Format Conventions

1. **Snake case**: All JSON field names use snake_case (Python convention)
2. **ISO-8601 timestamps**: All datetime strings use ISO-8601 format with microseconds
3. **Nullable fields**: `null` for optional fields that are unavailable (e.g., `tca_orders` when TCA data missing)
4. **Empty arrays**: Return `[]` for empty lists, not `null`

---

## Error Handling

All errors follow FastAPI's default error format:
```json
{
  "detail": "Human-readable error message"
}
```

Custom exception handler (if needed):
```python
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

@app.exception_handler(ValueError)
async def value_error_handler(request: Request, exc: ValueError):
    return JSONResponse(
        status_code=400,
        content={"detail": str(exc)}
    )
```

---

## Rate Limiting

**Not required** — single-user local analysis tool.

---

## OpenAPI Schema

Endpoints will auto-document in FastAPI's OpenAPI schema at `/docs` and `/openapi.json`.

**Tags**: All new endpoints should be tagged with `["analysis"]` for grouping:
```python
@router.get("/api/analysis/{run_id}/parent-orders", tags=["analysis"])
async def list_parent_orders(run_id: str) -> ParentOrderListResponse:
    ...
```

---

## Testing Checklist

- [ ] `GET /api/analysis/{run_id}/parent-orders` returns 404 for non-existent run
- [ ] `GET /api/analysis/{run_id}/parent-orders` returns 400 for active (non-terminal) run
- [ ] `GET /api/analysis/{run_id}/parent-orders` returns empty array for run with no parent orders
- [ ] `GET /api/analysis/{parent_order_id}` returns 404 for non-existent parent order
- [ ] `GET /api/analysis/{parent_order_id}` returns `has_tca_data: false` when TCA files missing
- [ ] `GET /api/analysis/{parent_order_id}` includes TCA orders when available
- [ ] `GET /api/analysis/{parent_order_id}` respects `include_tca=false` query param
- [ ] Parent orders are sorted by `start_time` ascending
- [ ] Fuzzy time matching correctly associates TCA orders within tolerance window
