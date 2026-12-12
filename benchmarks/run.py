"""Strategy comparison runner.

    python -m benchmarks.run [--strategies sequential,adaptive,parallel] [--tasks ID,ID]
                             [--provider mock|competition] [--sandbox fake|docker]
                             [--latency none|demo] [--preset lean|balanced|thorough]
                             [--output-dir data/benchmarks]

Runs every task under each strategy (same budget preset, cache off, fresh workspace, same
validation) and writes `<output-dir>/<timestamp>.json`, which the comparison page (M06,
`/compare`) renders. Measured and estimated figures are stored in separate fields. On the
mock provider the "measured" tokens are the mock's own counts, and the file says so.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from benchmarks.runner import DEMO_LATENCY_MS, Setup, run_cell
from benchmarks.tasks import ROOT, load_tasks

STRATEGIES = ("sequential", "adaptive", "parallel")


def git_state() -> dict:
    """The factory commit the numbers belong to (None outside a git checkout)."""
    def git(*args: str) -> str | None:
        try:
            out = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True,
                                 timeout=20, check=True)
        except (OSError, subprocess.SubprocessError):
            return None
        return out.stdout.strip()
    commit = git("rev-parse", "HEAD")
    dirty = git("status", "--porcelain")
    return {"commit": commit, "dirty": bool(dirty) if dirty is not None else None}


def build_setup(args: argparse.Namespace) -> Setup:
    sandbox = args.sandbox or ("fake" if args.provider == "mock" else "docker")
    latency = DEMO_LATENCY_MS if args.latency == "demo" else 0
    return Setup(provider=args.provider, sandbox=sandbox, preset=args.preset,
                 latency_ms=latency, seed=args.seed,
                 config_dir=Path(args.config_dir) if args.config_dir else None,
                 record_to=Path(args.record_to) if args.record_to else None)


def describe(setup: Setup) -> dict:
    notes = []
    if setup.provider == "mock":
        notes.append("mock provider: token counts are the mock's own, not a real API's")
    if setup.sandbox == "fake":
        notes.append("fake sandbox: pass rate counts criteria named in generated tests; "
                     "no test was executed")
    return {"provider": setup.provider, "sandbox": setup.sandbox, "preset": setup.preset,
            "cache": "off", "seed": setup.seed, "latency_ms": setup.latency_ms,
            "notes": notes}


async def run_all(tasks, strategies, setup: Setup, log=print) -> list[dict]:
    results = []
    for task in tasks:
        for strategy in strategies:
            log(f"  {task.id} / {strategy} ...")
            row = await run_cell(task, strategy, setup)
            log(f"    {row['status']}, {row['calls']} calls, {row['wall_time_s']} s, "
                f"validated={row['validated']}")
            results.append(row)
    return results


def write_results(results: list[dict], setup: Setup, tasks_run: list[str],
                  output_dir: Path, now: datetime | None = None) -> Path:
    now = now or datetime.now(UTC)
    payload = {"created_at": now.isoformat(), **describe(setup), "factory": git_state(),
               "tasks": tasks_run, "results": results}
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"{now.strftime('%Y%m%dT%H%M%SZ')}.json"
    path.write_text(json.dumps(payload, indent=2, sort_keys=False) + "\n", encoding="utf-8",
                    newline="\n")
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare orchestration strategies.")
    parser.add_argument("--strategies", default=",".join(STRATEGIES))
    parser.add_argument("--tasks", default=None, help="comma-separated task ids (default: all)")
    parser.add_argument("--provider", default="mock", help="mock, or a name in config/providers/")
    parser.add_argument("--sandbox", choices=("fake", "docker"), default=None)
    parser.add_argument("--latency", choices=("none", "demo"), default="none")
    parser.add_argument("--preset", choices=("lean", "balanced", "thorough"), default="balanced")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--config-dir", default=None,
                        help="config folder (default: the settings, ./config)")
    parser.add_argument("--record-to", default=None, metavar="DIR",
                        help="keep every LLM exchange in DIR/<provider>/ (the backup run)")
    parser.add_argument("--output-dir", default=None)
    args = parser.parse_args(argv)

    strategies = [s.strip() for s in args.strategies.split(",") if s.strip()]
    if not strategies or any(s not in STRATEGIES for s in strategies):
        parser.error(f"strategies must be among {', '.join(STRATEGIES)}")
    tasks = load_tasks()
    if args.tasks:
        wanted = {t.strip() for t in args.tasks.split(",")}
        unknown = wanted - {t.id for t in tasks}
        if unknown:
            parser.error(f"unknown task ids: {', '.join(sorted(unknown))}")
        tasks = [t for t in tasks if t.id in wanted]
    setup = build_setup(args)
    if args.output_dir:
        output_dir = Path(args.output_dir)
    else:
        from factory.core.settings import get_settings

        output_dir = Path(get_settings().factory_data_dir) / "benchmarks"
    print(f"{len(tasks)} task(s) x {len(strategies)} strategies, provider={setup.provider}, "
          f"sandbox={setup.sandbox}, cache off")
    results = asyncio.run(run_all(tasks, strategies, setup))
    path = write_results(results, setup, [t.id for t in tasks], output_dir)
    failed = [r for r in results if not r["validated"]]
    print(f"wrote {path}")
    for row in failed:
        bad = [c["check"] for c in row["checks"] if not c["ok"]]
        print(f"  NOT VALIDATED: {row['task']} / {row['strategy']}: status={row['status']} "
              f"failed checks={bad}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
