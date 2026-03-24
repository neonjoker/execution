# Feature Specification: Completed Backtest Child-Order Analysis

**Feature Branch**: `002-child-order-analysis`
**Created**: 2026-03-23
**Status**: Draft
**Input**: Add a completed-backtest child-order analysis subpage to the dashboard for post-run analysis of child-order execution details.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Select and Navigate Parent Orders (Priority: P1)

As a quant researcher or trader, I want to select a specific parent order from a completed backtest run and navigate between parent orders, so that I can analyze the execution details of individual parent orders.

**Why this priority**: Parent order selection is the foundational capability - without it, no analysis can occur. This is the entry point to all child-order visualization features.

**Independent Test**: User can open the analysis page, see a dropdown populated with parent orders from the selected run, select one, and navigate to previous/next parent orders using buttons.

**Acceptance Scenarios**:

1. **Given** a completed backtest run is selected, **When** the user opens the analysis page, **Then** a dropdown shows all parent orders from that run with identifiable labels (e.g., symbol, side, size).
2. **Given** a parent order is selected, **When** the user clicks "Previous" or "Next" buttons, **Then** the dropdown updates to show the adjacent parent order and all charts refresh accordingly.
3. **Given** the first parent order is selected, **When** the user clicks "Previous", **Then** the button is disabled and no navigation occurs.
4. **Given** the last parent order is selected, **When** the user clicks "Next", **Then** the button is disabled and no navigation occurs.

---

### User Story 2 - View Child-Order Execution Chart with TCA Comparison (Priority: P2)

As a quant researcher, I want to see a chart showing our child-order placements against the stock price path, with optional TCA institutional order overlays, so that I can evaluate execution timing and quality.

**Why this priority**: Visual comparison of execution timing against market movement and institutional benchmarks is the core analytical value of this feature.

**Independent Test**: With a parent order selected, the page displays an interactive chart with price path and child-order markers that show details on hover.

**Acceptance Scenarios**:

1. **Given** a parent order is selected, **When** the chart loads, **Then** it displays the stock price path from parent order start to end time.
2. **Given** our child orders exist for the parent order, **When** displayed on the chart, **Then** each child order appears as a distinct marker showing placement time and price.
3. **Given** TCA child-order data is available for the parent order, **Then** TCA orders are displayed with a visually distinct style (different color/marker) from our orders.
4. **Given** TCA child-order data is NOT available, **Then** the chart displays a clear indicator (e.g., label or note) that TCA data is unavailable.
5. **When** hovering over any child-order marker, **Then** a tooltip shows order time, order price, and order quantity.
6. **Given** child-order volume visualization is enabled, **Then** marker size or an accompanying visual element reflects order volume.

---

### User Story 3 - View Execution Progress Chart (Priority: P3)

As a quant researcher, I want to see cumulative execution progress over time compared to TCA progress (when available), so that I can assess execution pacing and identify deviations from institutional benchmarks.

**Why this priority**: Progress tracking enables identification of execution pacing issues - whether we executed too fast/slow relative to benchmarks.

**Independent Test**: With a parent order selected, a second chart displays below the first showing cumulative fill percentage over time.

**Acceptance Scenarios**:

1. **Given** a parent order is selected, **When** the progress chart loads, **Then** it displays our cumulative execution percentage from 0% to 100% over the parent order time window.
2. **Given** TCA execution data is available, **Then** the TCA cumulative progress is displayed on the same chart for direct comparison.
3. **Given** TCA data is NOT available, **Then** the chart clearly indicates this and displays only our execution progress.
4. **When** hovering over the progress lines, **Then** tooltips show timestamp and cumulative fill percentage for both our execution and TCA (when available).

---

### Edge Cases

- **No child orders**: Parent order has zero child orders - charts display empty state with explanatory message.
- **TCA time mismatch**: TCA child orders exist but timestamps fall partially outside parent order window - apply fuzzy time matching (e.g., ±5 seconds) to associate related TCA orders.
- **Incomplete parent order**: Parent order did not reach 100% fill - progress chart ends at actual fill percentage with clear visual indication.
- **Multiple parent orders same symbol**: Dropdown labels must disambiguate (include symbol, side, start time, size).
- **Large number of child orders**: Charts must remain performant with hundreds of child-order markers (consider downsampling or aggregation if needed).

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: System MUST provide a dropdown selector populated with all parent orders from the selected completed backtest run.
- **FR-002**: System MUST provide "Previous" and "Next" buttons that navigate between parent orders and stay synchronized with the dropdown selection state.
- **FR-003**: System MUST display a Plotly chart showing the stock price path within the parent order's start-to-end time window.
- **FR-004**: System MUST overlay our child-order placement points on the price chart with distinct visual markers.
- **FR-005**: System MUST provide visual representation of child-order volume (via marker size or companion visual element).
- **FR-006**: System MUST display TCA child-order placement points with a visually distinct style when TCA data is available.
- **FR-007**: System MUST clearly indicate when TCA data is unavailable for the selected parent order.
- **FR-008**: System MUST display tooltips on hover showing order price, order time, and order quantity for all child-order markers.
- **FR-009**: System MUST display a second chart below the price chart showing cumulative execution progress over time.
- **FR-010**: System MUST overlay TCA cumulative execution progress on the progress chart when TCA data is available.
- **FR-011**: System MUST support fuzzy time matching (configurable tolerance, default ±5 seconds) for associating TCA child orders with parent orders.
- **FR-012**: System MUST operate exclusively on completed backtest data - the page must not be accessible or functional for active/in-progress runs.
- **FR-013**: System MUST disable navigation buttons appropriately when at the first or last parent order in the list.
- **FR-014**: System MUST handle parent orders with zero child orders by displaying an empty state with explanatory messaging.

### Key Entities *(include if feature involves data)*

- **Parent Order**: A high-level execution instruction representing an institutional order to be executed over time. Key attributes: unique identifier, symbol, side (buy/sell), total quantity, start time, end time, associated run ID.
- **Child Order**: A sub-order created by the execution strategy to fulfill part of a parent order. Key attributes: unique identifier, parent order reference, symbol, side, quantity, placement time, placement price, fill status, fill time.
- **TCA Child Order**: Institutional child-order data from Transaction Cost Analysis records, used as a benchmark for execution quality. Key attributes: unique identifier, parent order reference, symbol, side, quantity, placement time, placement price.
- **Execution Progress**: Cumulative fill percentage of a parent order over time, tracked at each child-order completion event.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Users can select any parent order from a completed run and view its child-order analysis within 3 seconds of page load.
- **SC-002**: Users can navigate between adjacent parent orders using Previous/Next buttons with chart refresh completing in under 1 second.
- **SC-003**: 95% of child-order markers display accurate tooltip information (time, price, quantity) on hover within 500ms.
- **SC-004**: Users can visually distinguish between our child orders and TCA child orders on the chart 100% of the time when both are present.
- **SC-005**: System correctly identifies and displays "TCA data unavailable" state 100% of the time when no matching TCA records exist.
- **SC-006**: Fuzzy time matching successfully associates TCA child orders with our parent orders 90%+ of the time when timestamps are within ±5 seconds.
- **SC-007**: Users can complete a full analysis workflow (select run → select parent → review charts → navigate to adjacent parent → review charts) with 100% task completion rate on first attempt.

### Assumptions

- Parent order and child order data is already persisted in the monitor database from completed backtest runs.
- TCA data, when available, is stored in a queryable format accessible to the backend API.
- The existing dashboard routing structure can accommodate a new subpage route.
- Plotly is already available as a charting library in the frontend (or can be added as a dependency).

### Out of Scope

- Live monitoring of in-progress backtest runs (this is post-run analysis only).
- Modifying or re-running backtests from the analysis page.
- Exporting charts or data to external formats.
- Statistical analysis or automated insights generation.
