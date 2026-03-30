# Implementation Plan: Adaptive TWAP v1.3 (Repair)

**Branch**: `005-adaptive-twap-v13` | **Date**: 2026-03-28 | **Spec**: [spec.md](spec.md)
**Input**: Feature specification from `/specs/005-adaptive-twap-v13/spec.md`

---

## Summary

Adaptive TWAP v1.3 (codename **Repair**) extends the current v1.2 adaptive execution stack inside the existing Python backtest and training architecture. The implementation focuses on five tightly scoped upgrades:

1. **Completion repair mode** — add an explicit `ALPHA_CAPTURE` vs `COMPLETION_REPAIR` mode classification so lagging orders can escalate execution strength without weakening ledger/safety guarantees.
2. **Triggered reprice/cross escalation** — activate `CANCEL_AND_REPRICE_PASSIVE` and `CANCEL_AND_CROSS` under stale-order and high-pressure conditions using explicit trigger modules rather than ad hoc score tweaks.
3. **Institution policy distillation** — build a real institution child-order dataset, train action-type and quantity-intensity priors, and inject them into online scoring as bounded bonuses and size priors.
4. **Dataset and feature pipeline extensions** — extend the v1.2 fill/keep/toxicity builders to v1.3 semantics and add a completion-regression analysis dataset for threshold tuning.
5. **Logging and validation hardening** — make decision logs line-complete and rich enough to explain mode/trigger/prior behavior, and extend validation scripts with v1.3 activation and observability checks.

The plan intentionally preserves the current module layout (`twap_strategy.py`, `strategy/`, `features/`, `models/`, `training/`, `execution/`) and reuses the existing venv, CLI flow, HDB access pattern, model stack, and versioned output conventions.

---

## Technical Context

**Language/Version**: Python 3.x matching `../optimal_execution/.venv/`  
**Primary Dependencies**: numpy, pandas, XGBoost, joblib, PyYAML; `hdb` / `hft_py` via the existing venv; existing backtest engine and monitor client  
**Storage**: YAML for configs/results summary, JSONL for decision logs, Parquet for datasets and child orders, `.pkl` model artifacts, existing per-process DB resources  
**Testing**: CLI validation scripts (`training/validate_decision_log.py`, `eval.py`), targeted backtest smoke tests, dataset sanity checks, light unit coverage for new pure-Python rule modules where practical  
**Target Platform**: Windows research/backtest environment rooted at `D:/GTHT/execution`  
**Project Type**: Quantitative execution research stack with offline dataset/model pipeline and online backtest strategy integration  
**Performance Goals**: Preserve current multi-date backtest workflow (`run_backtest.py --workers 4`), keep online scoring overhead modest enough for 3-second timer cadence, and reuse symbol-level market caches to avoid redundant HDB reads  
**Constraints**: No major new frameworks; no baseline-path contamination; no overfill or schema drift in stable outputs; no direct raw-market-data shortcut around `child_orders` for strategy-derived datasets; no overwrite of prior version outputs; all new offline scripts must use bounded-memory chunked/streaming processing by default  
**Scale/Scope**: One new strategy version (`v1.3`) spanning strategy runtime, feature builders, dataset builders, model training wrappers, decision logging, and analysis tooling across the existing evaluation date range

---

## Constitution Check

| Article | Gate | Status |
|---------|------|--------|
| I — Baseline-First | Baseline TWAP v1.0 remains the reference; v1.3 performance is compared against v1.2 and v1.0 using `eval.py` plus completion/activation diagnostics | ✅ |
| II — Template | Parent template is v1.2 (`004-adaptive-twap-v12`). Changed modules are explicitly scoped to `twap_strategy.py`, `strategy/`, `features/`, `models/`, `training/`, `config/strategy.yaml`; invariant modules are named in the spec | ✅ |
| III — Eval Plan | Plan includes `eval.py`, decision-log validation, trigger activation analysis, incomplete-order analysis, and institution-prior alignment reporting | ✅ |
| IV — Environment | All work assumes `D:/GTHT/optimal_execution/.venv/Scripts/activate`; no alternative runtime or framework introduced | ✅ |
| V — Versioning | Version `v1.3`, codename `Repair`, results stored in `results/v1.3/`, artifacts versioned as new files | ✅ |
| VI — Archival | Config snapshot, datasets, model artifacts, evaluation summaries, and final status are archived under v1.3-specific locations without overwriting v1.2 | ✅ |
| VII — README / Repo Rules | Existing command flow, result versioning, monitoring behavior, HDB access rules, and dataset dependency chain are preserved | ✅ |
| VIII — Future README | No conflicting newer repository rule identified in current context | ✅ |
| IX — Benchmark Delta | Primary target is completion improvement; safety is a hard gate; price preservation and activation are explicit constraints rather than hidden trade-offs | ✅ |

**All constitution gates pass.**

---

## Project Structure

### Documentation (this feature)

```text
specs/005-adaptive-twap-v13/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   └── module-contracts.md
└── tasks.md
```

### Source Code (repository root)

```text
twap_strategy.py                    # Modified: integrate mode/trigger/prior flow and extended logging
config/
└── strategy.yaml                   # Modified: version=v1.3 and new repair/trigger/prior thresholds

execution/
├── inventory_ledger.py             # Reused v1.2 safety core
├── order_state_machine.py          # Reused v1.2 order lifecycle core
└── safety_checks.py                # Reused and extended only for logging/block-reason visibility

strategy/
├── action_generator.py             # Modified: ensure v1.3 action set and repair-aware candidate generation
├── action_scorer.py                # Modified: mode bonus, trigger bonus, institution prior bonus, penalties
├── execution_mode.py               # NEW: repair-mode classifier/rules
├── reprice_trigger.py              # NEW: stale-order repricing trigger
└── cross_trigger.py                # NEW: urgency/toxicity cross trigger

features/
├── state_builder.py                # Modified: completion-pressure and stale-order features
├── market_event_builder.py         # Modified: shared online/offline feature alignment and cache extension
├── working_order_builder.py        # Modified: stale-order/queue-loss feature extraction
└── regime_builder.py               # NEW or expanded helper for regime/repair thresholds

models/
├── fill_model.py                   # Existing wrapper, retrained or re-versioned for v1.3 features
├── drift_model.py                  # Existing legacy model, retained only where still needed
├── resting_keep_model.py           # Existing wrapper, v1.3-compatible feature schema
├── toxicity_model.py               # Existing wrapper, v1.3-compatible labels/features
└── institution_policy_prior.py     # NEW: action prior + size prior loader/inference wrapper

training/
├── build_new_order_fill_v2.py      # Modified or version-evolved to emit v1.3 semantics
├── build_resting_keep_dataset.py   # Modified for v1.3 sampling/labels
├── build_toxicity_dataset_v2.py    # Modified for v1.3 semantics
├── build_institution_action_dataset.py
├── train_fill_model.py
├── train_resting_keep_model.py
├── train_toxicity_model.py
├── train_institution_policy_model.py
├── analyze_incomplete_orders.py
├── analyze_stale_orders.py
├── analyze_trigger_activation.py
├── analyze_institution_prior_alignment.py
└── validate_decision_log.py        # Modified: v1.3 field completeness + activation diagnostics

results/
└── v1.3/
    ├── strategy_v1.3.yaml
    ├── results_{date}.yaml
    ├── decision_log_{date}.jsonl
    ├── child_orders_{date}.parquet
    ├── safety_report_{date}.json
    └── eval_summary.yaml
```

**Structure Decision**: Keep the current single-repo Python layout. Add only narrowly scoped modules under existing packages plus a few new training/analysis scripts. No new service layer, framework, or package boundary is introduced.

---

## Phase 0: Research Outcomes

Research conclusions are recorded in [research.md](research.md). No unresolved clarifications remain. The implementation will:

- keep v1.2 safety classes authoritative rather than replacing them
- implement repair mode and triggers as small Python rule modules first
- map institution behavior into the existing unified action space
- treat institution priors as advisory scoring inputs, not hard action controllers
- use the completion-regression dataset only for diagnostics and threshold tuning

---

## Phase 1: Runtime Strategy Design (Gate A)

**Goal**: Add completion repair mode and trigger-based escalation while preserving v1.2 safety behavior and module boundaries.

### P1.1 — Execution Mode Module

**File**: `strategy/execution_mode.py`

Introduce a pure-Python mode classifier that consumes completion-pressure and stale-order features and returns:

- `execution_mode`: `ALPHA_CAPTURE` or `COMPLETION_REPAIR`
- `repair_mode_reason`
- optional internal components for logging, such as lag score and tail-risk score

The first version is rule-based and configuration-driven so thresholds can be tuned without retraining a dedicated mode model.

### P1.2 — Reprice Trigger Module

**File**: `strategy/reprice_trigger.py`

Add a focused trigger evaluator for stale orders that considers:

- active-order age and queue-loss proxy
- `is_still_best` / `levels_behind_best`
- short-horizon keep-value predictions
- current lag pressure and required completion rate

Outputs:

- `reprice_trigger_flag`
- `reprice_trigger_strength`
- `reprice_trigger_reason`
- block-reason context when repricing is attractive but not legal

### P1.3 — Cross Trigger Module

**File**: `strategy/cross_trigger.py`

Add a trigger evaluator that decides when aggressive escalation should become score-competitive. Inputs include:

- `execution_mode`
- lag / tail pressure
- stale-order severity
- toxicity / adverse-selection estimates
- available safe quantity and depth constraints

Outputs mirror the reprice trigger: flag, strength, reason, and block diagnostics.

### P1.4 — Integrate Into `twap_strategy.py`

Update the adaptive decision flow to:

1. refresh state and ledger summaries
2. classify mode
3. compute reprice/cross triggers
4. generate candidates
5. score with the new decomposition
6. choose quantity with repair-aware sizing
7. log the full decision record

The baseline path must remain untouched except for shared infrastructure that is provably inert when `adaptive.enabled: false`.

### Gate A Validation

- single-date smoke backtest with v1.3 logging enabled
- verify all decision rows contain mode and trigger fields
- confirm zero safety invariant regressions compared with v1.2 validator behavior

---

## Phase 2: Feature and State Extensions (Gate B)

**Goal**: Extend online/offline state representation to support repair logic, stale-order detection, and institution-prior alignment.

### P2.1 — Extend `features/state_builder.py`

Add feature groups for:

- completion pressure: `schedule_gap_qty`, `schedule_gap_ratio`, `required_rate_to_complete`, `recent_fill_progress_ratio`, `remaining_trading_sec`, `tail_window_flag`
- stale-order state: `active_order_stale_score`, `active_order_lost_priority_score`, `time_since_last_fill_sec`, queue-loss proxies, working quantity ratios
- repair-mode support: pressure buckets and urgency-related helper fields
- institution-aligned state: keep the same online feature schema usable by the institution dataset builder

### P2.2 — Extend `features/market_event_builder.py`

Keep the existing HDB-compatible event logic but expand the shared symbol cache so both training and runtime can consume:

- trade-flow windows needed by fill/keep/toxicity models
- order-add and cancel-flow windows used by stale/repair logic
- regime features required for thresholding and priors

The offline dataset builders must reuse the same event interpretation rules, especially exchange-specific cancel handling.

### P2.3 — Extend `features/working_order_builder.py`

Expand the current resting-order helper to compute:

- stale-age thresholds
- queue-position-loss proxies
- partial-fill decay indicators
- standardized fields for both runtime scoring and institution sample generation

### Gate B Validation

- inspect decision-log state summaries on one date
- verify new feature groups populate during active execution
- verify lunch-break and session-boundary resets remain correct

---

## Phase 3: Dataset Pipeline Extensions (Gate C)

**Goal**: Produce all v1.3 datasets within the current training pipeline and preserve strict data lineage.

### P3.1 — Extend Strategy-Derived Datasets

Files:

- `training/build_new_order_fill_v2.py`
- `training/build_resting_keep_dataset.py`
- `training/build_toxicity_dataset_v2.py`

Design choice: prefer extending current builders and making v1.3 semantics explicit in output naming/schema/version metadata rather than introducing parallel framework code.

Required changes:

- consume v1.3 feature/state schema
- preserve `child_orders` as the source of strategy child-order samples
- add v1.3 sampling and labels documented in the spec
- keep chronological splits and future-safe label generation

### P3.2 — Add Institution Action Dataset Builder

**File**: `training/build_institution_action_dataset.py`

Build one institution decision sample per event point or blank interval point, with:

- same core state schema as runtime
- action mapping into the unified v1.3 action space
- quantity-intensity labels
- dropped/flagged handling for unresolvable lifecycle sequences

### P3.3 — Add Completion Regression Analysis Dataset

Implement a diagnostic builder or analysis script that reconstructs v1.2 incomplete orders and records:

- first lag onset
- stale segments
- missed reprice/cross opportunities
- theoretical repair windows

This artifact is for analysis and threshold tuning only.

### Gate C Validation

- run each builder on at least one date
- confirm non-empty output, required columns, and no future leakage
- confirm institution samples map cleanly into supported action labels

---

## Phase 4: Model Training and Prior Integration (Gate D)

**Goal**: Train or version the required v1.3 models and integrate them without changing the model-serving architecture.

### P4.1 — Fill / Keep / Toxicity Model Refresh

Reuse the existing wrappers and training scripts:

- `training/train_fill_model.py`
- `training/train_resting_keep_model.py`
- `training/train_toxicity_model.py`

Changes:

- point to v1.3 datasets/features
- write v1.3-specific artifacts
- preserve current `.pkl` loading model in runtime

### P4.2 — Institution Policy Prior Model

**Files**:

- `training/train_institution_policy_model.py`
- `models/institution_policy_prior.py`

Train:

- multiclass action prior
- bounded size/intensity prior

Runtime wrapper returns:

- per-action prior scores/probabilities
- bounded quantity ratio prior

### P4.3 — Config Wiring

Update `config/strategy.yaml` with:

- v1.3 version
- repair thresholds
- trigger thresholds
- prior weights
- model paths for v1.3 artifacts

### Gate D Validation

- offline metrics for updated fill/keep/toxicity models
- sanity checks on institution prior coverage and class balance
- runtime smoke test proving models load and return safe fallbacks if unavailable

---

## Phase 5: Scoring, Quantity, and Logging Integration (Gate E)

**Goal**: Convert the new mode/trigger/prior outputs into final online behavior and make that behavior observable.

### P5.1 — Update `strategy/action_scorer.py`

Extend scoring to compute:

`final_score = base_score + mode_bonus + trigger_bonus + institution_prior_bonus - extra_penalty`

Implementation details:

- `base_score` continues using fill, keep, and toxicity outputs
- `mode_bonus` depends on `execution_mode`
- `trigger_bonus` depends on trigger flags and strengths
- `institution_prior_bonus` uses the new prior model conservatively
- `extra_penalty` includes stale keep opportunity cost and repetition controls

### P5.2 — Update Quantity Logic

Inside the existing action-generation/scoring pipeline:

- allow larger but bounded child-order sizes in repair mode
- apply institution size prior only within configured bounds
- preserve final clipping by `available_to_send_qty`, round-lot checks, and existing safety controls

### P5.3 — Harden Decision Logging

Update runtime logging and `training/validate_decision_log.py` to cover:

- mode fields
- trigger fields
- institution priors
- component score decomposition
- blocked-action reasons
- malformed-line detection and completeness checks

### Gate E Validation

- parse decision logs for one validation date with zero malformed lines
- verify stale/high-pressure slices show populated mode/trigger/prior fields
- verify blocked reprice/cross actions remain visible when filtered

---

## Phase 6: Full Validation and Promotion Gate

**Goal**: Run end-to-end backtests and validate v1.3 against all spec gates.

### P6.1 — Monitoring-Aware Backtest

Before running:

```bash
curl -s http://localhost:8765/health
```

If available, run with:

```bash
set MONITOR_SERVER_URL=http://localhost:8765
python run_backtest.py --workers 4
```

Otherwise run without monitor URL and record that monitoring was absent.

### P6.2 — Validation Suite

Run:

- `python training/validate_decision_log.py --date ... --results-dir results/v1.3`
- `python eval.py --dates ... --tca` where applicable
- `python training/analyze_incomplete_orders.py ...`
- `python training/analyze_stale_orders.py ...`
- `python training/analyze_trigger_activation.py ...`
- `python training/analyze_institution_prior_alignment.py ...`

### P6.3 — Promotion Decision

Promote only if all spec gates pass in order:

1. safety
2. repair/activation
3. completion
4. price preservation
5. prior/analysis

If any gate fails, archive results as `fail` or `exploratory` without overwriting earlier outputs.

---

## Complexity Tracking

No constitution violations and no major-architecture exceptions are required. The plan stays within the current stack and module layout.

---

## Implementation Status

### 2026-03-28 Smoke Outcomes

- Single-date v1.3 backtest completed on `20251219` and wrote outputs under `results/v1.3/`.
- `training/validate_decision_log.py --date 20251219 --results-dir results/v1.3` passed the safety tier and all new v1.3 completeness checks, but failed `SC-006_reprice_vs_best`.
- `training/analyze_stale_orders.py`, `training/analyze_trigger_activation.py`, `training/analyze_incomplete_orders.py`, and `training/analyze_institution_prior_alignment.py` all produced non-empty outputs for `20251219`.
- Institution prior smoke training completed and produced `models/institution_policy_prior_v1.3.pkl`.

### Remaining Risks

- `fill_model_v1.3.pkl`, `resting_keep_model_v1.3.pkl`, and `toxicity_model_v1.3.pkl` were not yet retrained during the smoke run, so runtime used safe fallback behavior for those components.
- The institution dataset builder is now bounded-memory and incremental-write by default, but full-date unfettered runs may still require conservative `--symbol-batch-size` and staged execution.
- Behaviour tuning remains open because stale-order cancellation preference still does not satisfy `SC-006_reprice_vs_best` on the smoke date.
