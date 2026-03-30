# Research: Adaptive TWAP v1.3 (Repair)

**Branch**: `005-adaptive-twap-v13`
**Date**: 2026-03-28
**Phase**: 0 — Research & Unknowns Resolution

---

## 1. Completion Repair Should Be Rule-Driven First

**Decision**: Implement `COMPLETION_REPAIR` as a small rule module driven by completion-pressure and stale-order features rather than a separate learned classifier in v1.3.

**Rationale**:

- The repository already has validated ledger/safety and scoring infrastructure, so the missing piece is explicit escalation logic, not a new modeling framework.
- Rule thresholds are easier to debug against incomplete-order diagnostics and easier to log as `repair_mode_reason`.
- This keeps the first v1.3 iteration inside the current Python architecture and avoids introducing another training dependency before the core behavior is proven.

**Alternatives considered**:

- Train a dedicated mode classifier immediately: rejected because threshold explainability and safety-adjacent debugging matter more for the first v1.3 release.
- Fold repair logic into ad hoc scorer constants only: rejected because it would remain hard to audit and would not give a first-class `execution_mode` for logging and analysis.

---

## 2. Reprice and Cross Activation Need Explicit Trigger Modules

**Decision**: Add dedicated `reprice_trigger.py` and `cross_trigger.py` modules instead of trying to activate dormant actions through generic score weight changes alone.

**Rationale**:

- v1.2 already had the action vocabulary, but dormant actions still did not win in practice; this indicates missing state-dependent activation logic rather than just missing score calibration.
- Separate trigger modules create auditable fields: flag, strength, reason, and blocked reason.
- Trigger outputs can be reused by both online decision logs and offline analysis scripts.

**Alternatives considered**:

- Only tune `w_keep`, `w_fill`, and penalty weights: rejected because it would still hide why reprice/cross did or did not activate.
- Encode trigger conditions directly inside `twap_strategy.py`: rejected because it would entangle runtime orchestration with reusable decision logic.

---

## 3. Institution Policy Distillation Should Reuse the Existing Action Space

**Decision**: Train institution priors on the same unified action space already used online: `WAIT`, `PLACE_PASSIVE_BEST`, `PLACE_PASSIVE_IMPROVE`, `PLACE_AGGRESSIVE_CROSS`, `KEEP_EXISTING`, `CANCEL_EXISTING`, `CANCEL_AND_REPRICE_PASSIVE`, `CANCEL_AND_CROSS`.

**Rationale**:

- Reusing the existing action space avoids building a separate translation layer at inference time.
- It lets the prior act as a direct bonus over current online actions instead of introducing policy-to-action impedance mismatch.
- It supports both action-type priors and quantity-intensity priors with the current scorer and quantity logic.

**Alternatives considered**:

- Learn a latent institution policy representation and translate later: rejected as too abstract for the current stack and too hard to validate quickly.
- Train only binary "aggressive vs passive" priors: rejected because v1.3 specifically needs reprice vs cross distinctions and keep/wait behavior.

---

## 4. Institution Priors Must Stay Advisory

**Decision**: Use institution policy outputs only as bounded scoring and sizing priors. They must never bypass ledger clipping, lot-size checks, cancel-pending logic, or action legality filters.

**Rationale**:

- The repository is safety-critical and already treats the v1.2 ledger as non-negotiable.
- Real institution behavior may be informative but is not authoritative for this strategy’s inventory state or simulator semantics.
- Advisory integration is easy to disable, inspect, and ablate during validation.

**Alternatives considered**:

- Let the institution prior directly choose the action: rejected because it would be too difficult to guarantee safe behavior and would reduce explainability.
- Ignore quantity priors entirely: rejected because completion repair depends on both action choice and action strength.

---

## 5. Extend Existing Dataset Builders Instead of Forking the Pipeline

**Decision**: Prefer evolving the current fill/keep/toxicity builders and training scripts to v1.3 semantics rather than introducing a parallel data pipeline.

**Rationale**:

- The repository already has the right pipeline shape: `parent_orders -> backtest -> child_orders -> datasets -> models -> execution`.
- Reusing existing scripts preserves known HDB access patterns, date-based splits, CLI conventions, and output habits.
- This minimizes scope and keeps the implementation aligned with the user’s request to avoid major new frameworks.

**Alternatives considered**:

- Introduce a new data orchestration framework: rejected as out of scope and unnecessary.
- Create entirely new v3-named duplicate scripts for every dataset: rejected as likely to create avoidable code drift unless versioning pressure makes duplication necessary later.

---

## 6. Completion Regression Analysis Should Stay Diagnostic-Only

**Decision**: Build a dedicated incomplete-order analysis artifact for threshold tuning and post-mortem review, but do not mix it into supervised training.

**Rationale**:

- The samples are biased toward failure cases and are best used to tune mode/trigger thresholds and validate missed-escalation explanations.
- Keeping this analysis separate prevents silent contamination of the supervised training sets.
- The resulting artifact directly supports the v1.3 acceptance gate around incomplete-order diagnosis.

**Alternatives considered**:

- Fold incomplete-order-only samples into fill or keep datasets: rejected because they distort the intended target distributions.
- Skip the diagnostic dataset and rely only on decision logs: rejected because repeated threshold tuning would become slower and less structured.

---

## 7. Logging Integrity Is a First-Class Feature Requirement

**Decision**: Treat decision-log completeness and line integrity as a feature deliverable, not a side issue.

**Rationale**:

- v1.3 adds mode, trigger, prior, and score-decomposition layers; without robust logs, debugging is too expensive.
- The spec explicitly makes malformed JSONL lines a gate failure.
- Better logs are also the backbone for analysis scripts and reproducible evaluation.

**Alternatives considered**:

- Keep the current best-effort log writer and patch analysis scripts around corruption: rejected because it weakens acceptance validation and obscures runtime behavior.

---

## 8. Key Decisions Summary

| Topic | Decision | Rationale |
|-------|----------|-----------|
| Repair mode | Rule-based classifier in `strategy/execution_mode.py` | Explainable, tunable, low-risk |
| Action activation | Dedicated reprice/cross trigger modules | Makes dormant actions observable and debuggable |
| Institution policy | Distill into the existing unified action space | Directly usable online with minimal translation |
| Prior usage | Advisory only, bounded by safety | Preserves v1.2 safety guarantees |
| Dataset evolution | Extend existing builders/scripts | Minimizes architectural churn |
| Incomplete-order analysis | Diagnostic-only dataset | Supports threshold tuning without training contamination |
| Logging | Treat integrity and richness as gated deliverables | Required for validation and debugging |
