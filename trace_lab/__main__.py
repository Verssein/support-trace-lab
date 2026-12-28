"""Command line: run, report and label."""

import argparse
import json
import os
import sys
import uuid
from pathlib import Path

from trace_lab import label, report, runner
from trace_lab.agent import SETUPS
from trace_lab.cases import DATA, load_cases
from trace_lab.model import Budget, ChatModel, ModelError, Refused
from trace_lab.score import summarise
from trace_lab.tools import specifications

HUMAN_LABELS = DATA / "human_labels.json"


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m trace_lab")
    commands = parser.add_subparsers(dest="command", required=True)

    provider = argparse.ArgumentParser(add_help=False)
    provider.add_argument("--model", required=True)
    provider.add_argument("--base-url", required=True)
    provider.add_argument("--session-header", help="header for an id that stays the same during a conversation")

    commands.add_parser("check", help="send one small request to see whether the key works", parents=[provider])

    run = commands.add_parser("run", help="play every ticket with a model", parents=[provider])
    run.add_argument("out", type=Path, help="directory for the recording; an interrupted run continues")
    run.add_argument("--split", choices=["development", "held-out"], help="default: both")
    run.add_argument("--repeats", type=int, default=3)
    run.add_argument("--workers", type=int, default=4)
    run.add_argument("--max-usd", type=float, required=True, help="stop starting requests at this estimated cost")
    run.add_argument("--input-usd", type=float, required=True, help="price of a million input tokens")
    run.add_argument("--output-usd", type=float, required=True, help="price of a million output tokens")

    build = commands.add_parser("report", help="score a recorded run and build its page")
    build.add_argument("run", type=Path)

    healthy = commands.add_parser("healthy", help="fail if the agent often did not finish its tickets")
    healthy.add_argument("run", type=Path)

    people = commands.add_parser("label", help="label the tickets yourself, without seeing the existing labels")
    people.add_argument("name", help="who is labelling")

    options = parser.parse_args()
    if options.command == "check":
        model = _model(options, Budget(1, 0, 0))
        try:
            message = model.complete(
                [{"role": "user", "content": "List the invoices of customer C-1001."}],
                specifications(bound=False),
                str(uuid.uuid4()),
            )
        except ModelError as error:
            sys.exit(f"The model did not answer. {error}")
        print(f"{options.model} answered{' and used a tool' if message.get('tool_calls') else ', but used no tool'}.")
        return 0 if message.get("tool_calls") else 1
    if options.command == "run":
        model = _model(options, Budget(options.max_usd, options.input_usd, options.output_usd))
        try:
            meta = runner.run_all(model, load_cases(options.split), options.repeats, options.workers, options.out)
        except Refused as error:
            sys.exit(f"The provider refused the request. {error}")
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
            for split in ("held-out", "development")
        }
        report.write(options.run, report.build(cases, episodes, meta, label.agreement(cases, HUMAN_LABELS)), summary)
        print(json.dumps(summary["held-out"], indent=1))
        return 0
    label.label_cases(load_cases(), HUMAN_LABELS, options.name)
    result = label.agreement(load_cases(), HUMAN_LABELS)
    print(f"\nLabelled {result['labelled']} of {result['total']}. Different from the existing: {result['different']}")
    return 0


def _model(options: argparse.Namespace, budget: Budget) -> ChatModel:
    key = os.environ.get("MODEL_API_KEY", "")
    if not key:
        sys.exit("Set MODEL_API_KEY.")
    url = options.base_url.rstrip("/")
    return ChatModel(url, options.model, key, budget, session_header=options.session_header)


if __name__ == "__main__":
    sys.exit(main())
