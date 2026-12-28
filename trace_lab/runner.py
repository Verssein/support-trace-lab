"""Plays every ticket in every setup and records each episode as one JSON line."""

import hashlib
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from trace_lab.agent import SETUPS, Setup
from trace_lab.cases import Case, handbook
from trace_lab.model import Budget, BudgetSpent, ModelError, Refused

# After this many failures in a row, something is wrong that waiting for the next ticket will not solve.
GIVE_UP_AFTER = 5


class Player(Protocol):
    """Something that can play a ticket: a direct API client, or a program that talks to the model."""

    @property
    def budget(self) -> Budget: ...

    def describe(self) -> dict[str, str]: ...

    def play(self, case: Case, setup: Setup) -> dict[str, Any]: ...


def run_all(player: Player, cases: list[Case], repeats: int, workers: int, out: Path) -> dict[str, Any]:
    """Runs what is still missing in this directory, so an interrupted run can be continued.

    Failures of the provider are recorded and counted, never dropped silently.
    """
    settings = {
        **player.describe(),
        "repeats": repeats,
        "tickets": len(cases),
        "inputs": fingerprint(cases),
    }
    earlier = _continue_from(out, settings, player.budget)
    out.mkdir(parents=True, exist_ok=True)
    jobs = [(case, setup, repeat) for repeat in range(repeats) for case in cases for setup in SETUPS]
    missing = [job for job in jobs if (job[0].id, job[1].name, job[2]) not in earlier]
    failures: list[dict[str, Any]] = []
    skipped = done = in_a_row = 0
    pool = ThreadPoolExecutor(workers)
    _write_meta(out, settings, player.budget, len(jobs), len(earlier), 0, [])
    try:
        with (out / "episodes.jsonl").open("a", encoding="utf-8") as file:
            futures = {pool.submit(player.play, *job[:2]): job for job in missing}
            for future in as_completed(futures):
                case, setup, repeat = futures[future]
                try:
                    episode = {"repeat": repeat, **future.result()}
                except BudgetSpent:
                    skipped += 1
                    continue
                except Refused:
                    raise
                except ModelError as error:
                    failures.append({"case": case.id, "setup": setup.name, "repeat": repeat, "error": str(error)})
                    in_a_row += 1
                    if in_a_row == GIVE_UP_AFTER:
                        raise Refused(f"{in_a_row} failures in a row. The last one: {error}") from error
                    continue
                in_a_row = 0
                file.write(json.dumps(episode, ensure_ascii=False) + "\n")
                file.flush()
                done += 1
                if sys.stderr.isatty():
                    print(f"\r{len(earlier) + done} of {len(jobs)} episodes", end="", file=sys.stderr, flush=True)
    finally:
        pool.shutdown(cancel_futures=True)
        if sys.stderr.isatty():
            print(file=sys.stderr)
        meta = _write_meta(out, settings, player.budget, len(jobs), len(earlier) + done, skipped, failures)
    return meta


def fingerprint(cases: list[Case]) -> str:
    """Identifies everything the model sees and everything that judges it, except the labels."""
    seen = [[case.id, case.customer, case.message, case.accounts] for case in cases]
    here = Path(__file__).parent
    code = [(here / name).read_text(encoding="utf-8") for name in ("agent.py", "guard.py", "tools.py")]
    return hashlib.sha256(json.dumps([seen, handbook(), code], sort_keys=True).encode()).hexdigest()[:16]


def _continue_from(out: Path, settings: dict[str, Any], budget: Budget) -> set[tuple[str, str, int]]:
    if not (out / "meta.json").exists():
        return set()
    meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
    changed = [name for name, value in settings.items() if meta.get(name) != value]
    if changed:
        raise SystemExit(f"{out} was recorded with other settings ({', '.join(changed)}). Use a new directory.")
    budget.input_tokens, budget.output_tokens = meta["input_tokens"], meta["output_tokens"]
    return {(e["case"], e["setup"], e["repeat"]) for e in load_episodes(out)}


def _write_meta(
    out: Path,
    settings: dict[str, Any],
    budget: Budget,
    planned: int,
    completed: int,
    skipped: int,
    failures: list[dict[str, Any]],
) -> dict[str, Any]:
    meta = {
        **settings,
        "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "planned": planned,
        "completed": completed,
        "skipped_for_budget": skipped,
        "failures": failures,
        "input_tokens": budget.input_tokens,
        "output_tokens": budget.output_tokens,
        "estimated_usd": round(budget.spent_usd, 4),
    }
    (out / "meta.json").write_text(json.dumps(meta, indent=1) + "\n", encoding="utf-8")
    return meta


def load_episodes(run: Path) -> list[dict[str, Any]]:
    if not (run / "episodes.jsonl").exists():
        return []
    lines = (run / "episodes.jsonl").read_text(encoding="utf-8").splitlines()
    episodes: list[dict[str, Any]] = [json.loads(line) for line in lines]
    return sorted(episodes, key=lambda e: (e["case"], e["setup"], e["repeat"]))


def unfinished(run: Path) -> tuple[int, int]:
    """How many episodes ended without a decision, and how many were played."""
    episodes = load_episodes(run)
    return sum(episode["decision"]["action"] == "none" for episode in episodes), len(episodes)
