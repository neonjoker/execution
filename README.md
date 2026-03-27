# Adaptive TWAP Execution — 操作手册

> 本文档覆盖三件事：**运行回测**、**生成训练数据集**、**训练模型**。

---

## 目录

1. [环境准备](#0-环境准备)
2. [运行回测](#1-运行回测)
3. [生成训练数据集](#2-生成训练数据集)
4. [训练模型](#3-训练模型)
5. [各版本完整流程速查](#4-各版本完整流程速查)

---

## 0. 环境准备

```bash
# 激活 venv（所有 Python 脚本均需此步骤）
D:/GTHT/optimal_execution/.venv/Scripts/activate

# 一次性安装自适应依赖
pip install xgboost joblib
```

所有命令均在 `D:/GTHT/execution/` 目录下执行。

---

## 1. 运行回测

### 1.1 版本与配置

回测输出目录由 `config/strategy.yaml` 中的 `version` 字段决定，输出到 `results/{version}/`。
**切换版本时，只需修改此字段，避免覆盖已有结果。**

| version 值 | 含义 |
|---|---|
| `v1.0` / `v1.0_monitored` | 基础均匀 TWAP |
| `v1.1` | 自适应 v1（Fill + Drift 模型） |
| `v1.2` | 自适应 v1.2（增加 RestingKeep + Toxicity 模型，含 Ledger） |

```yaml
# config/strategy.yaml
version: v1.0          # 修改此处切换版本

adaptive:
  enabled: false       # false = 基础 TWAP；true = 自适应模式
```

### 1.2 基础版回测（v1.0）

基础版使用均匀时间切片（每 30 秒一笔子单，中间价定价），不涉及任何模型推理。

> **关于特征计算的屏蔽**：当 `adaptive.enabled: false` 时，策略在启动阶段完全跳过
> `StateBuilder`、`ActionGenerator`、`ActionScorer`、`MarketEventBuilder` 的初始化；
> `on_t2t_tick` 中的逐笔委托/成交数据也不会被路由到任何特征构建器。
> 唯一保留的是用于 VWAP 基准计算的轻量 `_trade_buffer`（deque append，开销可忽略）。
> 因此**基础回测输出的 `child_orders_{date}.parquet` 是纯 TWAP 决策的结果，不受模型污染，
> 是构建 fill/resting_keep 训练集的正确输入。**

```bash
# 检查监控服务
curl -s http://localhost:8765/health
# 返回 {"status":"ok"} 则需带监控运行；无响应则直接运行

# 带监控（推荐）
set MONITOR_SERVER_URL=http://localhost:8765
python run_backtest.py --workers 4

# 不带监控
python run_backtest.py --workers 4

# 指定日期子集
python run_backtest.py --workers 4 --dates 20251215,20251216,20251217
```

默认日期：`20251215`–`20251231`（共 13 个交易日）。

### 1.3 自适应版回测（v1.1 / v1.2）

**前提：对应版本的模型文件已存在**（见第 3 节训练模型）。

```yaml
# config/strategy.yaml
version: v1.1          # 或 v1.2

adaptive:
  enabled: true
  fill_model_path:         models/fill_model_v1.2.pkl
  drift_model_path:        models/drift_model_v1.1.pkl
  resting_keep_model_path: models/resting_keep_model_v1.2.pkl   # v1.2 only
  toxicity_model_path:     models/toxicity_model_v1.2.pkl       # v1.2 only
```

```bash
set MONITOR_SERVER_URL=http://localhost:8765
python run_backtest.py --workers 4
```

### 1.4 回测产出

| 文件 | 说明 |
|---|---|
| `results/{version}/results_{date}.yaml` | 聚合绩效指标 |
| `results/{version}/decision_log_{date}.jsonl` | 逐笔决策日志（自适应模式） |
| `results/{version}/child_orders_{date}.parquet` | 每笔子单记录（训练数据来源） |

### 1.5 评估

```bash
python eval.py --dates 20251215,20251216,...,20251231 --tca
```

### 1.6 决策日志校验

```bash
# v1.1
python training/validate_decision_log.py --date 20251219

# v1.2（含安全报告）
python training/validate_decision_log.py --date 20251219 --results-dir results/v1.2
```

---

## 2. 生成训练数据集

### 2.1 数据来源总览

训练数据有两类原始来源：

```
TCA 原始数据（D:/tca_data/）
    └─ generate_parent_orders.py
           ├─ config/parent_orders_{date}.yaml    ← 母单列表
           └─ config/tca_benchmarks_{date}.yaml   ← TCA 基准

母单列表 + HDB 行情（D:/hdb_data/）
    └─ run_backtest.py（基础版，adaptive.enabled: false）
           └─ results/v1.1/child_orders_{date}.parquet  ← 子单记录
```

**依赖关系**：
- `build_toxicity_dataset_v2.py` / `build_drift_dataset.py` 仅依赖 `parent_orders_{date}.yaml`，不依赖子单
- `build_new_order_fill_v2.py` / `build_resting_keep_dataset.py` 依赖 `results/v1.1/child_orders_{date}.parquet`，**必须先完成 v1.1 版本的基础回测**

### 2.2 第一步：从 TCA 数据生成母单

```bash
# 单日
python generate_parent_orders.py --date 20251219

# 批量（逐日执行）
for date in 20251215 20251216 20251217 20251218 20251219 \
            20251222 20251223 20251224 20251225 20251226 \
            20251229 20251230 20251231; do
    python generate_parent_orders.py --date $date
done
```

- **输入**：`D:/tca_data/tca_info_{date}.parquet`、`D:/tca_data/tca_{date}.parquet`
- **输出**：`config/parent_orders_{date}.yaml`、`config/tca_benchmarks_{date}.yaml`
- **过滤**：A 股主板、order_qty ≥ 1000、duration ≥ 300s、real_completion ≥ 50%、HDB 行情可用
- **抽样**：买卖平衡，每只股票最多 2 单，最多 2000 单

### 2.3 第二步：运行基础回测生成子单

`build_new_order_fill_v2.py` 和 `build_resting_keep_dataset.py` 读取
`results/v1.1/child_orders_{date}.parquet`。需先以 `version: v1.1`、`adaptive.enabled: false` 跑一遍回测：

```bash
# config/strategy.yaml: version: v1.1, adaptive.enabled: false
python run_backtest.py --workers 4
```

drift/toxicity 数据集直接读母单 YAML，无需此步骤。

### 2.4 第三步：构建各训练数据集

所有脚本均支持 `--workers N` 并行，推荐 4 个 worker。

#### Fill 数据集（v1.2）

- **特征来源**：HDB `SecurityTick` + `SHStepOrder`/`SZStepOrder`（逐笔委托）、子单记录
- **标签**：`fill_prob_5s`、`fill_ratio_5s`、`fill_qty_10s`、`marketable_fill_proxy_1s/3s`
- **每行含义**：一笔子单在提交时刻的市场状态快照

```bash
python training/build_new_order_fill_v2.py \
    --dates 20251215,20251216,20251217,20251218,20251219,20251222,20251223,20251224,20251225,20251226,20251229,20251230,20251231 \
    --workers 4
# 输出: training/datasets/new_order_fill_v2_{date}.parquet
```

#### Resting Keep 数据集

- **特征来源**：HDB `SecurityTick` + 逐笔成交，子单记录
- **标签**：`keep_fill_prob_3s/5s`、`keep_fill_qty_3s/5s`
- **每行含义**：某笔挂单存活期间，每 2 秒或事件触发时的状态观测

```bash
python training/build_resting_keep_dataset.py \
    --dates 20251215,20251216,20251217,20251218,20251219,20251222,20251223,20251224,20251225,20251226,20251229,20251230,20251231 \
    --workers 4
# 输出: training/datasets/resting_keep_{date}.parquet
```

#### Toxicity / Drift v2 数据集

- **特征来源**：HDB `SecurityTick` + 逐笔成交，母单 YAML（不依赖子单）
- **标签**：`adverse_selection_bp`（主标签，5s microprice 漂移，方向调整）、`signed_mid_drift_5s/10s_bp`
- **每行含义**：母单执行窗口内，每隔约 5s 采样一次的市场状态

```bash
python training/build_toxicity_dataset_v2.py \
    --dates 20251215,20251216,20251217,20251218,20251219,20251222,20251223,20251224,20251225,20251226,20251229,20251230,20251231 \
    --workers 4
# 输出: training/datasets/toxicity_v2_{date}.parquet
```

#### Drift 数据集（v1.1 遗留）

```bash
python training/build_drift_dataset.py \
    --dates 20251215,20251216,20251217,20251218,20251219,20251222,20251223,20251224,20251225,20251226,20251229,20251230,20251231 \
    --workers 4
# 输出: training/datasets/drift_dataset_{date}.parquet
```

---

## 3. 训练模型

所有训练脚本均从 repo 根目录执行，输出 `.pkl` 到 `models/`。
训练集按时间分割（末 2 日验证、末 2 日测试），**不做随机打乱**。

### 3.1 Fill 模型（v1.2）

- **算法**：XGBoost 分类器（fill_prob）+ 回归器（fill_ratio）
- **模型文件**：`models/fill_model_v1.2.pkl`

```bash
python training/train_fill_model.py \
    --dataset-glob "training/datasets/new_order_fill_v2_*.parquet" \
    --output models/fill_model_v1.2.pkl
```

### 3.2 Drift 模型（v1.1）

- **算法**：XGBoost 回归器
- **标签**：`signed_drift_10s_bp`（10s 中间价漂移，方向调整）
- **模型文件**：`models/drift_model_v1.1.pkl`

```bash
python training/train_drift_model.py \
    --dataset-glob "training/datasets/drift_dataset_*.parquet" \
    --output models/drift_model_v1.1.pkl
```

### 3.3 Resting Keep 模型（v1.2）

- **算法**：XGBoost 分类器（keep_fill_prob_5s）+ 回归器（keep_fill_qty_5s）
- **验证**：SC-010（top/bottom 四分位 keep_fill_prob_5s 区分度）
- **模型文件**：`models/resting_keep_model_v1.2.pkl`

```bash
python training/train_resting_keep_model.py \
    --dataset-glob "training/datasets/resting_keep_*.parquet" \
    --output models/resting_keep_model_v1.2.pkl
```

### 3.4 Toxicity 模型（v1.2）

- **算法**：XGBoost 回归器
- **标签**：`adverse_selection_bp`（5s microprice 漂移，方向调整）
- **验证**：SC-011（top/bottom 十分位 realized drift 差异）
- **模型文件**：`models/toxicity_model_v1.2.pkl`

```bash
python training/train_toxicity_model.py \
    --dataset-glob "training/datasets/toxicity_v2_*.parquet" \
    --output models/toxicity_model_v1.2.pkl
```

---

## 4. 各版本完整流程速查

### v1.0（基础 TWAP，用于生成训练原始数据）

```
1. 生成母单：generate_parent_orders.py（13 日）
2. config/strategy.yaml → version: v1.0, adaptive.enabled: false
3. 运行回测：run_backtest.py --workers 4
4. 评估：eval.py --tca
```

### v1.1（Fill + Drift 自适应）

```
前置：完成 v1.0 基础回测（获取 child_orders）

# 构建数据集
1. build_fill_dataset.py --workers 4
2. build_drift_dataset.py --workers 4

# 训练模型
3. train_fill_model.py  → models/fill_model_v1.1.pkl
4. train_drift_model.py → models/drift_model_v1.1.pkl

# 运行回测
5. config/strategy.yaml → version: v1.1, adaptive.enabled: true
6. run_backtest.py --workers 4
7. validate_decision_log.py
```

### v1.2（完整 Ledger 自适应）

```
前置：以 version: v1.1、adaptive.enabled: false 跑一遍基础回测（获取 child_orders）

# 构建数据集
1. build_new_order_fill_v2.py --workers 4
2. build_resting_keep_dataset.py --workers 4
3. build_toxicity_dataset_v2.py --workers 4
4. build_drift_dataset.py --workers 4（如需重训 drift 模型）

# 训练模型
5. train_fill_model.py \
       --dataset-glob "training/datasets/new_order_fill_v2_*.parquet" \
       --output models/fill_model_v1.2.pkl
6. train_resting_keep_model.py → models/resting_keep_model_v1.2.pkl
7. train_toxicity_model.py     → models/toxicity_model_v1.2.pkl
8. train_drift_model.py        → models/drift_model_v1.1.pkl（可复用 v1.1 的）

# 运行回测
9.  config/strategy.yaml → version: v1.2, adaptive.enabled: true
10. run_backtest.py --workers 4
11. validate_decision_log.py --results-dir results/v1.2
```

---

## 附：child_orders parquet schema

| 列名 | 类型 | 说明 |
|---|---|---|
| `cl_id` | int | 子单序号（当日唯一） |
| `parent_order_id` | str | `{symbol}_{side}_{start_time}` |
| `symbol` | str | 如 `SH.600000` |
| `side` | int | 1=买，2=卖 |
| `volume` | int | 委托量（股） |
| `price` | float | 委托价（元） |
| `submit_time` | datetime | 子单提交时刻 |
| `fill_status` | str | `filled` / `partial` / `rejected` / `cancelled` |
| `filled_volume` | int | 实际成交量 |
| `filled_turnover` | float | 成交金额（元） |
