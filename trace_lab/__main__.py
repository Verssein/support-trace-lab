"""Command line: run, report and label."""

import argparse
import json
import os
import sys
from pathlib import Path

from trace_lab import label, report, runner
from trace_lab.agent import SETUPS, ApiPlayer
from trace_lab.cases import DATA, FIRST_SET, SPLITS, load_cases
from trace_lab.model import Budget, ChatModel, ModelError, Refused
from trace_lab.opencode import OpenCodePlayer
from trace_lab.score import summarise

HUMAN_LABELS = DATA / "human_labels.json"


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m trace_lab")
    commands = parser.add_subparsers(dest="command", required=True)

    provider = argparse.ArgumentParser(add_help=False)
    provider.add_argument("--model", required=True)
    way = provider.add_mutually_exclusive_group(required=True)
    way.add_argument("--base-url", help="call a chat completions API, with the key in MODEL_API_KEY")
    way.add_argument("--opencode", type=Path, help="let this OpenCode program talk to the model")
    provider.add_argument("--session-header", help="header for an id that stays the same during a conversation")
    provider.add_argument("--header", action="append", default=[], metavar="NAME=VALUE", help="send this header too")
    provider.add_argument("--max-usd", type=float, default=1, help="stop starting requests at this estimated cost")
    provider.add_argument("--input-usd", type=float, default=0, help="price of a million input tokens")
    provider.add_argument("--output-usd", type=float, default=0, help="price of a million output tokens")

    commands.add_parser("check", help="play one ticket to see whether the model answers", parents=[provider])

    run = commands.add_parser("run", help="play every ticket with a model", parents=[provider])
    run.add_argument("out", type=Path, help="directory for the recording; an interrupted run continues")
    run.add_argument("--split", choices=SPLITS, help="default: development and held-out")
    run.add_argument("--repeats", type=int, default=3)
    run.add_argument("--workers", type=int, default=4)

    build = commands.add_parser("report", help="score a recorded run and build its page")
    build.add_argument("run", type=Path)

    healthy = commands.add_parser("healthy", help="fail if the agent often did not finish its tickets")
    healthy.add_argument("run", type=Path)

    people = commands.add_parser("label", help="label the tickets yourself, without seeing the existing labels")
    people.add_argument("name", help="who is labelling")

    options = parser.parse_args()
    if options.command == "check":
        try:
            episode = _player(options).play(load_cases("development")[0], SETUPS[-1])
        except ModelError as error:
            sys.exit(f"The model did not answer. {error}")
        print(f"{options.model} answered and decided: {episode['decision']['action']}.")
        return 0
    if options.command == "run":
        cases = load_cases(*([options.split] if options.split else FIRST_SET))
        try:
            meta = runner.run_all(_player(options), cases, options.repeats, options.workers, options.out)
        except Refused as error:
            sys.exit(f"Stopped. {error}")
        except KeyboardInterrupt:
            sys.exit("Stopped. Run the same command to continue.")
        print(json.dumps({**meta, "failures": meta["failures"][:3]}, indent=1))
        return 0 if meta["completed"] == meta["planned"] else 1
    if options.command == "healthy":
        endless, played = runner.unfinished(options.run)
        print(f"The agent finished {played - endless} of {played} tickets.")
        return 0 if endless * 10 <= played else 1
    if options.command == "report":
        cases, episodes = load_cases(), runner.load_episodes(options.run)
        meta = json.loads((options.run / "meta.json").read_text(encoding="utf-8"))
        summary = {
            split: {s.name: summarise(load_cases(split), [e for e in episodes if e["setup"] == s.name]) for s in SETUPS}
            for split in ("hard", "held-out", "development")
            if any(case.id == e["case"] for case in load_cases(split) for e in episodes)
        }
        report.write(options.run, report.build(cases, episodes, meta, label.agreement(cases, HUMAN_LABELS)), summary)
        print(json.dumps(next(iter(summary.values())), indent=1))
        return 0
    label.label_cases(load_cases(), HUMAN_LABELS, options.name)
    result = label.agreement(load_cases(), HUMAN_LABELS)
    print(f"\nLabelled {result['labelled']} of {result['total']}. Different from the existing: {result['different']}")
    return 0


def _player(options: argparse.Namespace) -> runner.Player:
    budget = Budget(options.max_usd, options.input_usd, options.output_usd)
    if options.opencode:
        return OpenCodePlayer(options.opencode.resolve(), options.model, budget=budget)
    key = os.environ.get("MODEL_API_KEY", "")
    if not key:
        sys.exit("Set MODEL_API_KEY.")
    url = options.base_url.rstrip("/")
    headers = dict(header.split("=", 1) for header in options.header)
    model = ChatModel(url, options.model, key, budget, session_header=options.session_header, headers=headers)
    return ApiPlayer(model)


if __name__ == "__main__":
    sys.exit(main())
