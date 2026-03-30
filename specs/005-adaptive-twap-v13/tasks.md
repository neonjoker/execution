# Tasks: Adaptive TWAP v1.3 (Repair)

**Input**: Design documents from `/specs/005-adaptive-twap-v13/`
**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/

**Tests**: No standalone TDD-first test tasks were explicitly requested in the spec. Validation is implemented through backtest smoke runs, dataset sanity checks, `training/validate_decision_log.py`, `eval.py`, and the v1.3 analysis scripts.

**Organization**: Tasks are grouped by user story so each story can be implemented and validated independently after the foundational phase.

## Format: `[ID] [P?] [Story] Description`

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Prepare the v1.3 feature workspace, config surface, and artifact locations.

- [X] T001 Add v1.3 config placeholders and model path settings in `config/strategy.yaml`
- [X] T002 Create the v1.3 result/archive path conventions in `results/v1.3/` handling inside `twap_strategy.py` and `run_backtest.py`
- [X] T003 [P] Review and align current adaptive model loading paths for v1.3 artifacts in `twap_strategy.py` and `models/`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Core runtime and feature infrastructure that MUST be complete before any user story work can be considered done.

**⚠️ CRITICAL**: No user story is complete until this phase is finished.

- [X] T004 Implement execution-mode classification in `strategy/execution_mode.py`
- [X] T005 [P] Implement stale-order repricing trigger evaluation in `strategy/reprice_trigger.py`
- [X] T006 [P] Implement aggressive cross trigger evaluation in `strategy/cross_trigger.py`
- [X] T007 Extend completion-pressure and stale-order feature generation in `features/state_builder.py`
- [X] T008 [P] Extend shared market/event cache support for repair features in `features/market_event_builder.py`
- [X] T009 [P] Extend working-order stale/queue-loss feature extraction in `features/working_order_builder.py`
- [X] T010 Integrate execution mode and trigger scaffolding into adaptive decision flow in `twap_strategy.py`
- [X] T011 Extend adaptive decision-log schema and log-writing integrity in `twap_strategy.py`
- [X] T012 Update v1.3 field validation and malformed-line checks in `training/validate_decision_log.py`

**Checkpoint**: Runtime scaffolding, state fields, and decision-log integrity are ready for story work.

---

## Phase 3: User Story 1 - Repair Lagging Orders Without Breaking Safety (Priority: P1) 🎯 MVP

**Goal**: Enable lagging orders to enter `COMPLETION_REPAIR` mode and recover completion without violating v1.2 ledger and safety guarantees.

**Independent Test**: Run `python twap_strategy.py --date 20251219` and `python training/validate_decision_log.py --date 20251219 --results-dir results/v1.3` to verify repair-mode fields appear and safety violations remain at zero.

- [X] T013 [US1] Wire repair-mode state and reason fields into adaptive decision records in `twap_strategy.py`
- [X] T014 [US1] Add repair-aware action candidate handling and mode-sensitive routing in `strategy/action_generator.py`
- [X] T015 [US1] Add mode bonus and repair-aware scoring decomposition in `strategy/action_scorer.py`
- [X] T016 [US1] Add repair-aware bounded quantity selection using ledger-safe clipping in `strategy/action_scorer.py` and `twap_strategy.py`
- [X] T017 [US1] Extend safety/block-reason reporting for repair-mode decisions in `execution/safety_checks.py` and `training/validate_decision_log.py`
- [X] T018 [US1] Update one-date smoke validation flow and v1.3 safety reporting in `training/validate_decision_log.py` and `specs/005-adaptive-twap-v13/quickstart.md`

**Checkpoint**: User Story 1 is functional when repair mode activates for lagging orders and all v1.2 safety invariants still pass.

---

## Phase 4: User Story 2 - Reprice and Cross Stale Working Orders (Priority: P2)

**Goal**: Make `CANCEL_AND_REPRICE_PASSIVE` and `CANCEL_AND_CROSS` actually activate in stale/high-pressure states and remain explainable in logs.

**Independent Test**: Run one-date backtests and verify decision logs show non-zero or at least trigger-visible reprice/cross behavior in stale/high-pressure slices, with explicit block reasons when actions are filtered.

- [X] T019 [US2] Extend unified candidate generation for stale-order reprice/cross handling in `strategy/action_generator.py`
- [X] T020 [US2] Integrate reprice-trigger scoring bonuses and diagnostics in `strategy/action_scorer.py`
- [X] T021 [US2] Integrate cross-trigger scoring bonuses, penalties, and blocked-action visibility in `strategy/action_scorer.py`
- [X] T022 [US2] Execute cancel/reprice and cancel/cross adaptive dispatch paths in `twap_strategy.py`
- [X] T023 [US2] Add stale/high-pressure trigger activation analysis in `training/analyze_stale_orders.py`
- [X] T024 [US2] Add aggregated action/trigger activation reporting in `training/analyze_trigger_activation.py`

**Checkpoint**: User Story 2 is functional when stale/high-pressure decisions show observable reprice/cross activation logic and supporting diagnostics.

---

## Phase 5: User Story 3 - Learn Institution Action Priors From Real Child Orders (Priority: P3)

**Goal**: Build institution policy distillation on real institution child-order lifecycle data and use it as an advisory online prior.

**Independent Test**: Build the institution dataset for one date range, train the prior model, run a backtest, and confirm non-empty institution prior outputs appear in adaptive decision rows.

- [X] T025 [P] [US3] Implement institution lifecycle-to-action-space mapping in `training/build_institution_action_dataset.py`
- [X] T026 [US3] Build institution action/intensity dataset generation CLI in `training/build_institution_action_dataset.py`
- [X] T027 [P] [US3] Implement institution prior model loading and neutral fallback behavior in `models/institution_policy_prior.py`
- [X] T028 [US3] Implement institution action and size prior training flow in `training/train_institution_policy_model.py`
- [X] T029 [US3] Integrate institution prior bonuses and bounded size prior usage in `strategy/action_scorer.py`
- [X] T030 [US3] Surface institution prior outputs and alignment fields in `twap_strategy.py` and `training/validate_decision_log.py`

**Checkpoint**: User Story 3 is functional when institution priors can be trained, loaded, logged, and used conservatively in online scoring.

---

## Phase 6: User Story 4 - Diagnose Why Escalation Did or Did Not Happen (Priority: P4)

**Goal**: Make v1.3 behavior diagnosable through richer logs and targeted analysis scripts without reconstructing the full path from scratch.

**Independent Test**: Run one validation date and produce non-empty outputs from incomplete-order, trigger-activation, and institution-prior alignment analysis scripts using v1.3 artifacts.

- [X] T031 [P] [US4] Extend strategy-derived fill dataset generation to v1.3 feature/label semantics in `training/build_new_order_fill_v2.py`
- [X] T032 [P] [US4] Extend resting keep dataset sampling and label logic to v1.3 semantics in `training/build_resting_keep_dataset.py`
- [X] T033 [P] [US4] Extend toxicity dataset sampling and label logic to v1.3 semantics in `training/build_toxicity_dataset_v2.py`
- [X] T034 [US4] Implement incomplete-order repair diagnostics in `training/analyze_incomplete_orders.py`
- [X] T035 [US4] Implement institution-prior alignment diagnostics in `training/analyze_institution_prior_alignment.py`
- [X] T036 [US4] Update `training/validate_decision_log.py` to enforce v1.3 mode/trigger/prior completeness for analysis readiness

**Checkpoint**: User Story 4 is functional when analysis scripts explain repair/trigger/prior behavior from generated artifacts with no manual log repair.

---

## Phase 7: Polish & Cross-Cutting Concerns

**Purpose**: Final integration, artifact versioning, and full acceptance validation across stories.

- [X] T037 [P] Refresh v1.3 model artifact naming and config snapshot expectations in `config/strategy.yaml` and `specs/005-adaptive-twap-v13/quickstart.md`
- [X] T038 Run end-to-end v1.3 quickstart command coverage and update usage notes in `specs/005-adaptive-twap-v13/quickstart.md`
- [X] T039 Run full backtest/evaluation validation flow for `results/v1.3/` using `run_backtest.py`, `eval.py`, and `training/validate_decision_log.py`
- [X] T040 Record final acceptance outcomes, remaining risks, and archival expectations in `specs/005-adaptive-twap-v13/plan.md` and `results/v1.3/`

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: Can start immediately.
- **Foundational (Phase 2)**: Depends on Setup; blocks all user stories.
- **User Story 1 (Phase 3)**: Depends on Foundational completion; this is the MVP path.
- **User Story 2 (Phase 4)**: Depends on Foundational and benefits from User Story 1 scoring/logging changes.
- **User Story 3 (Phase 5)**: Depends on Foundational; can begin after shared state/logging contracts are stable.
- **User Story 4 (Phase 6)**: Depends on Foundational and on outputs created by the earlier stories/dataset work.
- **Polish (Phase 7)**: Depends on all desired user stories being complete.

### User Story Dependencies

- **US1**: No dependency on other user stories after Foundational.
- **US2**: Builds on the runtime scoring/logging path established by US1.
- **US3**: Independent of US2 at the dataset/model level, but integrates into the shared scorer.
- **US4**: Depends on the artifacts and fields produced by US1, US2, and US3.

### Recommended Delivery Order

1. Phase 1 → Phase 2
2. US1 as MVP
3. US2 to activate dormant actions
4. US3 to add institution priors
5. US4 to complete diagnosability
6. Polish / full validation

---

## Parallel Opportunities

- T003 can run alongside T001-T002 after config direction is clear.
- T005 and T006 can run in parallel after T004 defines shared mode inputs.
- T008 and T009 can run in parallel after the state schema direction is fixed.
- T025 and T027 can run in parallel inside US3.
- T031, T032, and T033 can run in parallel inside US4 because they touch different dataset builders.
- Polish tasks T037 and T038 can run in parallel before the full validation run in T039.

---

## Parallel Example: User Story 3

```bash
# Parallel dataset/model groundwork for institution priors:
Task: "T025 [US3] Implement institution lifecycle-to-action-space mapping in training/build_institution_action_dataset.py"
Task: "T027 [US3] Implement institution prior model loading and neutral fallback behavior in models/institution_policy_prior.py"
```

## Parallel Example: User Story 4

```bash
# Parallel dataset extensions once shared v1.3 state fields are ready:
Task: "T031 [US4] Extend strategy-derived fill dataset generation to v1.3 feature/label semantics in training/build_new_order_fill_v2.py"
Task: "T032 [US4] Extend resting keep dataset sampling and label logic to v1.3 semantics in training/build_resting_keep_dataset.py"
Task: "T033 [US4] Extend toxicity dataset sampling and label logic to v1.3 semantics in training/build_toxicity_dataset_v2.py"
```

---

## Implementation Strategy

### MVP First (User Story 1 Only)

1. Complete Setup.
2. Complete Foundational scaffolding.
3. Complete US1.
4. Validate repair-mode activation plus zero safety regressions.
5. Stop and review before broader activation work.

### Incremental Delivery

1. Add US1 for safe repair-mode behavior.
2. Add US2 for stale-order reprice/cross activation.
3. Add US3 for institution priors.
4. Add US4 for full diagnosability and dataset/analysis coverage.
5. Finish with full validation and archival.

### Parallel Team Strategy

After Phase 2 completes:

- Engineer A: US1 / US2 runtime path
- Engineer B: US3 institution dataset/model path
- Engineer C: US4 dataset extensions and analysis tooling

---

## Notes

- `[P]` means the task can run in parallel because it targets different files or a separate workstream.
- User-story phases are designed to stay independently reviewable even though later stories integrate with shared runtime components.
- Validation is built into implementation tasks because the feature spec emphasizes backtest correctness, logging integrity, and gated acceptance over standalone test-suite expansion.
