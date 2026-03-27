# Repository Guidelines

## Project Structure & Module Organization
Core execution logic lives at the repo root in scripts such as `twap_strategy.py`, `run_backtest.py`, `eval.py`, and `generate_parent_orders.py`. Supporting Python packages are split by responsibility: `execution/` for order lifecycle and safety checks, `features/` for state and market-event builders, `strategy/` for action generation/scoring, `models/` for inference wrappers and trained `.pkl` artifacts, and `training/` for dataset builders, trainers, and validation scripts. Monitoring backend code is in `monitor/`; the React/Vite dashboard is in `monitor-ui/`. Design and planning documents live in `specs/` and `.doc/`.

## Build, Test, and Development Commands
Run commands from `D:\GTHT\execution`.

- `python run_backtest.py --workers 4 --dates 20251219` runs one or more trading dates through the strategy.
- `python eval.py --dates 20251219 --tca` evaluates backtest output.
- `python training\validate_decision_log.py --date 20251219 --results-dir results\v1.2` checks decision-log integrity.
- `start_monitor_server.bat` starts the FastAPI monitoring server on port `8765`.
- `cd monitor-ui; npm run dev` starts the dashboard locally.
- `cd monitor-ui; npm run build` type-checks and builds the UI.
- `cd monitor-ui; npm run lint` runs ESLint on the TypeScript/React code.

## Coding Style & Naming Conventions
Python follows the existing codebase style: 4-space indentation, snake_case for functions/files, PascalCase for classes, and small module-level helpers where needed. Keep new scripts CLI-friendly with `argparse` and clear docstrings. TypeScript in `monitor-ui/src/` follows the existing React style with PascalCase component files such as `RunTable.tsx` and `TaskDetail.tsx`; shared helpers stay in `services/` or `types.ts`. Use the configured ESLint rules before submitting UI changes.

## Testing Guidelines
There is no dedicated unit-test suite yet, so validate changes with the repo's script-based workflow. For Python changes, run a narrow backtest and any relevant validator or training script. For UI changes, at minimum run `npm run lint` and `npm run build`. Avoid committing generated outputs from `results/`, `training/datasets/`, `models/*.pkl`, `monitor/monitor.db`, or `db_path/`.

## Commit & Pull Request Guidelines
Current history uses short, imperative subjects such as `finish dashboard` and `Initialize the codebase`. Keep commits focused and concise, ideally under 72 characters. Pull requests should describe the affected flow, list the commands you ran, reference the relevant spec in `specs/` when applicable, and include screenshots for `monitor-ui` changes.
