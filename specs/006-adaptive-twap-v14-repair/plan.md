# Implementation Plan: Adaptive TWAP v1.4 — Repair Loop Closure

**Branch**: `006-adaptive-twap-v14-repair` | **Date**: 2026-03-30 | **Spec**: [spec.md](spec.md)
**Input**: Feature specification from `/specs/006-adaptive-twap-v14-repair/spec.md`

## Summary

v1.4 closes the repair feedback loop identified in the v1.3 code audit without retraining any core model. The four changes are: (1) enable institution prior in `COMPLETION_REPAIR` mode via non-zero config weights, (2) replace hardcoded `recent_fill_qty_10s` / `recent_fill_progress_ratio` with real fill-progress tracking, (3) rebalance repair scoring weights so trigger-to-action penetration is arithmetically possible, and (4) add full pending-reprice lifecycle logging. All work reuses `fill_model_v1.3.pkl`, `resting_keep_model_v1.3.pkl`, `toxicity_model_v1.3.pkl`, and `institution_policy_prior_v1.3.pkl`. Ledger and safety checks remain unchanged.

## Technical Context

**Language/Version**: Python 3.x (matching `../optimal_execution/.venv/`)
**Primary Dependencies**: XGBoost, pandas, numpy, joblib, PyYAML — all present in venv; `hft_py` / `hdb` for HDB access
**Storage**: YAML config, Parquet child_orders, JSONL decision logs, joblib `.pkl` model files, SQLite for backtest engine
**Testing**: Backtest smoke runs (`twap_strategy.py --date`), `training/validate_decision_log.py`, `eval.py` comparison
**Target Platform**: Windows 11 (D:/GTHT/execution), single-machine multi-process backtest
**Project Type**: Research/backtest strategy codebase
**Performance Goals**: No regression in backtest throughput; fill-progress tracking adds negligible overhead (small rolling buffer per parent order)
**Constraints**: Must load and run with v1.3 model files unchanged; zero overfill/safety violations; no new `.pkl` dependencies
**Scale/Scope**: ~7,800 parent orders per 4-day evaluation, ~600K decision points per 4-day run

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Article | Status | Evidence |
|---------|--------|----------|
| I — Baseline-First | PASS | Spec defines v1.0 as baseline, v1.3 as parent; improvement target is completion vs v1.3 with v1.0 as reference |
| II — Strategy Template | PASS | Parent template is v1.3; changed modules listed (state_builder, execution_mode, action_scorer, twap_strategy, config); invariants documented |
| III — Performance Feedback | PASS | Spec requires eval.py comparison on 20251215-20251218 with TWAP/VWAP/TCA saving and completion metrics |
| IV — Mandated Venv | PASS | Uses `../optimal_execution/.venv/` per CLAUDE.md |
| V — Versioning | PASS | Version v1.4, codename "Repair Loop Closure", results to `results/v1.4/` |
| VI — Archival | PASS | Config snapshot, result YAMLs, decision logs, eval summary all versioned |
| VII — README Rules | PASS | Directory conventions, result storage, evaluation conventions all respected |
| VIII — Future README | PASS | No conflicts with current README |
| IX — Benchmark Delta | PASS | Primary target: completion improvement; permitted trade-off: up to 1bp timing alpha regression; safety as hard constraint |

**Gate result: PASS — no violations.**

## Project Structure

### Documentation (this feature)

```text
specs/006-adaptive-twap-v14-repair/
├── plan.md              # This file
├── research.md          # Phase 0 output
├── data-model.md        # Phase 1 output
├── quickstart.md        # Phase 1 output
├── contracts/           # Phase 1 output
│   └── module-contracts.md
└── tasks.md             # Phase 2 output (via /speckit.tasks)
```

### Source Code (repository root)

```text
execution/
├── config/
│   └── strategy.yaml              # MODIFY: v1.4 repair weights, prior weights, version
├── features/
│   └── state_builder.py           # MODIFY: real recent_fill tracking
├── strategy/
│   ├── execution_mode.py          # MODIFY: pressure_score_components output
│   ├── action_scorer.py           # MODIFY: repair prior activation, weight rebalance
│   ├── action_generator.py        # UNCHANGED
│   ├── reprice_trigger.py         # UNCHANGED
│   └── cross_trigger.py           # UNCHANGED
├── execution/
│   ├── inventory_ledger.py        # UNCHANGED
│   ├── order_state_machine.py     # UNCHANGED
│   └── safety_checks.py           # UNCHANGED
├── models/
│   └── institution_policy_prior.py # UNCHANGED (model loading)
├── training/
│   ├── validate_decision_log.py   # MODIFY: pending-reprice lifecycle checks
│   ├── analyze_repair_prior.py    # NEW: repair prior alignment analysis
│   ├── analyze_trigger_penetration.py # MODIFY: v1.4 trigger penetration report
│   └── analyze_pending_reprice.py # NEW: pending-reprice failure analysis
├── twap_strategy.py               # MODIFY: fill tracker, pending-reprice logging
├── run_backtest.py                # UNCHANGED
├── eval.py                        # UNCHANGED
└── results/v1.4/                  # NEW: versioned output directory
```

**Structure Decision**: In-place iteration on existing modules. No new packages or structural reorganization. Three new analysis scripts added under `training/`.

## Constitution Re-Check (Post Phase 1 Design)

| Article | Status | Post-Design Evidence |
|---------|--------|---------------------|
| I — Baseline-First | PASS | data-model.md and contracts preserve v1.0 baseline isolation (FR-007) |
| II — Strategy Template | PASS | contracts/module-contracts.md lists all changed vs unchanged modules; no hidden template drift |
| III — Performance Feedback | PASS | quickstart.md defines eval commands and acceptance checklist with concrete metrics |
| IV — Mandated Venv | PASS | No new dependencies introduced; all existing venv packages sufficient |
| V — Versioning | PASS | Config changes `version: v1.4`; results go to `results/v1.4/` |
| VI — Archival | PASS | quickstart.md specifies config snapshot and eval summary storage |
| VII — README Rules | PASS | No directory convention or workflow changes |
| VIII — Future README | PASS | No conflicts |
| IX — Benchmark Delta | PASS | SC-001 through SC-010 in spec define measurable criteria |

**Post-design gate result: PASS — no new violations introduced by Phase 1 design artifacts.**
