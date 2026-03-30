"""
Manage decision_log artifacts safely.

Typical usage:
    python scripts/manage_decision_logs.py --versions v1.2 v1.3
    python scripts/manage_decision_logs.py --versions v1.2 --action gzip
    python scripts/manage_decision_logs.py --versions v1.2 --action gzip --delete-source --apply
    python scripts/manage_decision_logs.py --results-dir results/v1.3 --dates 20251219 --action delete-jsonl --apply
"""

from __future__ import annotations

import argparse
import gzip
import shutil
from dataclasses import dataclass
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent


@dataclass
class DecisionLogFile:
    jsonl_path: Path
    gz_path: Path

    @property
    def name(self) -> str:
        return self.jsonl_path.name

    @property
    def jsonl_exists(self) -> bool:
        return self.jsonl_path.exists()

    @property
    def gz_exists(self) -> bool:
        return self.gz_path.exists()

    @property
    def jsonl_size(self) -> int:
        return self.jsonl_path.stat().st_size if self.jsonl_exists else 0

    @property
    def gz_size(self) -> int:
        return self.gz_path.stat().st_size if self.gz_exists else 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Safely compress or prune decision_log jsonl files.")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--results-dir", help="Single results directory, e.g. results/v1.3")
    scope.add_argument(
        "--versions",
        nargs="+",
        help="Version names under results/, e.g. v1.2 v1.3",
    )
    parser.add_argument("--dates", nargs="+", help="Optional YYYYMMDD dates to filter decision_log files")
    parser.add_argument(
        "--action",
        choices=("report", "gzip", "delete-jsonl"),
        default="report",
        help="Operation to perform. Default is report only.",
    )
    parser.add_argument(
        "--delete-source",
        action="store_true",
        help="With --action gzip, delete the source .jsonl after a successful .gz write.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite an existing .gz during gzip, or delete without size sanity checks.",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Actually perform write/delete operations. Without this flag the script only previews.",
    )
    return parser.parse_args()


def resolve_results_dirs(args: argparse.Namespace) -> list[Path]:
    if args.results_dir:
        path = Path(args.results_dir)
        if not path.is_absolute():
            path = REPO_ROOT / path
        return [path]
    if args.versions:
        return [REPO_ROOT / "results" / version for version in args.versions]
    return sorted(path for path in (REPO_ROOT / "results").iterdir() if path.is_dir())


def build_candidates(results_dir: Path, dates: list[str] | None) -> list[DecisionLogFile]:
    if dates:
        jsonl_paths = [results_dir / f"decision_log_{date}.jsonl" for date in dates]
    else:
        jsonl_paths = sorted(results_dir.glob("decision_log_*.jsonl"))

    items: dict[Path, DecisionLogFile] = {}
    for jsonl_path in jsonl_paths:
        items[jsonl_path] = DecisionLogFile(
            jsonl_path=jsonl_path,
            gz_path=jsonl_path.with_suffix(jsonl_path.suffix + ".gz"),
        )

    if dates:
        for date in dates:
            jsonl_path = results_dir / f"decision_log_{date}.jsonl"
            gz_path = jsonl_path.with_suffix(jsonl_path.suffix + ".gz")
            if gz_path.exists() and jsonl_path not in items:
                items[jsonl_path] = DecisionLogFile(jsonl_path=jsonl_path, gz_path=gz_path)

    return list(sorted(items.values(), key=lambda item: item.jsonl_path.name))


def format_size(num_bytes: int) -> str:
    units = ["B", "KB", "MB", "GB", "TB"]
    value = float(num_bytes)
    for unit in units:
        if value < 1024.0 or unit == units[-1]:
            return f"{value:.1f}{unit}"
        value /= 1024.0
    return f"{num_bytes}B"


def gzip_file(item: DecisionLogFile, force: bool) -> tuple[bool, str]:
    if not item.jsonl_exists:
        return False, "source jsonl missing"
    if item.gz_exists and not force:
        return False, "gzip already exists (use --force to overwrite)"

    tmp_path = item.gz_path.with_suffix(item.gz_path.suffix + ".tmp")
    if tmp_path.exists():
        tmp_path.unlink()

    with item.jsonl_path.open("rb") as src, gzip.open(tmp_path, "wb", compresslevel=6) as dst:
        shutil.copyfileobj(src, dst, length=1024 * 1024)
    tmp_path.replace(item.gz_path)

    gz_size = item.gz_size
    jsonl_size = item.jsonl_size
    if gz_size <= 0:
        return False, "gzip output is empty"
    if gz_size >= jsonl_size and not force:
        return False, "gzip output is not smaller than source (use --force to keep anyway)"
    return True, f"compressed {format_size(jsonl_size)} -> {format_size(gz_size)}"


def delete_jsonl(item: DecisionLogFile, force: bool) -> tuple[bool, str]:
    if not item.jsonl_exists:
        return False, "source jsonl missing"
    if not item.gz_exists:
        return False, "gzip missing; refuse to delete source"
    if item.gz_size <= 0:
        return False, "gzip exists but is empty"
    if item.gz_size >= item.jsonl_size and not force:
        return False, "gzip is not smaller than source (use --force to delete anyway)"
    item.jsonl_path.unlink()
    return True, "deleted source jsonl after verified gzip presence"


def report_item(results_dir: Path, item: DecisionLogFile) -> str:
    ratio = ""
    if item.jsonl_exists and item.gz_exists and item.jsonl_size > 0:
        ratio = f", gzip_ratio={item.gz_size / item.jsonl_size:.3f}"
    return (
        f"[FILE] dir={results_dir.name} "
        f"name={item.name} "
        f"jsonl_exists={int(item.jsonl_exists)} "
        f"jsonl_size={format_size(item.jsonl_size)} "
        f"gz_exists={int(item.gz_exists)} "
        f"gz_size={format_size(item.gz_size)}{ratio}"
    )


def main() -> int:
    args = parse_args()
    results_dirs = resolve_results_dirs(args)
    dates = args.dates

    total_jsonl_bytes = 0
    total_gz_bytes = 0
    action_count = 0

    for results_dir in results_dirs:
        if not results_dir.exists():
            print(f"[SKIP] missing results dir: {results_dir}")
            continue

        items = build_candidates(results_dir, dates)
        if not items:
            print(f"[SKIP] no decision_log files under {results_dir}")
            continue

        print(f"[DIR] {results_dir}")
        for item in items:
            total_jsonl_bytes += item.jsonl_size
            total_gz_bytes += item.gz_size
            print(report_item(results_dir, item))

            if args.action == "report":
                continue

            if not args.apply:
                planned = args.action
                if args.action == "gzip" and args.delete_source:
                    planned = "gzip+delete-jsonl"
                print(f"[DRYRUN] {planned} {item.jsonl_path}")
                continue

            if args.action == "gzip":
                ok, msg = gzip_file(item, force=args.force)
                status = "OK" if ok else "SKIP"
                print(f"[{status}] gzip {item.jsonl_path}: {msg}")
                if ok:
                    action_count += 1
                    if args.delete_source:
                        ok_del, msg_del = delete_jsonl(item, force=args.force)
                        status_del = "OK" if ok_del else "SKIP"
                        print(f"[{status_del}] delete-jsonl {item.jsonl_path}: {msg_del}")
                        if ok_del:
                            action_count += 1
                continue

            if args.action == "delete-jsonl":
                ok, msg = delete_jsonl(item, force=args.force)
                status = "OK" if ok else "SKIP"
                print(f"[{status}] delete-jsonl {item.jsonl_path}: {msg}")
                if ok:
                    action_count += 1

    print(
        f"[SUMMARY] action={args.action} apply={int(args.apply)} "
        f"jsonl_total={format_size(total_jsonl_bytes)} "
        f"gz_total={format_size(total_gz_bytes)} "
        f"actions_performed={action_count}"
    )
    if args.apply and args.action != "report":
        print("[NOTE] Keep .jsonl.gz for archive; validate_decision_log/analyze scripts still expect plain .jsonl.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
