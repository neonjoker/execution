# Tasks: Adaptive TWAP v1.4 — Repair Loop Closure

**Input**: Design documents from `/specs/006-adaptive-twap-v14-repair/`
**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/module-contracts.md, quickstart.md

**Tests**: Not explicitly requested in the feature specification. Test tasks are omitted.

**Organization**: Tasks are grouped by user story to enable independent implementation and testing of each story.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: Which user story this task belongs to (e.g., US1, US2, US3, US4)
- Exact file paths included in descriptions

## Path Conventions

```text
execution/
├── config/strategy.yaml
├── features/state_builder.py
├── strategy/execution_mode.py
├── strategy/action_scorer.py
├── twap_strategy.py
├── training/validate_decision_log.py
├── training/analyze_repair_prior.py        # NEW
├── training/analyze_trigger_penetration.py  # MODIFY
├── training/analyze_pending_reprice.py      # NEW
└── results/v1.4/                            # NEW
```

---

## Phase 1: Setup

**Purpose**: Version bump, results directory, config snapshot

- [X] T001 Create `results/v1.4/` output directory
- [X] T002 Update `version` field from `v1.3_stoploss` to `v1.4` in `config/strategy.yaml`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Fill tracker infrastructure that US1-US4 all depend on

**CRITICAL**: User stories US2 and US3 depend on the fill tracker being wired through the strategy loop. US1 (config-only) and US4 (logging-only) have no foundational blockers but are grouped here for clean sequencing.

- [X] T003 Implement `_fill_tracker` dict, `_record_fill()`, and `_get_recent_fill_qty()` methods in `twap_strategy.py` per Contract 5 (deque of `(timestamp, qty)` per parent_order_id, 10s window, session-break eviction)
- [X] T004 Wire `_record_fill()` call into the `on_order_fill` callback in `twap_strategy.py` so that every child-order fill event is recorded
- [X] T005 Wire `_get_recent_fill_qty()` into the decision loop in `twap_strategy.py` and pass the result as the new `recent_fill_qty_10s` parameter to `StateBuilder.build()` per Contract 1

**Checkpoint**: Fill tracker is recording and passing real values into state building. All user stories can now proceed.

---

## Phase 3: User Story 1 — Enable Institution Prior in Repair Mode (Priority: P1)

**Goal**: Activate institution policy prior in `COMPLETION_REPAIR` by setting non-zero config weights. No code changes — purely config-driven per Contract 3.

**Independent Test**: Run single-date backtest, grep decision log for `institution_prior_bonus` in repair-mode rows, confirm non-zero values appear.

### Implementation for User Story 1

- [X] T006 [US1] Set `institution_prior_repair_weight: 0.05` in `config/strategy.yaml` (was `0.0`)
- [X] T007 [US1] Set `institution_size_prior_repair_weight: 0.03` in `config/strategy.yaml` (was `0.0`)
- [X] T008 [US1] Set `institution_top_action_repair_bonus: 0.01` in `config/strategy.yaml` (was `0.0`)

> Note: T006-T008 are all in the same file and should be done as a single edit. Listed separately for traceability to FR-008/FR-009/FR-010.

**Checkpoint**: Institution prior now contributes non-zero bonus in repair-mode scoring. Verifiable via decision log inspection.

---

## Phase 4: User Story 2 — Replace Placeholder Fill-Progress Features (Priority: P2)

**Goal**: Replace hardcoded `recent_fill_qty_10s = 0` and `recent_fill_progress_ratio = 1.0` with live values, and surface `progress_shortfall` as a real signal in execution-mode output.

**Independent Test**: Run single-date backtest, verify `recent_fill_qty_10s` varies across decision points and `progress_shortfall` is non-zero for lagging orders.

### Implementation for User Story 2

- [X] T009 [US2] Add `recent_fill_qty_10s=0` optional parameter to `StateBuilder.build()` signature in `features/state_builder.py` per Contract 1
- [X] T010 [US2] Replace hardcoded `recent_fill_qty_10s = 0` with the parameter value and compute `recent_fill_progress_ratio` from `recent_fill_qty_10s / max(required_rate_to_complete * 10.0, eps)` in `features/state_builder.py` per data-model.md §1 (fallback to schedule-based ratio when parameter is 0)
- [X] T011 [US2] Add `pressure_score_components` dict to `classify_execution_mode()` return value in `strategy/execution_mode.py` per Contract 2 (lag_pressure, rate_pressure, stale_pressure, progress_shortfall, tail_pressure)
- [X] T012 [US2] Propagate `pressure_score_components` from execution-mode output into decision log entries in `strategy/action_scorer.py` per Contract 4

**Checkpoint**: `progress_shortfall` is live and logged. Execution-mode classifier responds to actual fill velocity.

---

## Phase 5: User Story 3 — Improve Trigger-to-Chosen Penetration (Priority: P3)

**Goal**: Rebalance repair scoring weights so `CANCEL_AND_REPRICE_PASSIVE` and `CANCEL_AND_CROSS` can realistically outscore `KEEP_EXISTING` when triggers fire.

**Independent Test**: Run 4-day backtest, compare `CANCEL_AND_REPRICE_PASSIVE` and `CANCEL_AND_CROSS` chosen counts against v1.3. Reprice chosen >= 2x v1.3; cross chosen >= 50.

### Implementation for User Story 3

- [X] T013 [US3] Set `repair_keep_penalty: 0.15` in `config/strategy.yaml` (was `0.05`)
- [X] T014 [US3] Set `repair_cross_bonus: 0.20` in `config/strategy.yaml` (was `0.08`)
- [X] T015 [US3] Set `repair_passive_bonus: 0.12` in `config/strategy.yaml` (was `0.05`)
- [X] T016 [US3] Set `reprice_trigger_bonus: 0.15` in `config/strategy.yaml` (was `0.08`)
- [X] T017 [US3] Set `cross_trigger_bonus: 0.20` in `config/strategy.yaml` (was `0.12`)

> Note: T013-T017 are all in `config/strategy.yaml` and should be done as a single edit with T006-T008. Listed separately for traceability to FR-015/FR-016/FR-017 and data-model.md §5.

**Checkpoint**: Scoring weights are rebalanced. Trigger-to-action penetration is arithmetically possible.

---

## Phase 6: User Story 4 — Full Pending-Reprice Lifecycle Observability (Priority: P4)

**Goal**: Log every pending-reprice creation, execution, and drop so no silent drops remain. Add validation check for lifecycle completeness.

**Independent Test**: Run backtest, parse decision log for `pending_reprice_created`/`executed`/`dropped` entries, verify every created has exactly one executed or dropped.

### Implementation for User Story 4

- [X] T018 [US4] Emit `pending_reprice_created` log entry when `_execute_action` queues a `CANCEL_AND_*` into `_pending_reprice` in `twap_strategy.py` per data-model.md §4.1 (fields: log_type, ts, trade_date, parent_order_id, symbol, action_type, target_qty, target_price, cancel_cl_id)
- [X] T019 [US4] Emit `pending_reprice_executed` log entry when `_process_twap_slot` successfully submits the re-place order in `twap_strategy.py` per data-model.md §4.2 (fields: log_type, ts, trade_date, parent_order_id, symbol, actual_qty, actual_price, latency_ms)
- [X] T020 [US4] Emit `pending_reprice_dropped` log entry with reason code when pending reprice is discarded in `twap_strategy.py` per data-model.md §4.3 (fields: log_type, ts, trade_date, parent_order_id, symbol, drop_reason, original_action_type, original_target_qty) — covers: qty_below_lot, cancel_not_confirmed, available_qty_exhausted, superseded_by_new_action
- [X] T021 [US4] Add `pending_reprice_lifecycle_complete` validation check to `training/validate_decision_log.py` per data-model.md §7 — every `created` must have exactly one matching `executed` or `dropped` by `parent_order_id` + `cancel_cl_id`

**Checkpoint**: Full pending-reprice lifecycle is observable. Zero silent drops.

---

## Phase 7: Polish & Cross-Cutting Concerns

**Purpose**: Analysis scripts, validation, and end-to-end acceptance

- [X] T022 [P] Create `training/analyze_repair_prior.py` — repair prior alignment analysis script (repair-mode prior contribution distribution, top-action alignment rate, per-action prior bonus statistics)
- [X] T023 [P] Modify `training/analyze_trigger_penetration.py` — add v1.4 trigger penetration report showing trigger-fire-to-chosen conversion rates, score decomposition for trigger-active candidates, comparison vs v1.3
- [X] T024 [P] Create `training/analyze_pending_reprice.py` — pending-reprice failure analysis script (lifecycle completion audit, drop reason distribution, latency statistics for executed reprices)
- [X] T025 Run single-date smoke test per quickstart.md §2 (`python twap_strategy.py --date 20251219`) and validate decision log per quickstart.md §3
- [X] T026 Run multi-date backtest per quickstart.md §4 (`python run_backtest.py --workers 4`) for dates 20251215-20251218
- [X] T027 Run `eval.py` for v1.4, v1.3, and v1.0 per quickstart.md §5 and verify acceptance checklist per quickstart.md §7
- [X] T028 Run analysis scripts per quickstart.md §6 (analyze_repair_prior, analyze_trigger_penetration, analyze_pending_reprice)

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: No dependencies — can start immediately
- **Foundational (Phase 2)**: Depends on Setup completion — BLOCKS US2 (fill-progress features)
- **US1 (Phase 3)**: Config-only change, no dependency on Foundational. Can start after Setup.
- **US2 (Phase 4)**: Depends on Foundational (T003-T005 must be complete for fill tracker wiring)
- **US3 (Phase 5)**: Config-only change, no dependency on Foundational. Can start after Setup.
- **US4 (Phase 6)**: No dependency on Foundational. Can start after Setup.
- **Polish (Phase 7)**: T022-T024 can start after US4. T025-T028 depend on all US phases complete.

### User Story Dependencies

- **US1 (P1)**: Independent — config-only, no code changes
- **US2 (P2)**: Depends on Foundational phase (fill tracker must exist)
- **US3 (P3)**: Independent — config-only, no code changes
- **US4 (P4)**: Independent — logging changes in `twap_strategy.py` (no conflict with fill tracker code paths)

### Config Task Merging

T006-T008 (US1) and T013-T017 (US3) all modify `config/strategy.yaml`. In practice, these should be applied as a single atomic edit to avoid merge conflicts.

### Within Each User Story

- Core implementation before integration
- Logging changes before validation script updates
- Story complete before running acceptance tests

### Parallel Opportunities

```text
After Setup:
  ├── US1 (T006-T008) — config edit
  ├── US3 (T013-T017) — config edit (merge with US1 in practice)
  ├── US4 (T018-T021) — twap_strategy.py logging + validate_decision_log.py
  └── Foundational (T003-T005) → then US2 (T009-T012)

After all US complete:
  ├── T022 analyze_repair_prior.py     ─┐
  ├── T023 analyze_trigger_penetration.py ├── all [P]
  └── T024 analyze_pending_reprice.py  ─┘
  Then: T025 → T026 → T027 → T028 (sequential validation)
```

---

## Implementation Strategy

### MVP First (US1 + US3 Config Changes)

1. Complete Phase 1: Setup (T001-T002)
2. Apply US1 + US3 config changes (T006-T008, T013-T017) as single edit
3. Run smoke test — verify prior activates and scoring is rebalanced
4. **STOP and VALIDATE**: Check completion and trigger penetration vs v1.3

### Incremental Delivery

1. Setup + US1 + US3 (config) → Immediate scoring improvement, no code risk
2. Foundational + US2 (fill tracker) → Live fill-progress feedback
3. US4 (lifecycle logging) → Full observability
4. Polish (analysis scripts + full evaluation) → Acceptance validation

### Single-Developer Sequence

Since this is a single-developer research codebase, the recommended execution order is:

1. T001-T002 (setup)
2. T006-T008 + T013-T017 (all config changes in one edit)
3. T003-T005 (fill tracker infrastructure)
4. T009-T012 (fill-progress features + execution-mode components)
5. T018-T021 (pending-reprice lifecycle logging + validation)
6. T022-T024 (analysis scripts, parallel)
7. T025-T028 (smoke test → backtest → eval → analysis)

---

## Notes

- [P] tasks = different files, no dependencies
- [Story] label maps task to specific user story for traceability
- US1 and US3 are config-only — zero code risk, highest confidence
- US2 requires the most careful implementation (new state plumbing)
- US4 is logging-only — low risk but high diagnostic value
- Commit after each phase or logical group
- All config changes (T006-T008, T013-T017) should be a single commit for atomicity
- Stop at any checkpoint to validate story independently
