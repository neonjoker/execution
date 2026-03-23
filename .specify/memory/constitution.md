<!--
==============================================================================
SYNC IMPACT REPORT
==============================================================================
Version change: (none) → 1.0.0  [initial ratification]
Bump rationale: MAJOR — first authored constitution; all articles new.

Modified principles:   N/A (first version)
Added sections:
  - Core Principles (Articles I–IX)
  - Mandatory Spec Contents (§4)
  - Mandatory Behavioral Rules (§5)
  - Standard Naming & Archival Convention (§6)
  - Definition of Done (§7)
  - Recommended Spec Template (§8)
  - Amendment Rule (§9)
  - Governance
Removed sections:      N/A

Templates reviewed:
  ✅ .specify/templates/plan-template.md  — Constitution Check section present; gates
     should reference Articles I, II, III, V, VII when filled in for a strategy spec.
  ✅ .specify/templates/spec-template.md  — User Stories / Requirements / Success
     Criteria sections align with §4 mandatory contents; no structural conflict.
  ✅ .specify/templates/tasks-template.md — Phase/task structure compatible; no
     constitution-driven task categories missing.
  ⚠ .specify/templates/checklist-template.md — Not yet audited for constitution
     alignment; recommend adding constitution-compliance row on next checklist use.

Deferred TODOs:
  - TODO(OWNER): Author/owner field intentionally left open; fill per-iteration.
  - TODO(CHECKLIST_TEMPLATE): Add constitution compliance check row.
==============================================================================
-->

# Execution Strategy Specify Constitution

## 1. Purpose

This constitution governs all future strategy specifications in this repository.

Its purpose is to ensure that every strategy iteration remains:

- benchmarkable against the baseline TWAP reference,
- reproducible under the mandated environment,
- traceable across versions,
- reviewable through recorded performance feedback,
- and compliant with repository-level operational rules documented in the README,
  including future additions.

---

## 2. Scope

This constitution applies to all specs involving:

- strategy logic changes,
- scheduling logic changes,
- pricing logic changes,
- market-impact / pacing logic changes,
- evaluation logic changes,
- experiment workflow changes,
- and infrastructure changes that affect backtest reproducibility or result organization.

No specification may contradict this constitution unless the constitution itself is
explicitly amended.

---

## Core Principles

### Article I — Baseline-First Research

Every new strategy spec MUST treat the repository's TWAP implementation (`twap_strategy.py`,
baseline `v1.0`) as the reference implementation.

A strategy proposal is valid only if it defines:

- what baseline it is compared against,
- what improvement is expected,
- and how that improvement will be measured relative to the baseline.

**Rationale**: The README explicitly defines this repository as a baseline execution
research framework whose purpose is to provide a verifiable benchmark for enhanced
algorithms.

---

### Article II — Strategy Development Must Start from a Strategy Template

All strategy development MUST be based on an explicit strategy template rather than
ad hoc free-form code edits.

Each spec MUST identify:

- the template strategy,
- the components being modified,
- the invariant components left unchanged,
- and the expected behavioral delta versus the template.

Minimum template fields required in every strategy spec:

1. Strategy codename
2. Parent template / baseline version
3. Problem statement
4. Hypothesis
5. Changed module(s)
6. Expected effect on TWAP saving / VWAP saving / TCA saving / completion / overfill risk
7. Backtest scope
8. Acceptance criteria
9. Archival plan

**Rationale**: The repository structure and roadmap assume controlled iteration around
a known baseline strategy rather than unstructured rewrites.

---

### Article III — Every Iteration Must Include Performance Feedback

No strategy iteration is complete unless it produces documented performance feedback.

Every spec MUST require post-run evaluation covering, at minimum:

- completion behavior,
- TWAP saving,
- VWAP saving,
- TCA saving when available,
- and comparison against the parent/baseline version.

A strategy change that does not define how performance feedback will be collected is
an incomplete spec.

**Rationale**: `eval.py` is a first-class workflow step and the README defines the
project as a benchmarkable research framework.

---

### Article IV — The Mandated Virtual Environment Is Non-Optional

All specs MUST require execution under the repository-designated Python virtual
environment: `../optimal_execution/.venv/` (activation: `D:/GTHT/optimal_execution/.venv/Scripts/activate`).
No alternative environment may be assumed by default.

Every spec MUST therefore declare:

- environment dependency: required,
- environment location: README-defined virtual environment,
- environment compatibility assumption: code MUST run there without redefining core
  dependency management.

Any spec that silently introduces incompatible runtime assumptions violates this
constitution.

---

### Article V — Versioning Is Mandatory, Not Optional

Every materially distinct strategy iteration MUST have:

- its own version identifier (format: `vX.Y`),
- its own human-readable codename,
- its own result directory (`results/{version}/`),
- and its own evaluation record.

The README establishes one subdirectory per strategy version and a workflow where new
versions MUST NOT overwrite old results. That principle is elevated here to a
constitutional requirement.

Minimum required version metadata in every spec:

- semantic version string (`vX.Y`),
- human-readable codename (e.g., `Falcon`, `Quartz`, `Pulse`),
- parent version,
- status: `draft` / `testing` / `archived` / `promoted`,
- date of creation,
- author / owner if relevant.

---

### Article VI — Fast Iteration Requires Archival by Design

Because strategy R&D is fast-moving and exploratory, code and experiment history MUST
be preserved rather than collapsed.

Every spec MUST include an archival policy covering:

- version codename,
- exact config snapshot (`strategy_{version}.yaml` in `results/{version}/`),
- backtest inputs used,
- output result files,
- evaluation summary,
- and whether the version is superseded / failed / exploratory / promoted.

**Rationale**: Extends the README's version-directory discipline into a broader
research record-keeping obligation. The README's roadmap explicitly proposes
per-version config snapshots (Tier 4.1) — this constitution elevates that from
recommendation to requirement.

---

### Article VII — Repository Rules in the README Are Binding

Any explicit operational rule, lookup priority, workflow requirement, result path
convention, or evaluation convention described in the README is binding on all future
specs unless superseded by an updated constitution amendment.

This includes, but is not limited to:

- directory conventions,
- file lookup priority (tagged → versioned → config → shared fallback),
- versioned result storage,
- evaluation conventions (`eval.py` metrics),
- subset testing conventions (`--orders-tag`),
- and safety / reproducibility conventions such as per-process DB isolation.

---

### Article VIII — Future README Additions Automatically Inherit Force

Future README additions that introduce new operational constraints, environment
requirements, workflow rules, evaluation standards, or archival conventions SHALL
automatically be treated as binding for new specs, unless they conflict with this
constitution.

In case of conflict, precedence is:

1. This constitution
2. Latest README
3. Older specs
4. Local implementation habits

---

### Article IX — Every Spec Must Declare the Expected Benchmark Delta

Every strategy spec MUST explicitly state:

- which metric is the primary improvement target: TWAP saving, VWAP saving, or
  TCA saving;
- whether any trade-off against completion rate, cancel rate, or tail aggressiveness
  is permitted and to what degree;
- which metrics are primary objectives and which are constraints (floors / ceilings).

---

## 4. Mandatory Contents of Every Strategy Spec

Every new strategy spec MUST include all of the following sections.

### 4.1 Strategy Identity

- Version (`vX.Y`)
- Codename
- Parent version / baseline
- Status (`draft` / `testing` / `archived` / `promoted`)
- Owner

### 4.2 Problem

Describe the concrete execution problem being solved.
MUST be phrased in observable terms, not abstract ambition.

### 4.3 Hypothesis

State why this change should improve execution quality.

### 4.4 Template Reference

State which strategy template the work derives from:

- baseline TWAP template (`v1.0`), or
- a named descendant version.

### 4.5 Change Surface

List exactly which files / modules / behaviors are expected to change.

Common surfaces per the README structure:

- `twap_strategy.py`
- `eval.py`
- `run_backtest.py`
- `generate_parent_orders.py`
- `config/strategy.yaml` / results organization

### 4.6 Environment & Dependencies

MUST state that execution uses the README-defined venv (`../optimal_execution/.venv/`)
and associated external paths / dependencies.

### 4.7 Experiment Plan

MUST define:

- dates,
- sample mode / subset tag if any,
- parent order generation requirements,
- run command pattern,
- evaluation command pattern.

### 4.8 Performance Feedback Plan

MUST define:

- what metrics will be reported (TWAP saving, VWAP saving, TCA saving, completion),
- against which version they will be compared,
- where those results will be stored.

### 4.9 Acceptance Criteria

MUST be measurable. Examples:

- improves VWAP saving without unacceptable completion loss,
- preserves zero-overfill guarantee,
- does not break subset workflow,
- remains reproducible under versioned outputs.

### 4.10 Archival Record

MUST define what gets saved:

- config snapshot (`strategy_{version}.yaml`),
- result YAMLs,
- evaluation summary,
- notes,
- status outcome.

---

## 5. Mandatory Behavioral Rules for Implementation

### Rule A — No Unversioned Material Strategy Change

Any material strategy change without a new version identifier is prohibited.

### Rule B — No Result Overwrite

New experiments MUST NOT overwrite prior version results.
Aligned with the README's "results never overwrite each other" workflow.

### Rule C — No Strategy Iteration Without Evaluation

Backtest-only iterations are incomplete.
A valid iteration requires evaluation output from `eval.py`.

### Rule D — No Hidden Template Drift

If a strategy diverges from its parent template, the divergence MUST be explicitly
documented in the spec.

### Rule E — No Environment Drift by Default

A spec MUST NOT casually introduce a new environment, interpreter, or
package-management assumption.

### Rule F — No Undocumented Subset Workflow

If `--orders-tag` or subset testing is involved, the spec MUST define how tagged
inputs, results, and evaluations are stored and compared.

### Rule G — Preserve Reproducibility

Specs MUST preserve or improve:

- deterministic organization of artifacts,
- versioned result storage,
- config traceability,
- and safe multi-run execution assumptions (per-process DB isolation).

---

## 6. Standard Naming and Archival Convention

Every strategy version MUST follow this metadata convention:

| Field | Format / Example |
|-------|-----------------|
| Version | `vX.Y` (e.g., `v1.1`) |
| Codename | Short human-readable alias (e.g., `Falcon`, `Quartz`, `Pulse`) |
| Experiment key | `{version}_{codename}` (e.g., `v1.1_Falcon`) |
| Parent | Previous baseline or experimental branch version |
| Archive folder | `results/{version}/` |

Required files per version directory:

- `strategy_{version}.yaml` — config snapshot (MANDATORY per Article VI)
- `spec_{version}_{codename}.md` — strategy spec
- `eval_summary_{version}_{codename}.md` — evaluation summary
- `decision_log_{version}_{codename}.md` — outcome record

---

## 7. Definition of Done for Any Strategy Iteration

A strategy iteration is considered complete only when ALL of the following are true:

1. A spec exists and complies with this constitution.
2. The strategy is derived from a declared template.
3. A new version and codename are assigned.
4. Execution used the mandated virtual environment.
5. Backtest inputs and outputs are saved in the versioned location.
6. Evaluation metrics are produced via `eval.py`.
7. Performance is compared against a baseline or parent version.
8. The iteration status is recorded as `promoted` / `rejected` / `archived` /
   `exploratory`.
9. Repository README rules have been checked for compliance.

---

## 8. Recommended Spec Template

Use this template when running `/speckit.specify` for a strategy iteration.

```md
# Strategy Spec

## Identity
- Version:
- Codename:
- Parent Version:
- Status:
- Owner:

## Problem
- What concrete execution problem is being addressed?

## Hypothesis
- Why should this change improve performance?

## Benchmark Delta (Article IX)
- Primary target metric: [ ] TWAP saving  [ ] VWAP saving  [ ] TCA saving
- Permitted trade-offs (completion rate, cancel rate, tail aggressiveness):
- Secondary metrics treated as constraints:

## Template Reference
- Base template:
- Inherited invariants:
- Intended deviations:

## Change Surface
- Files/modules expected to change:
- Files/modules intentionally unchanged:

## Environment
- Required venv: ../optimal_execution/.venv/
- External dependencies/path assumptions:
- README constraints checked: yes/no

## Experiment Plan
- Dates:
- Sample mode:
- Orders tag:
- Parent order generation plan:
- Backtest commands:
- Evaluation commands:

## Performance Feedback Plan
- Required metrics:
- Comparison baseline:
- Storage location:

## Acceptance Criteria
- Metric thresholds:
- Completion constraints:
- Overfill / safety constraints:
- Reproducibility constraints:

## Archival Plan
- Config snapshot: results/{version}/strategy_{version}.yaml
- Saved outputs:
- Eval summary:
- Final decision record:
```

---

## 9. Amendment Rule

This constitution may be amended only by an explicit change that:

- states the modified article,
- explains why the old rule is insufficient,
- and remains consistent with the repository's benchmarkability, reproducibility,
  and archival discipline.

If the README adds new mandatory operational practices, new specs MUST follow them
immediately unless this constitution explicitly carves out an exception.

---

## Governance

This constitution supersedes all other local practices, conventions, and prior
informal agreements for strategy specification work in this repository.

**Amendment procedure**: Any amendment MUST update this file with a revised version
number, state the modified article, and explain the rationale. Amendments that remove
or redefine existing articles increment MAJOR; additions of new articles or sections
increment MINOR; clarifications increment PATCH.

**Compliance review**: Every strategy spec MUST include a "Constitution Check" section
(as seen in `plan-template.md`) confirming compliance with Articles I–IX before
backtest execution begins.

**Versioning policy**: Follow semantic versioning — MAJOR.MINOR.PATCH.

**Precedence hierarchy**:

1. This constitution
2. Latest README
3. Older specs
4. Local implementation habits

**Version**: 1.0.0 | **Ratified**: 2026-03-23 | **Last Amended**: 2026-03-23
