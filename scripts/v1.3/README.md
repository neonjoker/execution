# v1.3 Batch Scripts

这个目录存放 `005-adaptive-twap-v13` 的批处理入口，用于把 v1.3 的数据生成、模型训练、回测验证和问题定位流程固定下来。

## 目录结构

- [00_run_all.bat](D:/GTHT/execution/scripts/v1.3/00_run_all.bat): 一次性执行完整 v1.3 流程
- [01_build_datasets.bat](D:/GTHT/execution/scripts/v1.3/01_build_datasets.bat): 生成 v1.3 所需训练数据集
- [02_train_models.bat](D:/GTHT/execution/scripts/v1.3/02_train_models.bat): 训练 v1.3 模型
- [03_run_backtest.bat](D:/GTHT/execution/scripts/v1.3/03_run_backtest.bat): 执行回测与验证分析
- [_common.bat](D:/GTHT/execution/scripts/v1.3/_common.bat): 公共日志与步骤执行助手
- [99_cleanup_artifacts.bat](D:/GTHT/execution/scripts/v1.3/99_cleanup_artifacts.bat): 清理烟测/无效产物，默认仅预览
- `logs/`: 每次批处理运行的日志目录

## 总流程

```mermaid
flowchart TD
    A["03_run_backtest.bat (bootstrap)"] --> B["results/v1.3/results_{date}.yaml"]
    A --> C["results/v1.3/decision_log_{date}.jsonl"]
    A --> D["results/v1.3/child_orders_{date}.parquet"]
    A --> E["results/v1.3/safety_report_{date}.json"]

    D --> F["01_build_datasets.bat"]
    C --> F
    F --> G["training/datasets/new_order_fill_v3_{date}.parquet"]
    F --> H["training/datasets/resting_keep_v3_{date}.parquet"]
    F --> I["training/datasets/toxicity_v3_{date}.parquet"]
    F --> J["training/datasets/institution_action_distill_{date}.parquet"]

    G --> K["02_train_models.bat"]
    H --> K
    I --> K
    J --> K
    K --> L["models/fill_model_v1.3.pkl"]
    K --> M["models/resting_keep_model_v1.3.pkl"]
    K --> N["models/toxicity_model_v1.3.pkl"]
    K --> O["models/institution_policy_prior_v1.3.pkl"]

    L --> P["03_run_backtest.bat (final)"]
    M --> P
    N --> P
    O --> P
    P --> Q["最终 v1.3 results / decision_log / child_orders / safety_report"]
    P --> R["analyze_stale_orders / trigger_activation / incomplete_orders / institution_prior_alignment"]
```

## 每一步在做什么

### 1. Bootstrap 回测

入口：`03_run_backtest.bat`

目的：
- 先跑一轮 v1.3 回测
- 生成策略派生数据集所必需的 `child_orders`
- 同时拿到初版 `decision_log`

主要输出：
- `results/v1.3/results_{date}.yaml`
- `results/v1.3/decision_log_{date}.jsonl`
- `results/v1.3/child_orders_{date}.parquet`
- `results/v1.3/safety_report_{date}.json`

这些输出的作用：
- `child_orders_{date}.parquet` 是 fill / resting_keep 数据集的上游输入
- `decision_log_{date}.jsonl` 是行为分析和诊断脚本的输入
- `results_{date}.yaml` 是汇总绩效和 incomplete-order 分析的输入

### 2. 数据集生成

入口：`01_build_datasets.bat`

目的：
- 把回测结果和 HDB / TCA 数据转成可训练的数据集

生成的数据：
- `training/datasets/new_order_fill_v3_{date}.parquet`
  - 来源：`results/v1.3/child_orders_{date}.parquet` + HDB
  - 用途：训练 `fill_model_v1.3.pkl`
- `training/datasets/resting_keep_v3_{date}.parquet`
  - 来源：`results/v1.3/child_orders_{date}.parquet` + HDB
  - 用途：训练 `resting_keep_model_v1.3.pkl`
- `training/datasets/toxicity_v3_{date}.parquet`
  - 来源：`config/parent_orders_{date}.yaml` + HDB
  - 用途：训练 `toxicity_model_v1.3.pkl`
- `training/datasets/institution_action_distill_{date}.parquet`
  - 来源：`D:/tca_data/tca_info_{date}.paquet` + `D:/tca_data/tca_{date}.paquet` + HDB
  - 用途：训练 `institution_policy_prior_v1.3.pkl`

联动关系：
- fill / keep 数据集依赖 v1.3 回测产出的 `child_orders`
- toxicity 数据集不依赖 `child_orders`
- institution distill 数据集不依赖策略 `child_orders`，但会复用同一套状态构造逻辑

### 3. 模型训练

入口：`02_train_models.bat`

目的：
- 基于 v1.3 数据集训练四类模型

生成的模型：
- `models/fill_model_v1.3.pkl`
- `models/resting_keep_model_v1.3.pkl`
- `models/toxicity_model_v1.3.pkl`
- `models/institution_policy_prior_v1.3.pkl`

联动关系：
- 最终回测会直接加载这四个模型
- 如果模型不存在，运行时会退回 safe fallback，但行为会偏保守

### 4. Final 回测与分析

入口：`03_run_backtest.bat`

目的：
- 在模型齐备后重新跑 v1.3
- 产出最终结果和诊断分析

分析脚本输出：
- `results/v1.3/analyze_stale_orders_{date}.json`
- `results/v1.3/analyze_trigger_activation_{date}.json`
- `results/v1.3/analyze_incomplete_orders_{date}.json`
- `results/v1.3/analyze_institution_prior_alignment_{date}.json`

联动关系：
- `validate_decision_log.py` 校验安全与字段完整性
- `eval.py --tca` 比较策略与机构基准
- 四个分析脚本解释 repair / trigger / incomplete / prior 的行为

补充说明：
- `bootstrap` 阶段只执行安全层 decision-log 校验，不执行 final 阶段的行为验收门槛
- `eval_results` 和各类 `analyze_*` 只在 `final_backtest` 阶段执行

## 建议执行顺序

### 最省心

直接运行：

```bat
scripts\v1.3\00_run_all.bat
```

### 分步执行

当你想定位具体问题时，推荐分步：

```bat
scripts\v1.3\03_run_backtest.bat
scripts\v1.3\01_build_datasets.bat
scripts\v1.3\02_train_models.bat
scripts\v1.3\03_run_backtest.bat
```

第一轮 `03_run_backtest.bat` 是 bootstrap。
第二轮 `03_run_backtest.bat` 是 final 回测。

## 日志与崩溃定位

所有批处理都会在：

`D:/GTHT/execution/scripts/v1.3/logs/<run_name>_<timestamp>/`

下生成日志。

日志结构：
- `run.log`: 总控日志，记录每一步开始、结束、失败位置
- `<step>.log`: 单步标准输出和错误输出

失败时会打印：
- 失败的 step 名称
- 返回码 `rc`
- 对应 step log 路径

定位顺序建议：
1. 先看 `run.log`
2. 再打开对应 `<step>.log`
3. 如果是 Python 报错，再去看相关数据文件是否已写出、是否为空、是否损坏

## 可覆盖环境变量

这些 bat 默认支持在调用前设置环境变量覆盖参数：

- `DATES`
  - 例：`set DATES=20251219`
- `WORKERS`
  - 例：`set WORKERS=4`
  - 不手动设置时会自动按 `DATES` 数量取默认值：单日 `1`，2 到 4 日取同等 worker 数，5 日及以上默认 `4`
- `SOURCE_RESULTS_DIR`
  - 例：`set SOURCE_RESULTS_DIR=results\v1.3`
- `INST_SYMBOL_BATCH_SIZE`
  - 例：`set INST_SYMBOL_BATCH_SIZE=2`
- `INST_EXTRA_ARGS`
  - 例：`set INST_EXTRA_ARGS=--max-parents 50 --blank-interval-sec 90`
- `KEEP_SAMPLE_FRAC`
- `TOX_SAMPLE_FRAC`
- `INST_SAMPLE_FRAC`
- `RUN_LABEL`
  - 用于区分 bootstrap / final / smoke 等不同回测轮次

示例：

```bat
set DATES=20251219
set WORKERS=1
set INST_SYMBOL_BATCH_SIZE=2
set INST_EXTRA_ARGS=--max-parents 50 --blank-interval-sec 90
scripts\v1.3\01_build_datasets.bat
```

## 内存使用建议

因为 v1.3 的数据集和机构蒸馏会比较吃内存，建议默认按下面方式运行：

- 单日优先，不要一上来多日并行
- `WORKERS=1` 起步
- institution builder 先用小批量：
  - `--symbol-batch-size 2`
  - `--max-parents 50`
- 先 smoke，再扩大范围
- 如果中途崩溃，先清理坏产物，再重跑

## 清理脚本

入口：`99_cleanup_artifacts.bat`

用途：
- 预览或删除烟测失败后留下的坏结果
- 清理 v1.3 的回测结果、分析结果、临时 parquet、日志
- 清理 smoke institution dataset

默认行为：
- 只预览，不删除

真正删除前需要显式设置：

```bat
set RUN_DELETE=1
```

可选范围开关：

- `CLEAN_RESULTS=1`
- `CLEAN_DATASETS=1`
- `CLEAN_LOGS=1`
- `CLEAN_MODELS=1`

示例：

```bat
set RUN_DELETE=1
set CLEAN_RESULTS=1
set CLEAN_DATASETS=1
scripts\v1.3\99_cleanup_artifacts.bat
```

## Decision Log 压缩与精简

- 默认回测配置已经切到“保留摘要、关闭 `candidate_actions` 明细”，见 [config/strategy.yaml](/D:/GTHT/execution/config/strategy.yaml)。
- 如果需要对历史 `decision_log_*.jsonl` 做安全压缩或清理，使用 [scripts/manage_decision_logs.py](/D:/GTHT/execution/scripts/manage_decision_logs.py)。

常用示例：

```bat
python scripts/manage_decision_logs.py --versions v1.2 v1.3
python scripts/manage_decision_logs.py --versions v1.2 --action gzip
python scripts/manage_decision_logs.py --versions v1.2 --action gzip --delete-source --apply
python scripts/manage_decision_logs.py --results-dir results/v1.3 --dates 20251219 --action delete-jsonl --apply
```

说明：
- 不带 `--apply` 时只做预览，不会修改文件。
- `--action gzip --delete-source --apply` 会先生成 `.jsonl.gz`，成功后才删除原始 `.jsonl`。
- `validate_decision_log.py` 和 `analyze_*.py` 当前仍读取原始 `.jsonl`，所以如果还要复盘某个日期，请先保留原文件或在需要时解压回去。

## 2026-03-28 Batch Guardrails Update

The v1.3 batch flow now enforces a multi-date training requirement.

- `00_run_all.bat` requires at least 5 dates.
- `02_train_models.bat` requires at least 5 dates when `fill / keep / toxicity` training is enabled.
- This is intentional: `train_fill_model.py` uses date-based train/valid/test splitting and cannot train correctly from a single trading day.
- If you provide too few dates, the script now exits early with a clear error instead of silently continuing into fallback-model backtests.

### Full 13-day run

To run the built-in 13 trading dates for December 2025:

```bat
set RUN_FULL_13=1
scripts\v1.3\00_run_all.bat
```

Built-in 13-date list:

```text
20251215,20251216,20251217,20251218,20251219,20251222,20251223,20251224,20251225,20251226,20251229,20251230,20251231
```

### Custom multi-date run

```bat
set DATES=20251215,20251216,20251217,20251218,20251219
scripts\v1.3\00_run_all.bat
```

### Notes

- `RUN_FULL_13=1` overrides `DATES`.
- Single-day `run_all` is no longer allowed.
- If `WORKERS` is not set, the script now chooses a safer default from `DATES`:
  - 1 date -> `WORKERS=1`
  - 2 to 4 dates -> `WORKERS=<date_count>`
  - 5 or more dates -> `WORKERS=4`
- This means multi-date `bootstrap_backtest` and `final_backtest` no longer default to single-process execution.
- If you only want to train `institution_policy_prior`, you can still skip the other trainers explicitly:

```bat
set SKIP_FILL=1
set SKIP_KEEP=1
set SKIP_TOXICITY=1
scripts\v1.3\02_train_models.bat
```

## 一条经验

如果你只是想快速验证当前代码没有跑崩，优先：

1. `03_run_backtest.bat`
2. `01_build_datasets.bat`
3. `02_train_models.bat`
4. `03_run_backtest.bat`

如果你准备正式出一轮可评估结果，再运行：

`00_run_all.bat`

## 典型故障排查

### 1. 数据集构建时内存暴涨，甚至机器卡死

常见症状：
- 构建脚本长时间无输出
- Python 进程内存持续上升
- 机器明显卡顿，甚至被系统杀掉

优先处理方式：
1. 先不要多日并行，改成单日
2. 把 `WORKERS` 降到 `1`
3. 对 institution dataset 降低批量规模
4. 先做 smoke，再扩大范围

建议参数：

```bat
set DATES=20251219
set WORKERS=1
set INST_SYMBOL_BATCH_SIZE=2
set INST_EXTRA_ARGS=--max-parents 50 --blank-interval-sec 90
scripts\v1.3\01_build_datasets.bat
```

定位日志：
- 看 `run.log` 里停在哪个 step
- 再打开对应的 `build_*.log`

如果已经留下半成品：
- 用 [99_cleanup_artifacts.bat](D:/GTHT/execution/scripts/v1.3/99_cleanup_artifacts.bat) 先预览
- 确认后再清理坏数据集重新跑

### 2. parquet 文件损坏，后续读取报错

常见症状：
- `Parquet magic bytes not found in footer`
- `ArrowInvalid`
- 能看到文件存在，但 Python/pyarrow 读不出来

原因通常是：
- 上次运行中途崩溃
- 只写了一部分，footer 没写完整

处理方式：
1. 删除损坏的 parquet
2. 回到上游步骤重新生成
3. 尽量先用小样本做 smoke run

推荐顺序：

```bat
set RUN_DELETE=1
set CLEAN_DATASETS=1
set CLEAN_RESULTS=0
scripts\v1.3\99_cleanup_artifacts.bat
```

然后重新执行：

```bat
scripts\v1.3\01_build_datasets.bat
```

### 3. 回测能跑，但日志里提示模型未加载，走了 fallback

常见症状：
- 控制台出现类似：
  - `FillModel not loaded, file missing`
  - `RestingKeepModel not loaded, file missing`
  - `ToxicityModel not loaded, file missing`

这说明：
- 回测本身还能继续跑
- 但行为不是“完整 v1.3”，而是部分模块在安全回退

检查顺序：
1. 看 `models/` 下对应 `.pkl` 是否存在
2. 如果不存在，先跑 [02_train_models.bat](D:/GTHT/execution/scripts/v1.3/02_train_models.bat)
3. 再重跑 [03_run_backtest.bat](D:/GTHT/execution/scripts/v1.3/03_run_backtest.bat)

相关模型：
- `models/fill_model_v1.3.pkl`
- `models/resting_keep_model_v1.3.pkl`
- `models/toxicity_model_v1.3.pkl`
- `models/institution_policy_prior_v1.3.pkl`

### 4. 回测阶段崩溃，不知道是回测本体还是验证分析脚本炸了

`03_run_backtest.bat` 实际分成这些步骤：
1. `run_backtest`
2. `validate_decision_log`
3. `eval_results`
4. `analyze_stale_orders`
5. `analyze_trigger_activation`
6. `analyze_incomplete_orders`
7. `analyze_institution_prior_alignment`

所以定位时不要直接看一个总结果，要看失败发生在哪个 step。

推荐流程：
1. 打开该次运行目录下的 `run.log`
2. 找 `FAIL <step_name> rc=...`
3. 再打开 `<step_name>.log`

经验上：
- 如果是 `run_backtest.log` 崩了，多半是策略、模型、行情、监控接入问题
- 如果是 `validate_decision_log.log` 崩了，多半是 decision log 字段不完整或 JSONL 有坏行
- 如果是 `analyze_*.log` 崩了，多半是上游结果文件缺失、空文件、或字段和脚本预期不一致

### 5. institution prior 训练报类别或字段问题

常见症状：
- 类别数不连续
- 某些 action 在当前样本里完全不存在
- `DataFrame.dtypes` 不是纯数值

目前脚本已经做了两层兜底：
- 只训练当前数据里实际出现的 action 类别
- 只选数值列作为训练特征

如果还失败，先检查：
1. institution dataset 是否真的生成成功
2. `action_label` 是否非空
3. 数据是否过度 smoke，导致类别覆盖太少

可先做一个更稳的中间验证：

```bat
set DATES=20251219
set WORKERS=1
set INST_SYMBOL_BATCH_SIZE=2
set INST_EXTRA_ARGS=--max-parents 200 --blank-interval-sec 60
scripts\v1.3\01_build_datasets.bat
scripts\v1.3\02_train_models.bat
```

### 6. bootstrap 和 final 两轮回测有什么区别

在 [00_run_all.bat](D:/GTHT/execution/scripts/v1.3/00_run_all.bat) 里：

- `bootstrap_backtest`
  - 目的是先产出 `child_orders` 和 `decision_log`
  - 给后面的数据集构建提供上游输入
- `final_backtest`
  - 目的是在模型训练完成后重新跑一轮
  - 这轮结果才更接近真正的 v1.3 集成版本

如果你只跑了一轮 bootstrap：
- 能看到回测结果
- 但很可能 fill/keep/toxicity 模型仍未接入完整版本

### 7. 推荐的排障顺序

如果某次完整流程失败，推荐按这个顺序处理：

1. 先看 `scripts/v1.3/logs/<run>/run.log`
2. 定位失败 step
3. 看对应 step log
4. 确认上游输入文件是否存在且未损坏
5. 如怀疑半成品污染，先用清理脚本预览
6. 小范围重跑该 step
7. 确认单步通过后，再恢复完整流程

## 常用排障命令

### 只重跑回测

```bat
set DATES=20251219
set WORKERS=1
scripts\v1.3\03_run_backtest.bat
```

### 只重跑数据集

```bat
set DATES=20251219
set WORKERS=1
set INST_SYMBOL_BATCH_SIZE=2
set INST_EXTRA_ARGS=--max-parents 50 --blank-interval-sec 90
scripts\v1.3\01_build_datasets.bat
```

### 只重跑训练

```bat
scripts\v1.3\02_train_models.bat
```

### 先预览清理，再删除

```bat
scripts\v1.3\99_cleanup_artifacts.bat
```

```bat
set RUN_DELETE=1
set CLEAN_RESULTS=1
set CLEAN_DATASETS=1
scripts\v1.3\99_cleanup_artifacts.bat
```
