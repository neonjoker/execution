# Strategy Spec: Adaptive TWAP v1 (Pulse)

**Feature Branch**: `003-adaptive-twap-v1`
**Created**: 2026-03-24
**Status**: Draft
**Input**: 基于 `.doc/adaptive_twap_v1_spec.md` 实现 Adaptive TWAP 首轮 MVP：新增 Fill 模型与 Drift 模型，其余用公式代理，最小侵入式接入现有 twap_strategy.py。

---

## Identity

- **Version**: v1.1
- **Codename**: Pulse
- **Parent Version**: v1.0 (baseline TWAP)
- **Status**: Draft
- **Owner**: —

---

## Clarifications

### Session 2026-03-24

- Q: StateBuilder 在训练阶段（HDB 数据源）与回测阶段（引擎回调）的字段格式是否一致，如何处理？ → A: StateBuilder 内部支持 online/offline 双路径，通过参数区分两种数据格式，无需在外部做转换。
- Q: Fill 数据集的 5 秒窗口成交量（fill_prob_5s / fill_ratio_5s）标签来源？ → A: 通过 HDB `SHStepTrade`/`SZStepTrade` 精确统计 `[submit_time, submit_time+5s]` 内成交量，不使用 child_orders 的总成交量近似。
- Q: Drift 数据集的 mid 价格（mid_t0、mid_t10）来源？ → A: HDB `SecurityTick` 的 bid1/ask1 均值，选取最近 t0 及 t0+10s 时刻的快照。
- Q: 多日期 child_orders parquet 如何获取？ → A: 先对多个历史日期运行基线回测（`adaptive.enabled: false`），批量生成 `child_orders_{date}.parquet`，再统一构建数据集。
- Q: 多日期基线回测使用哪组母单文件？ → A: 先运行 `generate_parent_orders.py` 为每个目标日期生成标准 `parent_orders_{date}.yaml`，再用这些文件跑基线回测。

---

## Problem

现有 `twap_strategy.py`（v1.0）在正常阶段始终以 mid 价格挂被动限价单，无法感知：

1. 当前盘口条件下挂单被动成交的概率是否极低（如宽 spread、对手盘量薄），导致大量无效等待；
2. 未来短期价格是否正朝母单不利方向漂移，应提前激进补量；
3. 当前紧迫度（剩余量 / 剩余时间）是否已需要切换更激进动作。

结果表现为：无效挂单多、尾盘补量压力大、TWAP saving 提升空间明显。

---

## Hypothesis

在现有 TWAP 骨架上，插入以下两个预测模型并用打分机制选择最优子单动作，可在不破坏策略结构的前提下改善执行质量：

1. **Fill 模型**：预测候选动作在未来 5 秒内能成交多少（fill_prob_5s + fill_ratio_5s），量化被动挂单的有效性。
2. **Drift 模型**：预测未来 10 秒内价格朝母单不利方向的漂移幅度（signed_drift_10s_bp），量化等待的风险。

通过打分函数融合 fill 预测、drift 惩罚、即时成本估算和紧迫度，在每个 slot 选出最优候选动作：
- 低 fill 概率 + 高 drift 场景下更主动激进；
- 高 fill 概率 + 低 drift 场景下更稳被动成交；
- 高紧迫度时禁止过于被动的动作。

---

## Benchmark Delta (Article IX)

- **Primary target metric**: TWAP saving（bp）均值提升
- **Secondary metrics (constraints)**:
  - Completion rate：不得低于 v1.0 基线
  - Child order 数量：不得过度膨胀（建议 ≤ 1.5×）
  - 尾盘补量压力（tail fill ratio）：不得明显恶化
- **Permitted trade-offs**:
  - 在 completion 不降的前提下，允许 TWAP saving 小幅波动（±5%）
  - 允许激进场景下 cancel rate 略升

---

## Template Reference

- **Base template**: `twap_strategy.py` v1.0（time-sliced TWAP）
- **Inherited invariants**:
  - `on_timer` 驱动（3 秒定时器）
  - `pending_orders / pending_filled / active_pending_by_parent / trade_log` 状态体系
  - `_collect_stale_cancels()` 超时撤单逻辑
  - `_prepare_child_order()` 订单构造
  - `_process_tail_fill()` 尾盘补量逻辑
  - Child orders parquet 产出格式
- **Intended deviations**:
  - 正常阶段 `_process_twap_slot()` 内部动作决策逻辑替换为候选动作生成 + 打分 + 选择
  - 新增 `adaptive_mode` 开关，`false` 时退回原始 TWAP 行为

---

## Change Surface

### Files / modules expected to change

| 文件 | 变更说明 |
|------|---------|
| `twap_strategy.py` | 最小侵入修改：导入新模块、在 `_process_twap_slot()` 插入 adaptive 分支 |
| `config/strategy.yaml` | 新增 adaptive 模块的所有可配置参数 |
| `features/state_builder.py` | **新增**：构造决策时刻 state dict |
| `models/fill_model.py` | **新增**：加载 Fill 模型，提供 `predict_fill(state, action)` 接口 |
| `models/drift_model.py` | **新增**：加载 Drift 模型，提供 `predict_drift(state)` 接口 |
| `strategy/action_generator.py` | **新增**：生成候选动作（PASSIVE_BEST / PASSIVE_IMPROVE / AGGRESSIVE_CROSS / AGGRESSIVE_PLUS） |
| `strategy/action_scorer.py` | **新增**：cost 公式、urgency 公式、打分函数、决策日志 |
| `training/build_fill_dataset.py` | **新增**：从真实 child orders + HDB 构造 Fill 训练集 |
| `training/build_drift_dataset.py` | **新增**：从母单窗口等间隔采样 + HDB 构造 Drift 训练集 |
| `training/train_fill_model.py` | **新增**：训练 XGBoost fill 分类器 + 回归器 |
| `training/train_drift_model.py` | **新增**：训练 XGBoost drift 回归器 |

### Files / modules intentionally unchanged

- `run_backtest.py`（runner 骨架）
- `eval.py`（评估逻辑）
- `generate_parent_orders.py`
- `monitor/`（监控服务）
- `monitor-ui/`（前端）

---

## User Scenarios & Testing

### User Story 1 — 离线构造训练数据集 (Priority: P1)

量化研究员有真实机构子单数据（child_orders parquet）和 HDB 市场数据访问权限，需要构造干净的 Fill 模型和 Drift 模型训练集，严格避免未来信息泄漏。

**Why this priority**: 没有训练集就没有模型，是整个 adaptive 系统的基础前提。

**Independent Test**: 可独立运行 `build_fill_dataset.py` 和 `build_drift_dataset.py`，产出 parquet 文件并通过时间一致性检查。

**Acceptance Scenarios**:

1. **Given** child_orders_20251219.parquet 存在、HDB 可访问，**When** 运行构造脚本，**Then** 产出 fill_dataset_20251219.parquet，包含 state 特征列、action 编码列、fill_prob_5s 和 fill_ratio_5s 标签列，且特征列均来自 t0 及之前。
2. **Given** 同上，**When** 运行 drift 数据集构造脚本，**Then** 产出 drift_dataset_20251219.parquet，包含每 3 秒采样的决策时刻 state 特征列和 signed_drift_10s_bp 标签列。
3. **Given** 有异常样本（ask1 ≤ bid1、停牌、盘口缺失），**When** 构造数据集，**Then** 该类样本被自动丢弃，不污染训练集。
4. **Given** 同一日期有多个母单对应同一只股票，**When** 构造数据集，**Then** 该股票 HDB 数据只被读取一次，各母单共享同一次查询结果。

---

### User Story 2 — 离线训练 Fill 模型与 Drift 模型 (Priority: P1)

研究员有构造好的训练集，需要训练并保存两个预测模型，并通过离线评估验证模型质量。

**Why this priority**: 模型是 adaptive 分支的核心组件，必须先于策略接入完成。

**Independent Test**: 可独立运行训练脚本，产出模型文件和评估报告，无需启动策略或回测引擎。

**Acceptance Scenarios**:

1. **Given** fill 训练集（按日期切分 train/valid/test），**When** 运行训练脚本，**Then** 产出模型文件（含分类器 + 回归器），并在 test set 上报告 AUC / logloss / fill_ratio MAE。
2. **Given** drift 训练集，**When** 运行训练脚本，**Then** 产出模型文件，并报告 MAE / sign accuracy / top-bottom quantile spread。
3. **Given** 模型按日期切分（不随机切分），**When** 在 test 日期集上评估，**Then** 不同动作 bucket 的 expected_fill_qty 排序符合直觉（激进 > 被动）。

---

### User Story 3 — 策略接入 adaptive 模式并回测 (Priority: P2)

回测工程师启用 `adaptive_mode=true`，以相同母单和日期对比 adaptive v1 与 baseline TWAP v1.0 的执行质量。

**Why this priority**: 验证 adaptive 逻辑整体是否改善执行，是本次迭代的核心验收。

**Independent Test**: 可独立运行回测命令对比两个版本，无需人工干预。

**Acceptance Scenarios**:

1. **Given** `adaptive_mode=true`、模型文件已存在，**When** 运行 `python run_backtest.py --workers 4`，**Then** 回测正常完成，结果存入 `results/v1.1/`，decision log 同步产出。
2. **Given** `adaptive_mode=false`（或模型文件缺失），**When** 运行同样命令，**Then** 策略退回原始 mid 挂单行为，结果与 v1.0 基本一致。
3. **Given** adaptive 模式回测完成，**When** 运行 `python eval.py`，**Then** 输出 TWAP saving、completion rate、child order 数量等对比指标。

---

### User Story 4 — 决策日志审查 (Priority: P2)

研究员需要审查 adaptive 策略在每次决策时的候选动作、预测值和最终选择，以便调参和调试。

**Why this priority**: 决策可解释性是首版验收的必要条件（设计文档 §15）。

**Independent Test**: 可在单日回测后直接读取决策日志文件验证，无需重新运行回测。

**Acceptance Scenarios**:

1. **Given** adaptive 模式回测完成，**When** 查看 decision log，**Then** 每条记录包含：timestamp、symbol、parent_order_id、state 核心字段、候选动作列表、每个动作的 fill_hat / drift_hat / cost_hat / urgency_score / total_score、最终 chosen_action。
2. **Given** urgency_score 超过 high_threshold，**When** 查看对应决策日志，**Then** PASSIVE_BEST 动作被标记为 blocked。

---

### Edge Cases

- 当盘口快照缺失（tick 间隔过长）时，state_builder 返回 None，策略退回原始 mid 挂单；
- 当模型文件路径配置缺失或文件损坏时，adaptive 分支自动降级为原始 TWAP，并输出 warning，不抛出异常；
- 当 shortfall ≤ 0 时（已超前成交），不生成候选动作，沿用原策略逻辑；
- 当 child_qty 经 round_lot 后为 0 时，不发单；
- 跨中午休市（11:30–13:00）的 drift label 窗口应丢弃；
- 同一只股票对应多个活跃母单时，on_timer 批量推理一次，不重复计算特征。

---

## Requirements

### Functional Requirements

**数据与特征**

- **FR-001**: `features/state_builder.py` 必须在线与离线共用同一套逻辑，构造包含母单状态、盘口状态、短期市场特征、日内上下文的完整 state dict（见设计文档 §5）。StateBuilder 内部支持 online/offline 双路径：online 路径接收回测引擎 `on_security_tick` 回调字典格式；offline 路径接收 HDB `SecurityTick` 格式；通过 `source='online'|'offline'`（或等效参数）区分，各路径独立解析字段后统一输出 state dict。
- **FR-002**: 盘口特征必须来自 t0 时刻及之前的最近 SecurityTick 快照；短期市场特征必须基于过去滚动窗口计算，不得包含 t0 之后的数据。
- **FR-003**: 同一只股票在同一 on_timer 周期内只允许计算一次特征，结果共享给该周期内所有对应母单。

**数据集构造**

- **FR-004**: `build_fill_dataset.py` 必须从真实子单委托时刻向后最近匹配 HDB `SecurityTick`，按委托价与盘口关系反推 action_type；`fill_prob_5s` 和 `fill_ratio_5s` 标签必须通过查询 HDB `SHStepTrade`/`SZStepTrade` 精确统计 `[submit_time, submit_time+5s]` 内的成交量计算，不得以 child_orders 的总 `filled_volume` 近似替代。
- **FR-005**: `build_drift_dataset.py` 必须在每个母单执行窗口内每 3 秒采一个决策点；`signed_drift_10s_bp` 标签通过 HDB `SecurityTick` 的 bid1/ask1 均值计算 mid 价格，分别取最近 t0 及 t0+10s 时刻的快照，跨休市或超出执行窗口的样本须丢弃。
- **FR-006**: 两个数据集的训练 / 验证 / 测试切分必须按日期进行，禁止随机切分。
- **FR-007**: 同一股票同一日期的 HDB 数据在构造数据集时只读取一次，支持并行计算多个母单特征。HDB 访问必须使用 `import hdb; db = hdb.DB(r"D:/hdb_data")` 方式（参考 `.doc/hdb.md`），不得依赖 `hft_py` 内部接口。

**模型**

- **FR-008**: Fill 模型必须以 `[state + action]` 为输入，同时输出 fill_prob_5s（二分类）和 fill_ratio_5s（回归），并提供合成接口 `expected_fill_qty_5s = fill_prob * fill_ratio * order_qty`。
- **FR-009**: Drift 模型必须以 `state` 为输入，输出 `signed_drift_10s_bp`（回归，正值表示对母单不利）。
- **FR-010**: 两个模型首版使用 XGBoost，模型路径通过配置指定；模型接口需支持批量输入以支持在线批量推理。

**动作生成与打分**

- **FR-011**: `action_generator.py` 必须在 shortfall > 0 时生成 4 类候选动作（PASSIVE_BEST / PASSIVE_IMPROVE / AGGRESSIVE_CROSS / AGGRESSIVE_PLUS），价格由盘口实时计算，数量由 `child_qty` 公式统一给出。
- **FR-012**: `action_scorer.py` 必须实现即时成本公式和 urgency_score 公式（见设计文档 §8），所有系数（c_passive、alpha_impact、w_u、w_l、w_t 等）必须配置化。
- **FR-013**: 打分函数必须实现 `score(a) = w_fill * fill_value(a) - w_cost * cost_bp(a) - w_drift * adverse_penalty(a)`，所有权重和阈值配置化。
- **FR-014**: 硬约束必须实现：urgency_score < low_threshold 时禁止 AGGRESSIVE_PLUS；urgency_score > high_threshold 时禁止 PASSIVE_BEST。

**策略接入**

- **FR-015**: `twap_strategy.py` 必须支持 `adaptive_mode` 开关（默认 `false`），`true` 时使用候选动作打分，`false` 时完全退回原始 mid 挂单逻辑。
- **FR-016**: 原有 `_collect_stale_cancels()`、`_prepare_child_order()`、`_process_tail_fill()` 必须在 adaptive 模式下保持不变。
- **FR-017**: on_timer 每次批量推理当前 slot 内所有需要决策的母单，不逐个推理，避免重复特征计算。
- **FR-018**: 模型文件不存在时必须自动降级为原始 TWAP 逻辑，并打印 warning，不允许抛出异常中断回测。

**日志与配置**

- **FR-019**: 每次动作决策必须向决策日志写入：timestamp、symbol、parent_order_id、state 核心字段摘要、候选动作及各自的 fill_hat / drift_hat / cost_hat / urgency_score / total_score、blocked 标记、最终 chosen_action。
- **FR-020**: 所有时间窗口（τ_fill、τ_drift）、模型路径、权重（w_fill、w_cost、w_drift、gamma_u）、阈值（urgency low/high threshold）、流动性预算系数（k_depth、k_flow、alpha_impact）必须集中在 `config/strategy.yaml` 中配置，不得在代码中硬编码。

### Key Entities

- **State**: 决策时刻的完整市场 + 母单上下文，由 state_builder 构造；在线与离线共用同一结构
- **Action**: 候选子单动作，包含 action_type（4 类）、order_price、order_qty、price_offset_ticks
- **FillDataset**: 以真实子单为行的训练集，包含 state + action + fill label
- **DriftDataset**: 以决策时刻为行的训练集，包含 state + drift label
- **DecisionLog**: 每次 slot 决策产出的结构化日志记录（jsonl 格式）

---

## Success Criteria

### Measurable Outcomes

- **SC-001**: Adaptive 模式下 TWAP saving 均值不低于 v1.0 基线，首版目标为提升 ≥ 0 bp（不倒退）
- **SC-002**: Completion rate ≥ v1.0 基线的 99%
- **SC-003**: `adaptive_mode=false` 时回测结果与 v1.0 偏差 < 0.1%（功能等价验证通过）
- **SC-004**: 决策日志完整，每个 slot 每个母单均有记录，可被解析为结构化 DataFrame
- **SC-005**: 数据集构造脚本通过时间一致性检查（特征列无未来泄漏）
- **SC-006**: Fill 模型在 test set 上 AUC ≥ 0.6；Drift 模型 sign accuracy ≥ 52%（首版宽松阈值）
- **SC-007**: 模型文件缺失时回测不崩溃，自动降级并输出 warning

---

## Environment

- **Required venv**: `../optimal_execution/.venv/`（activation: `D:/GTHT/optimal_execution/.venv/Scripts/activate`）
- **External dependencies / path assumptions**:
  - HDB 访问：参考 `hdb.md` 的查询方式（SecurityTick、SHStepTrade/SZStepTrade、SecurityKdata）
  - 真实 child orders：`results/v1.0/child_orders_20251219.parquet`（及后续日期）
  - 新增 Python 依赖：`xgboost`、`polars`（用于并行数据集构造加速）
- **README constraints checked**: yes

---

## Experiment Plan

- **Dates**: 多日期训练集（20251215–20251231 可用交易日），adaptive 验证使用样本外日期
- **Sample mode**: 全量（首版不做 subset 过滤）
- **Orders tag**: 不使用（标准 `parent_orders_{date}.yaml`）
- **Parent order generation plan**: 先运行 `generate_parent_orders.py` 为每个目标日期生成 `parent_orders_{date}.yaml`
- **多日期数据准备流程**（按序执行）:
  ```bash
  # Step 0: 生成各日期标准母单文件
  python generate_parent_orders.py  # 为所有目标日期生成 parent_orders_{date}.yaml

  # Step 1: 多日期基线回测（adaptive.enabled: false），生成 child_orders parquet
  python run_backtest.py --workers 4  # 结果存入 results/v1.0/child_orders_{date}.parquet
  ```
- **数据集构造命令**:
  ```bash
  python training/build_fill_dataset.py --date 20251219  # 对每个有 child_orders 的日期重复
  python training/build_drift_dataset.py --date 20251219
  ```
- **训练命令**:
  ```bash
  python training/train_fill_model.py
  python training/train_drift_model.py
  ```
- **Backtest commands**:
  ```bash
  # adaptive 模式（v1.1）
  python run_backtest.py --workers 4
  # baseline 对比（v1.0，adaptive_mode=false）
  python run_backtest.py --workers 4
  ```
- **Evaluation commands**:
  ```bash
  python eval.py
  ```

---

## Performance Feedback Plan

- **Required metrics**:
  - TWAP saving（bp），均值 + 分布（buy/sell、时段、流动性 bucket）
  - Completion rate（%）
  - Child order 数量 / 母单
  - Tail fill ratio（尾盘补量比例）
  - Cancel rate
  - Fill model：AUC、logloss、fill_ratio MAE
  - Drift model：MAE、sign accuracy、top-bottom quantile spread
- **Comparison baseline**: v1.0（原始 TWAP，adaptive_mode=false）
- **Storage location**: `results/v1.1/`

---

## Acceptance Criteria

- **AC-001**: Adaptive 模式 TWAP saving 均值不低于 v1.0 基线（首版只要不倒退即可）
- **AC-002**: Completion rate ≥ v1.0 基线的 99%
- **AC-003**: 不利 drift 场景下（drift_hat > threshold），模型导向的动作激进度不低于基线
- **AC-004**: `adaptive_mode=false` 时，回测结果与 v1.0 基线偏差 < 0.1%
- **AC-005**: 模型文件缺失时回测不崩溃，自动降级并 warning
- **AC-006**: 决策日志完整，可解析为 DataFrame
- **AC-007**: 数据集构造脚本通过时间一致性检查（特征无未来泄漏）
- **AC-008**: Fill 模型 test set AUC ≥ 0.6；Drift 模型 sign accuracy ≥ 52%

---

## Archival Plan

- **Config snapshot**: `results/v1.1/strategy_v1.1.yaml`
- **Saved outputs**:
  - `results/v1.1/results_{date}.yaml`
  - `results/v1.1/child_orders_{date}.parquet`
  - `results/v1.1/decision_log_{date}.jsonl`
  - `models/fill_model_v1.1.pkl`
  - `models/drift_model_v1.1.pkl`
  - `training/datasets/fill_dataset_{date}.parquet`
  - `training/datasets/drift_dataset_{date}.parquet`
- **Eval summary**: `results/v1.1/eval_summary_v1.1_Pulse.md`
- **Final decision record**: `results/v1.1/decision_log_v1.1_Pulse.md`（结论：promoted / rejected / archived）

---

## Assumptions

1. 真实 child orders parquet 包含委托时间、委托价格、委托量、实际成交量字段，格式与 `twap_strategy.py` 现有输出一致。
2. HDB 提供的 SecurityTick 快照时间精度为秒级，足以支持 5s/10s 窗口标签构造。
3. HDB 访问通过 `import hdb; db = hdb.DB(r"D:/hdb_data")` 实现（参考 `.doc/hdb.md`）；`SHStepTrade`/`SZStepTrade` 字段包含逐笔成交时间、价格、成交量、买卖方向，可用于精确统计 5s 窗口成交量。
4. Fill 数据集依赖多日期 child_orders parquet，需先运行 `generate_parent_orders.py` + 多日期基线回测生成；Drift 数据集仅依赖 parent_orders YAML 和 HDB 数据，可覆盖更多日期。
5. 首版 XGBoost 模型单机训练可接受（数据量 < 100 万行）。
6. 决策日志采用 jsonl 格式，对回测性能影响可忽略（缓存后批量落盘或异步写入）。
