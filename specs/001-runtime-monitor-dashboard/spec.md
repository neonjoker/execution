# Feature Specification: Runtime Monitoring Dashboard

**Feature Branch**: `001-runtime-monitor-dashboard`
**Created**: 2026-03-23
**Status**: Draft
**Input**: User description: "We need a first-version runtime monitoring system for this execution-strategy repository."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Live Run Visibility (Priority: P1)

A researcher has just launched a multi-date backtest with 4 parallel workers.
They open the dashboard in a browser and immediately see a live table showing each
active worker process: the strategy version it is running, the trade date, any orders
tag, and whether it is still alive via a heartbeat indicator. They can tell at a glance
which runs are in progress, which have completed, and which may have stalled.

**Why this priority**: Without this, users have no observable view into a running
backtest; they must tail log files across multiple terminal windows. This single view
delivers the core monitoring value independently.

**Independent Test**: Launch two or more parallel worker processes that emit structured
heartbeat events. Open the dashboard. Confirm each process appears as a row with
correct version, date, tag, and a "live" heartbeat indicator. No other stories need
to be implemented.

**Acceptance Scenarios**:

1. **Given** two worker processes running with different trade dates, **When** the
   dashboard is opened, **Then** both appear as separate rows with distinct trade-date
   and process-identity fields.
2. **Given** a running process has not emitted a heartbeat for more than 30 seconds,
   **When** the user views the dashboard, **Then** that row's heartbeat indicator
   shows a "stale" state, visually distinct from active rows.
3. **Given** a process completes and exits, **When** the dashboard refreshes, **Then**
   the completed row is retained and marked as finished rather than disappearing.

---

### User Story 2 - Execution Progress Within a Session (Priority: P2)

During a live trading session or single-date backtest, a researcher watches the
dashboard to see how many parent orders have been completed versus how many remain.
The dashboard shows a progress indicator per active run so they can detect whether
execution is falling behind the expected schedule.

**Why this priority**: Progress visibility is the second-most valuable signal after
"is it running." It lets researchers catch problems mid-run rather than discovering
them only in the post-run evaluation report.

**Independent Test**: Run a single-date backtest while the dashboard is open. Confirm
that the completed-order count and total-order count update during the run and the
progress indicator reflects the ratio.

**Acceptance Scenarios**:

1. **Given** a run has 100 parent orders and 40 are completed, **When** the dashboard
   is viewed, **Then** it shows 40 completed out of 100 (or equivalent 40%) for
   that run.
2. **Given** no parent orders have been filled yet, **When** the dashboard loads,
   **Then** progress shows 0 completed rather than an error or blank.
3. **Given** all parent orders are completed, **When** the dashboard updates, **Then**
   the run progress shows 100% and the run status transitions to "complete."

---

### User Story 3 - Strategy Integration Contract (Priority: P3)

A developer building a new execution strategy (e.g., VWAP-weighted) consults the
integration contract document. By emitting the documented structured events from their
strategy, their new strategy appears in the dashboard alongside the existing TWAP
strategy — without any dashboard code changes required.

**Why this priority**: The integration contract is what makes the monitoring system
reusable. Without it, every new strategy would require bespoke dashboard work.

**Independent Test**: Write a minimal stub strategy that emits only the required
structured events (start, heartbeat, order-completed, shutdown). Run it alongside
`twap_strategy.py`. Confirm both appear correctly in the dashboard with no dashboard
modifications.

**Acceptance Scenarios**:

1. **Given** the integration contract document exists, **When** a developer implements
   only the required events from it, **Then** their strategy appears correctly in the
   dashboard with no dashboard code changes.
2. **Given** a strategy emits events using the canonical structured format, **When**
   the dashboard receives them, **Then** it displays all required fields (version,
   date, tag, heartbeat, progress) correctly.
3. **Given** a strategy uses only the log-based compatibility path, **When** the
   dashboard processes those logs, **Then** it degrades gracefully and shows partial
   information rather than an error.

---

### User Story 4 - Historical Run Review (Priority: P4)

After a backtest has completed, a researcher opens the dashboard to review a summary
of runs from the current session: which versions ran, on which dates, final completion
counts, and whether each run ended normally or with errors — without opening individual
result YAML files.

**Why this priority**: Post-run review completes the monitoring workflow and is useful
for overnight batch runs. Lower priority because it adds no live value.

**Independent Test**: Run a complete backtest end-to-end and open the dashboard after
all workers exit. Confirm completed runs are listed with final status, version, date,
and order counts.

**Acceptance Scenarios**:

1. **Given** a backtest of 3 dates completed normally, **When** the dashboard is
   opened after all processes exit, **Then** 3 completed entries are shown with their
   final order completion counts.
2. **Given** one run exited with an error, **When** the dashboard is reviewed,
   **Then** that entry is visually distinguished from successful runs.

---

### Edge Cases

- What happens when a worker process is killed abruptly (no shutdown event)? The
  dashboard must detect the missing heartbeat and mark the run as stale/lost.
- What happens when two workers run the same version + date with different tags? Both
  must appear as distinct rows identified by process identity.
- What happens when the dashboard server starts after workers are already mid-run? It
  should reconstruct current state from the event stream backlog rather than missing
  in-flight runs.
- What happens when a worker emits a malformed event? The dashboard must skip it
  without crashing and continue processing subsequent events.
- What happens when no runs are active? The dashboard should show an empty state
  rather than an error.

---

## Requirements *(mandatory)*

### Functional Requirements

**Run Visibility**

- **FR-001**: The dashboard MUST display each active and recently completed strategy
  run as a distinct entry, identified by: strategy version, trade date, orders tag
  (if any), and process identity.
- **FR-002**: The dashboard MUST show a heartbeat health indicator per run that
  transitions to a "stale" state when no heartbeat has been received within a
  configurable threshold (default: 30 seconds).
- **FR-003**: The dashboard MUST distinguish between run states: active, complete,
  stale (missed heartbeat), and error-exited.

**Execution Progress**

- **FR-004**: The dashboard MUST show, per active run, the count of completed parent
  orders and total parent orders for that run.
- **FR-005**: The dashboard MUST update progress information without requiring a manual
  page refresh (auto-refresh interval ≤ 5 seconds or push-based updates).

**Multi-Worker Support**

- **FR-006**: When multiple worker processes run concurrently, each worker MUST appear
  as a separate entry; workers MUST NOT be merged into a single row.
- **FR-007**: The dashboard MUST be usable while workers are running; it MUST NOT
  require all workers to finish before displaying data.

**Integration Contract**

- **FR-008**: The system MUST define and document a structured event schema that any
  strategy in this repository can emit to integrate with the dashboard.
- **FR-009**: Structured events MUST be the canonical integration path; log-based
  compatibility parsing MUST be supported as a secondary fallback only.
- **FR-010**: A new strategy that emits only the required structured events MUST
  appear correctly in the dashboard without any dashboard code changes.

**Historical View**

- **FR-011**: Completed run entries MUST be retained in the dashboard view for at
  least the duration of the current monitoring session (until dashboard server
  restart).

**Resilience**

- **FR-012**: The dashboard MUST continue operating when individual worker processes
  crash or emit malformed events.
- **FR-013**: If the dashboard server starts after workers are already running, it
  MUST reconstruct run state from available event history rather than only showing
  events received after startup.

### Key Entities

- **Run**: A single execution of a strategy for one trade date. Identified by
  (version, date, tag, process-id). Has a state (active / complete / stale / error),
  last-heartbeat timestamp, and order progress (completed count, total count).
- **Event**: A structured message emitted by a strategy process. Required types:
  run-start, heartbeat, order-completed, run-end, error. Each event carries the run
  identity fields and a type-appropriate payload.
- **Integration Contract**: The published specification of required event types,
  fields, and emission points that strategy implementations must satisfy to integrate
  with the dashboard. It is the normative reference for all future strategy authors.

### Assumptions

- The dashboard is accessed by researchers on the same local machine or LAN; no
  user authentication is required for this first version.
- The number of concurrent workers is ≤ 16 (consistent with `run_backtest.py`
  worker limits).
- Data retention beyond the current monitoring session is out of scope for v1; a
  future version may add persistence to disk.
- The dashboard server is started manually before or during a backtest run;
  auto-launch integration with `run_backtest.py` is a future enhancement.
- Run identity uses process ID + start timestamp to disambiguate workers running
  the same version+date+tag (edge case for retries).

---

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A researcher can determine the live status of all active runs within
  5 seconds of opening the dashboard, without opening any terminal window or log file.
- **SC-002**: The completed vs. total parent order count for an active run updates
  within 5 seconds of the strategy emitting an order-completion event.
- **SC-003**: A worker process whose heartbeat goes missing is marked stale on the
  dashboard within 35 seconds of the last heartbeat (30-second threshold + one
  refresh cycle).
- **SC-004**: A new strategy that follows the integration contract document appears
  correctly on the dashboard on the first attempt, requiring zero dashboard code
  changes.
- **SC-005**: The dashboard remains fully operational when one of N concurrent workers
  exits unexpectedly; the remaining workers' data continues to update normally.
- **SC-006**: A developer reading only the integration contract document can implement
  the required structured events in a new strategy without reading any dashboard
  source code.
