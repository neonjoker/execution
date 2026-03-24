# Implementation Plan: Completed Backtest Child-Order Analysis

**Branch**: `002-child-order-analysis` | **Date**: 2026-03-23 | **Spec**: [spec.md](./spec.md)
**Input**: Feature specification for post-run child-order analysis subpage with parent order navigation, execution charts, and TCA comparison.

## Summary

Build a completed-backtest analysis subpage extending the existing monitor dashboard stack. Users select a parent order from a dropdown (with Previous/Next navigation), then view two Plotly charts: (1) price path with our child orders and optional TCA overlay, and (2) cumulative execution progress vs TCA. Backend assembles analysis payloads including fuzzy time matching for TCA; frontend renders interactive charts with hover tooltips.

## Technical Context

**Language/Version**: Python 3.x (matching `../optimal_execution/.venv/`), Node.js 20+ for frontend
**Primary Dependencies**: FastAPI, uvicorn, pydantic, aiosqlite (backend); React 18, TypeScript, Vite, react-plotly.js (frontend)
**Storage**: SQLite (`monitor/monitor.db`) for run/task metadata; YAML result files (`results/{version}/results_{date}.yaml`) for backtest outputs
**Testing**: pytest (backend), npm test (frontend) - TBD
**Target Platform**: Local backtest analysis dashboard (Windows/Linux)
**Project Type**: Web application (backend API + frontend SPA)
**Performance Goals**: Page load <3s, chart refresh <1s, tooltip response <500ms
**Constraints**: Must reuse existing monitor backend/frontend structure; no live-streaming required for this feature
**Scale/Scope**: Single-user analysis tool; hundreds of child orders per parent order max

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

This feature is a **dashboard extension**, not a strategy iteration. Articles I-IX of the constitution apply to strategy specs (TWAP algorithm changes), not to monitoring/analysis tooling. The below gates are marked N/A as this feature does not modify strategy logic.

| Article | Gate | Status |
|---------|------|--------|
| I — Baseline-First | N/A — this is a dashboard feature, not a strategy spec | ✅ N/A |
| II — Template | N/A — not a strategy iteration | ✅ N/A |
| III — Eval Plan | N/A — this feature *displays* evaluation data, does not define strategy evaluation | ✅ N/A |
| IV — Environment | Uses same venv (`../optimal_execution/.venv/`) for backend | ✅ Pass |
| V — Versioning | N/A — not a strategy version | ✅ N/A |
| VI — Archival | N/A — not a strategy iteration | ✅ N/A |
| VII — README Rules | Compatible with existing dashboard architecture | ✅ Pass |
| VIII — Future README | No conflicts introduced | ✅ Pass |
| IX — Benchmark Delta | N/A — not a strategy change | ✅ N/A |

> **Constitution Applicability Note**: This feature extends the monitoring/analysis layer, not the strategy execution layer. It displays historical backtest results and TCA comparisons without modifying strategy logic, scheduling, or pricing. Constitution articles targeting strategy iterations (I, II, III, V, VI, IX) do not apply.

## Project Structure

### Documentation (this feature)

```text
specs/002-child-order-analysis/
├── plan.md              # This file
├── research.md          # Phase 0 output
├── data-model.md        # Phase 1 output
├── quickstart.md        # Phase 1 output
├── contracts/           # Phase 1 output
└── tasks.md             # Phase 2 output
```

### Source Code

```text
execution/
├── monitor/
│   ├── router/
│   │   ├── analysis.py     # NEW: /api/analysis/{run_id}/parent-orders, /api/analysis/{parent_order_id}
│   │   ├── runs.py         # EXISTING
│   │   ├── tasks.py        # EXISTING
│   │   └── events.py       # EXISTING
│   ├── services/
│   │   ├── analysis_service.py  # NEW: parent-order analysis assembly, TCA fuzzy matching
│   │   └── tca_service.py       # NEW: TCA data loading (optional)
│   ├── models.py           # EXTEND: AnalysisResponse, ParentOrderSummary models
│   ├── db.py               # EXTEND: parent-order query helpers if needed
│   └── server.py           # EXTEND: mount analysis router
│
├── monitor-ui/
│   ├── src/
│   │   ├── pages/
│   │   │   ├── Dashboard.tsx        # EXISTING: add link to analysis page
│   │   │   └── ChildOrderAnalysis.tsx  # NEW: main analysis page
│   │   ├── components/
│   │   │   ├── RunTable.tsx         # EXISTING
│   │   │   ├── ParentOrderSelector.tsx  # NEW: dropdown + prev/next controls
│   │   │   ├── ExecutionChart.tsx       # NEW: Plotly price + order chart
│   │   │   └── ProgressChart.tsx        # NEW: Plotly cumulative progress chart
│   │   └── services/
│   │       ├── api.ts             # EXTEND: add fetchAnalysis endpoints
│   │       └── ws.ts              # EXISTING (unchanged)
│   └── package.json               # EXTEND: add react-plotly.js, plotly.js
```

**Structure Decision**: Backend extends existing `monitor/` package with new `router/analysis.py` and `services/` directory. Frontend adds new page + components under existing `monitor-ui/src/` structure. No separate projects created — follows existing web application pattern.

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| None — Constitution N/A | This is a dashboard feature, not a strategy iteration | N/A |

---

## Phase 0: Research & Discovery

**Goal**: Resolve all unknowns about data sources, TCA availability, and integration patterns.

### Research Tasks

1. **Data Source Discovery**: Where are child-order records stored post-backtest?
   - Investigate `results/*.yaml` structure for per-child-order data
   - Check if strategy emits child-order events to monitor DB
   - Determine if market data (price path) is logged or must be reconstructed

2. **TCA Data Integration**: What is the TCA data format and location?
   - Research `generate_parent_orders.py` TCA loading logic
   - Identify TCA child-order parquet schema
   - Define fuzzy time matching tolerance (spec suggests ±5 seconds)

3. **Frontend Charting**: Best practices for Plotly time-series with large datasets
   - Evaluate `react-plotly.js` performance with hundreds of scatter points
   - Research tooltip customization patterns
   - Identify downsampling strategies if needed

4. **API Design Patterns**: Review existing `/api/runs` patterns for consistency
   - Match response envelope format `{ data: ... }` or `{ runs: [...] }`
   - Follow existing error handling patterns (HTTPException, status codes)

### Deliverables

- `research.md` with findings and resolved decisions
- Data source documentation for child orders, market data, TCA
- API endpoint contract drafts

---

## Phase 1: Design & Contracts

**Goal**: Define data models, API contracts, and component architecture.

### Design Tasks

1. **Data Models** (`data-model.md`):
   - `ParentOrderSummary`: id, symbol, side, total_qty, start_time, end_time, run_id
   - `ChildOrderRecord`: id, parent_id, symbol, side, qty, price, time, fill_status
   - `TcaChildOrder`: matching fields + source indicator
   - `AnalysisResponse`: parent metadata, price_series[], our_orders[], tca_orders[], progress_series[]

2. **API Contracts** (`contracts/`):
   - `GET /api/analysis/{run_id}/parent-orders` → `{ parent_orders: ParentOrderSummary[] }`
   - `GET /api/analysis/{parent_order_id}` → `AnalysisResponse`
   - Error responses: 404 (not found), 400 (invalid run_id), 503 (TCA unavailable)

3. **Component Contracts**:
   - `ParentOrderSelector`: props `{ parentOrders, selectedId, onSelect, onPrevious, onNext, isFirst, isLast }`
   - `ExecutionChart`: props `{ priceSeries, ourOrders, tcaOrders, timeWindow }`
   - `ProgressChart`: props `{ ourProgress, tcaProgress, timeWindow }`

4. **Quickstart** (`quickstart.md`):
   - Backend setup: new service files, router registration
   - Frontend setup: `npm install react-plotly.js plotly.js`, new component files
   - Route wiring: add analysis link to Dashboard, define `/analysis/:runId` route

### Deliverables

- `data-model.md` with Pydantic model definitions
- `contracts/api.md` with OpenAPI-style endpoint specs
- `quickstart.md` with setup instructions

---

## Phase 2: Implementation Tasks

**Goal**: Generate `tasks.md` with dependency-ordered implementation tasks.

### Backend Tasks

1. Create `monitor/services/analysis_service.py` — core analysis assembly logic
2. Create `monitor/services/tca_service.py` — optional TCA loading + fuzzy matching
3. Create `monitor/router/analysis.py` — FastAPI router with endpoints
4. Extend `monitor/server.py` — mount analysis router
5. Add integration tests for analysis service

### Frontend Tasks

1. Install dependencies: `react-plotly.js`, `plotly.js`
2. Create `ParentOrderSelector` component
3. Create `ExecutionChart` component
4. Create `ProgressChart` component
5. Create `ChildOrderAnalysis` page
6. Wire route in `App.tsx` and Dashboard link
7. Extend `api.ts` with fetch functions

### Validation Tasks

1. Test with completed run lacking TCA data → verify "TCA unavailable" indicator
2. Test with completed run having TCA data → verify overlay rendering
3. Test navigation (first/last/middle parent orders)
4. Test hover tooltips on all chart markers
5. Test fuzzy time matching edge cases

---

## Phase Completion Status

### Phase 0: Research & Discovery ✅ COMPLETED

All research tasks completed. Key findings documented in `research.md`:

- **Child-order data**: NOT currently persisted — requires new instrumentation in `twap_strategy.py`
- **Market data**: Available from HDB (`D:/hdb_data`), load post-hoc for analysis window
- **TCA data**: Parquet files at `D:/tca_data/tca_{date}.paquet` with parent-child linkage via `algo_inst_id`
- **Fuzzy matching**: ±5 seconds tolerance recommended
- **API patterns**: Follow existing `/api/runs` conventions

### Phase 1: Design & Contracts ✅ COMPLETED

All design artifacts created:

- `data-model.md` — Pydantic models and TypeScript interfaces for all entities
- `contracts/api.md` — OpenAPI-style endpoint specifications with examples
- `quickstart.md` — Step-by-step setup guide for backend and frontend
- Agent context updated via `update-agent-context.ps1`

### Phase 2: Implementation Tasks ⏳ PENDING

Next: Run `/speckit.tasks` to generate `tasks.md` with dependency-ordered implementation tasks.

---

## Artifacts Generated

| File | Purpose |
|------|---------|
| `plan.md` | This implementation plan |
| `research.md` | Phase 0 research findings and decisions |
| `data-model.md` | Phase 1 data model definitions |
| `contracts/api.md` | Phase 1 API endpoint contracts |
| `quickstart.md` | Phase 1 setup and integration guide |
| `checklists/requirements.md` | Specification quality checklist (all items passed) |

---

## Next Steps

Proceed to `/speckit.tasks` to generate the actionable task list for implementation.
