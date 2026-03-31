# v1.4 Backtest Batch Scripts

这个目录提供一套可直接运行的 `v1.4` 批处理入口，目标是把“大样本、多日期、带 `orders_tag` 的回测流程”固定下来，方便你自己决定何时启动。

这套脚本默认面向：

- `results/v1.4`
- 每日重采样母单
- `orders_tag` 全链路隔离
- `13` 个交易日并行回测
- 默认 `2000` 单/天，`workers=4`

## Directory

- [00_run_all.bat](D:/GTHT/execution/scripts/v1.4/00_run_all.bat)
  一键跑完整流程：生成母单 -> 回测 -> 验证评估 -> 分析
- [01_generate_parent_orders.bat](D:/GTHT/execution/scripts/v1.4/01_generate_parent_orders.bat)
  按日期生成 tagged 母单和 tagged benchmark
- [02_run_backtest.bat](D:/GTHT/execution/scripts/v1.4/02_run_backtest.bat)
  启动带 `orders_tag` 的多进程回测
- [03_validate_eval.bat](D:/GTHT/execution/scripts/v1.4/03_validate_eval.bat)
  跑逐日 validator 和聚合 eval
- [04_analyze_results.bat](D:/GTHT/execution/scripts/v1.4/04_analyze_results.bat)
  跑 repair / trigger / pending-reprice 三类分析
- [05_run_full_13d_2000.bat](D:/GTHT/execution/scripts/v1.4/05_run_full_13d_2000.bat)
  直接跑默认 `13` 天、`2000/天`、`workers=4`
- [_common.bat](D:/GTHT/execution/scripts/v1.4/_common.bat)
  公共日志、monitor 检查、step 包装
- `logs/`
  每次运行的日志目录

## Default Scope

默认内置的 `13` 天日期为：

```text
20251215,20251216,20251217,20251218,20251219,20251222,20251223,20251224,20251225,20251226,20251229,20251230,20251231
```

默认参数：

```text
RESULTS_VERSION=v1.4
SAMPLE_MODE=legacy
MAX_ORDERS=2000
WORKERS=4
ORDERS_TAG=v14_full13_2000
BASE_SEED=34001
```

其中 `BASE_SEED` 会按日期顺序递增，所以同一轮运行里每天都是“重新采样”的，但又保持可复现。

## Recommended Entry Points

### 1. Full 13-day package

```bat
scripts\v1.4\05_run_full_13d_2000.bat
```

### 2. Step-by-step

```bat
scripts\v1.4\01_generate_parent_orders.bat
scripts\v1.4\02_run_backtest.bat
scripts\v1.4\03_validate_eval.bat
scripts\v1.4\04_analyze_results.bat
```

### 3. Single command full flow

```bat
scripts\v1.4\00_run_all.bat
```

## Environment Overrides

这些脚本支持在调用前覆盖参数。

### Override dates

```bat
set DATES=20251219
scripts\v1.4\00_run_all.bat
```

### Override worker count

```bat
set WORKERS=2
scripts\v1.4\02_run_backtest.bat
```

### Override sample size

```bat
set MAX_ORDERS=500
scripts\v1.4\01_generate_parent_orders.bat
```

### Override tag

```bat
set ORDERS_TAG=v14_probe_a
scripts\v1.4\00_run_all.bat
```

### Override seed base

```bat
set BASE_SEED=35001
scripts\v1.4\01_generate_parent_orders.bat
```

### Dry run

```bat
set DRY_RUN=1
scripts\v1.4\00_run_all.bat
```

## What Each Step Writes

### Parent-order generation

`01_generate_parent_orders.bat` 会写入：

- `results/v1.4/parent_orders_{tag}_{date}.yaml`
- `results/v1.4/tca_benchmarks_{tag}_{date}.yaml`

### Backtest

`02_run_backtest.bat` 会写入：

- `results/v1.4/results_{tag}_{date}.yaml`
- `results/v1.4/decision_log_{tag}_{date}.jsonl`
- `results/v1.4/child_orders_{tag}_{date}.parquet`

如果本地 monitor 可用，脚本会先检查：

```bat
curl.exe -s http://localhost:8765/health
```

若可用，会自动带上：

```text
MONITOR_SERVER_URL=http://localhost:8765
```

### Validation and eval

`03_validate_eval.bat` 会运行：

- `training/validate_decision_log.py --orders-tag {tag}`
- `eval.py --version v1.4 --tag {tag} --tca`

会产出：

- `results/v1.4/safety_report_{tag}_{date}.json`

### Analyses

`04_analyze_results.bat` 会运行：

- `training/analyze_repair_prior.py`
- `training/analyze_trigger_penetration.py`
- `training/analyze_pending_reprice.py`

都会带：

```text
--dates {DATES} --results-dir results/v1.4 --orders-tag {ORDERS_TAG}
```

## Logs

每次运行会生成一个时间戳目录：

```text
scripts/v1.4/logs/<run_name>_<timestamp>/
```

目录里会有：

- `run.log`
- `<step>.log`

推荐排查顺序：

1. 先看 `run.log`
2. 找失败的 step
3. 打开对应 `<step>.log`

## Typical Usage

### A. 正式 13 天、2000 单/天

```bat
scripts\v1.4\05_run_full_13d_2000.bat
```

### B. 先换 tag 再跑

```bat
set ORDERS_TAG=v14_full13_2000_r2
scripts\v1.4\05_run_full_13d_2000.bat
```

### C. 只重新跑评估和分析

```bat
set ORDERS_TAG=v14_full13_2000
scripts\v1.4\03_validate_eval.bat
scripts\v1.4\04_analyze_results.bat
```

### D. 先只生成母单，不立刻回测

```bat
set ORDERS_TAG=v14_candidate_a
set MAX_ORDERS=2000
scripts\v1.4\01_generate_parent_orders.bat
```

## Notes

- 这些 bat 不会覆盖旧结果；隔离依赖 `ORDERS_TAG`
- `ORDERS_TAG` 最好每轮新跑都换一个
- `MAX_ORDERS=2000` 是当前默认的大样本设置
- `BASE_SEED` 固定时，这组母单可复现；改掉 `BASE_SEED` 就会重新采样
- 最新 `v1.4` 已经支持 tagged benchmark、tagged result、tagged validator、tagged analyses
