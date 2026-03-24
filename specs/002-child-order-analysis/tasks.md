# Tasks: Completed Backtest Child-Order Analysis

**Input**: Design documents from `/specs/002-child-order-analysis/`
**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/api.md, quickstart.md

**Tests**: NOT included - this feature prioritizes rapid implementation. Tests can be added in a follow-up phase.

**Organization**: Tasks are grouped by user story to enable independent implementation and testing of each story.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: Which user story this task belongs to (e.g., [US1], [US2], [US3])
- Include exact file paths in descriptions

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Project initialization and dependency installation

- [X] T001 Install frontend Plotly dependencies: `cd monitor-ui && npm install react-plotly.js plotly.js`
- [X] T002 [P] Install backend pandas/pyarrow if not present: `pip install pandas pyarrow`
- [X] T003 Verify existing monitor dashboard runs: `python -m monitor.server` and `npm run dev`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Core data models and extensions that MUST be complete before ANY user story can be implemented

**⚠️ CRITICAL**: No user story work can begin until this phase is complete

- [X] T004 [P] Extend `ParentOrderSummary` model in `monitor/models.py` with fields: parent_order_id, symbol, side, total_qty, start_time, end_time, run_id, trade_date, task_id
- [X] T005 [P] Extend `ChildOrderRecord` model in `monitor/models.py` with fields: cl_id, parent_order_id, symbol, side, volume, price, submit_time, fill_status, filled_volume, filled_turnover, is_ours
- [X] T006 [P] Add `PriceTick` model in `monitor/models.py` with fields: timestamp, price, bid_price, ask_price, volume
- [X] T007 [P] Add `ExecutionProgressPoint` model in `monitor/models.py` with fields: timestamp, cumulative_qty, cumulative_pct, is_ours
- [X] T008 [P] Add `AnalysisResponse` model in `monitor/models.py` with fields: parent_order, price_series, our_orders, tca_orders, our_progress, tca_progress, has_tca_data, tca_unavailable_reason, fuzzy_match_tolerance_sec
- [X] T009 [P] Add `ParentOrderListResponse` model in `monitor/models.py` with fields: parent_orders, run_id, run_status, total_count
- [X] T010 Extend TypeScript types in `monitor-ui/src/types.ts` with all model interfaces from data-model.md
- [X] T011 Create `monitor/services/` directory for analysis services

**Checkpoint**: Foundation ready — user story implementation can now begin in parallel

---

## Phase 3: User Story 1 - Select and Navigate Parent Orders (Priority: P1) 🎯 MVP

**Goal**: Enable users to select a parent order from a dropdown and navigate between orders using Previous/Next buttons.

**Independent Test**: User can open the analysis page for a completed run, see a dropdown populated with parent orders, select one, and navigate to previous/next orders with buttons that disable at boundaries.

### Implementation for User Story 1

- [X] T012 [P] [US1] Create `monitor/services/analysis_service.py` with `get_parent_orders_for_run()` function that loads results YAML, joins with task metadata, and returns `List[ParentOrderSummary]`
- [X] T013 [P] [US1] Create `monitor/router/analysis.py` with FastAPI router and `GET /api/analysis/{run_id}/parent-orders` endpoint returning `ParentOrderListResponse`
- [X] T014 [US1] Register analysis router in `monitor/server.py` by adding `from monitor.router import analysis as analysis_router` and `app.include_router(analysis_router.router)`
- [X] T015 [P] [US1] Create `monitor-ui/src/components/ParentOrderSelector.tsx` with dropdown, Previous/Next buttons, disabled state handling, and synchronized selection
- [X] T016 [P] [US1] Add `fetchParentOrders(runId: string)` API function in `monitor-ui/src/services/api.ts`
- [X] T017 [US1] Create `monitor-ui/src/pages/ChildOrderAnalysis.tsx` page component with ParentOrderSelector integration, route params handling, and basic layout structure
- [X] T018 [US1] Add analysis route in `monitor-ui/src/App.tsx`: `<Route path="/analysis/:runId" element={<ChildOrderAnalysis />} />`
- [X] T019 [US1] Add link from Dashboard to analysis page for completed runs in `monitor-ui/src/components/RunTable.tsx`

**Checkpoint**: User Story 1 complete — users can select and navigate parent orders independently

---

## Phase 4: User Story 2 - View Child-Order Execution Chart with TCA Comparison (Priority: P2)

**Goal**: Display interactive Plotly chart with price path, our child orders, and optional TCA overlay with hover tooltips.

**Independent Test**: With a parent order selected, the page renders a chart showing price series and child-order markers; hovering shows price/time/quantity; TCA orders appear in different style when available; "TCA unavailable" message shows when no TCA data.

### Implementation for User Story 2

- [X] T020 [P] [US2] Create `monitor/services/tca_service.py` with `load_tca_child_orders()` function that loads parquet from `D:/tca_data/`, applies fuzzy time matching (±5 sec tolerance), and returns TCA child order dicts
- [X] T021 [US2] Extend `get_parent_order_analysis()` in `monitor/services/analysis_service.py` to load our child orders from parquet and call TCA service
- [X] T022 [P] [US2] Add HDB price loader function in `monitor/services/analysis_service.py` to load ticks from `D:/hdb_data/` for the parent order time window
- [X] T023 [US2] Extend `GET /api/analysis/{parent_order_id}` endpoint in `monitor/router/analysis.py` to return full `AnalysisResponse` with price_series, our_orders, tca_orders
- [X] T024 [P] [US2] Create `monitor-ui/src/components/ExecutionChart.tsx` with Plotly scattergl traces for price, our orders (blue circles), and TCA orders (red diamonds), hovertemplate for tooltips
- [X] T025 [US2] Integrate `ExecutionChart` into `ChildOrderAnalysis.tsx` page with analysis data binding
- [X] T026 [US2] Add `fetchAnalysis(parentOrderId: string, includeTca?: boolean, tcaToleranceSec?: number)` API function in `monitor-ui/src/services/api.ts`
- [X] T027 [US2] Add "TCA data unavailable" indicator in `ExecutionChart.tsx` when `tca_orders` is null or empty

**Checkpoint**: User Story 2 complete — execution chart with TCA comparison renders correctly

---

## Phase 5: User Story 3 - View Execution Progress Chart (Priority: P3)

**Goal**: Display cumulative execution progress over time with optional TCA progress overlay.

**Independent Test**: With a parent order selected, a second chart shows cumulative fill percentage from 0% to 100% over time; TCA progress overlays when available; tooltips show timestamp and percentage.

### Implementation for User Story 3

- [X] T028 [P] [US3] Add `compute_progress_series()` function in `monitor/services/analysis_service.py` that aggregates child order fills into cumulative percentage over time for both our orders and TCA
- [X] T029 [US3] Extend `GET /api/analysis/{parent_order_id}` response to include `our_progress` and `tca_progress` arrays
- [X] T030 [P] [US3] Create `monitor-ui/src/components/ProgressChart.tsx` with Plotly line charts for our progress (solid blue) and TCA progress (dashed red), y-axis 0-100%, hovertemplate for tooltips
- [X] T031 [US3] Integrate `ProgressChart` into `ChildOrderAnalysis.tsx` below `ExecutionChart` with analysis data binding
- [X] T032 [US3] Add "TCA data unavailable" indicator in `ProgressChart.tsx` when `tca_progress` is null or empty

**Checkpoint**: User Story 3 complete — progress chart with TCA comparison renders correctly

---

## Phase 6: Polish & Cross-Cutting Concerns

**Purpose**: Final integration, validation, and documentation

- [ ] T033 [P] Test full workflow: run backtest → complete run → navigate to `/analysis/{runId}` → select parent order → verify charts render
- [ ] T034 Test navigation at boundaries: verify Previous button disabled at first order, Next button disabled at last order
- [ ] T035 Test TCA unavailable scenario: verify "TCA data unavailable" messages appear in both charts
- [ ] T036 [P] Validate API endpoints at `/docs` — verify OpenAPI schema shows `/api/analysis` endpoints with correct request/response types
- [X] T037 [P] Update `quickstart.md` with any gaps found during implementation
- [X] T038 [P] Add error boundary handling in `ChildOrderAnalysis.tsx` for 404/500 errors
- [X] T039 Performance check: verify chart render time <1s for parent orders with 100+ child orders (use `scattergl` not `scatter`)
- [X] T040 [P] Code cleanup: remove unused imports, add docstrings to new service functions, verify TypeScript strict mode passes

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: No dependencies — can start immediately
- **Foundational (Phase 2)**: Depends on Setup completion — **BLOCKS all user stories**
- **User Stories (Phases 3-5)**: All depend on Foundational phase completion
  - User stories can proceed in parallel after Foundational (if staffed)
  - Or sequentially in priority order (P1 → P2 → P3)
- **Polish (Phase 6)**: Depends on all user stories being complete

### User Story Dependencies

- **User Story 1 (P1)**: Can start after Foundational (Phase 2) — No dependencies on other stories
- **User Story 2 (P2)**: Can start after Foundational (Phase 2) — Depends on T20 (TCA service) but independently testable
- **User Story 3 (P3)**: Can start after Foundational (Phase 2) — Depends on T28 (progress computation) but independently testable

### Within Each User Story

- Models before services
- Services before endpoints
- Backend before frontend integration
- Core implementation before integration

### Parallel Opportunities

- **Phase 1**: T002 (pip install) and T003 (verify dashboard) can run in parallel with T001 (npm install)
- **Phase 2**: T004-T010 (all model additions) can run in parallel — different sections of same file, merge carefully
- **After Phase 2**: All three user stories can start in parallel if team capacity allows:
  - Developer A: User Story 1 (T012-T019)
  - Developer B: User Story 2 (T020-T027)
  - Developer C: User Story 3 (T028-T032)
- **Within User Story 2**: T020 (TCA service) and T022 (HDB loader) can run in parallel

---

## Parallel Example: User Story 1

```bash
# Launch all frontend component tasks together after backend is ready:
# Developer A works on:
# - T015: ParentOrderSelector.tsx (component)
# - T017: ChildOrderAnalysis.tsx (page)
# Developer B works on:
# - T012: analysis_service.py (backend service)
# - T013: analysis.py (router)
```

---

## Parallel Example: User Story 2 & 3

```bash
# After Foundational phase:
# Team splits across stories:
# - Dev A: T020 (TCA service) + T021 (extend analysis service)
# - Dev B: T024 (ExecutionChart component) + T025 (integration)
# - Dev C: T028 (progress computation) + T030 (ProgressChart)
```

---

## Implementation Strategy

### MVP First (User Story 1 Only)

1. Complete Phase 1: Setup
2. Complete Phase 2: Foundational (CRITICAL — blocks all stories)
3. Complete Phase 3: User Story 1
4. **STOP and VALIDATE**: Test parent order selection and navigation independently
5. Deploy/demo if ready

### Incremental Delivery

1. Complete Setup + Foundational → Foundation ready
2. Add User Story 1 → Test independently → Deploy/Demo (MVP!)
3. Add User Story 2 → Test independently → Deploy/Demo
4. Add User Story 3 → Test independently → Deploy/Demo
5. Each story adds value without breaking previous stories

### Parallel Team Strategy

With multiple developers:

1. Team completes Setup + Foundational together
2. Once Foundational is done:
   - Developer A: User Story 1 (T012-T019)
   - Developer B: User Story 2 (T020-T027)
   - Developer C: User Story 3 (T028-T032)
3. Stories complete and integrate independently
4. Phase 6 (Polish) done together

---

## Task Summary

| Phase | Task Count | Description |
|-------|------------|-------------|
| Phase 1: Setup | 3 | Dependency installation, verification |
| Phase 2: Foundational | 8 | Data models, types, service directory |
| Phase 3: User Story 1 | 8 | Parent order selection and navigation |
| Phase 4: User Story 2 | 8 | Execution chart with TCA overlay |
| Phase 5: User Story 3 | 5 | Progress chart with TCA comparison |
| Phase 6: Polish | 8 | Integration testing, error handling, docs |
| **Total** | **40** | Full feature implementation |

### Independent Test Criteria

| User Story | Independent Test |
|------------|------------------|
| US1 | User can select parent order from dropdown and navigate with prev/next buttons |
| US2 | Chart renders with price + our orders + TCA (when available); hover shows details |
| US3 | Progress chart shows cumulative fill % over time with TCA comparison |

---

## Notes

- [P] tasks = different files, no dependencies within phase
- [Story] label maps task to specific user story for traceability
- Each user story should be independently completable and testable
- Commit after each task or logical group
- Stop at any checkpoint to validate story independently
- **Critical path**: Phase 2 (Foundational) must complete before any user story work begins
- **Child-order persistence**: Instrumentation added to `twap_strategy.py` — `_write_child_orders_parquet()` writes `results/{version}/child_orders_{date}.parquet` on backtest exit. Re-run backtests to generate child order data.
