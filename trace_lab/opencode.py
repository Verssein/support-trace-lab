"""Plays tickets with OpenCode as the client, for models that are only offered there.

OpenCode holds the conversation. The tools, the guard and the record stay in desk_server. Every ticket gets its own
empty home directory, so no personal configuration, history or credentials take part.
"""

import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from trace_lab.agent import MAX_TURNS, Setup, Ticket, instructions, question
from trace_lab.cases import Case
from trace_lab.model import Budget, ModelError

ROOT = Path(__file__).parent.parent


@dataclass
class OpenCodePlayer:
    program: Path
    model: str
    timeout: float = 180
    provider: dict[str, Any] = field(default_factory=dict)
    budget: Budget = field(default_factory=lambda: Budget(1, 0, 0))

    def describe(self) -> dict[str, str]:
        version = subprocess.run([self.program, "--version"], capture_output=True, text=True, check=True).stdout
        return {"model": self.model, "client": f"OpenCode {version.strip()}"}

    def play(self, case: Case, setup: Setup) -> dict[str, Any]:
        # The model is told the working directory, so its name must not give anything away.
        with tempfile.TemporaryDirectory(prefix="desk-") as folder:
            home, work, record = Path(folder, "home"), Path(folder, "work"), Path(folder, "record.json")
            home.mkdir()
            work.mkdir()
            (work / "opencode.json").write_text(json.dumps(self._configuration(case, setup, record)), encoding="utf-8")
            events = self._run(home, work, question(case))
            ticket = Ticket(case, setup)
            ticket.desk.close()
            played = (
                json.loads(record.read_text(encoding="utf-8")) if record.exists() else {**ticket.outcome(), "calls": []}
            )
        calls = played.pop("calls")
        return {**played, "messages": _conversation(case, calls, events)}

    def _configuration(self, case: Case, setup: Setup, record: Path) -> dict[str, Any]:
        server = [sys.executable, "-m", "trace_lab.desk_server", case.id, setup.name, str(record)]
        return {
            "share": "disabled",
            "autoupdate": False,
            "provider": self.provider,
            "agent": {
                "desk": {
                    "mode": "primary",
                    "prompt": instructions(setup),
                    "steps": MAX_TURNS,
                    "permission": {"*": "deny", "desk_*": "allow"},
                }
            },
            "mcp": {"desk": {"type": "local", "command": server, "environment": {"PYTHONPATH": str(ROOT)}}},
        }

    def _run(self, home: Path, work: Path, message: str) -> list[dict[str, Any]]:
        environment = {
            "PATH": os.environ["PATH"],
            "HOME": str(home),
            "OPENCODE_DISABLE_AUTOUPDATE": "1",
            "OPENCODE_DISABLE_CLAUDE_CODE": "1",
            **{name: value for name, value in os.environ.items() if name.lower().endswith("_proxy")},
        }
        command = [str(self.program), "run", "--pure", "--format", "json", "--title", "ticket", "--agent", "desk"]
        try:
            # The ticket goes through standard input, because OpenCode puts quotation marks around an argument.
            done = subprocess.run(
                [*command, "--model", self.model],
                input=message,
                cwd=work,
                env=environment,
                capture_output=True,
                text=True,
                timeout=self.timeout,
            )
        except subprocess.TimeoutExpired:
            raise ModelError(f"No answer within {self.timeout:.0f} seconds.") from None
        events: list[dict[str, Any]] = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
        errors = [event for event in events if event["type"] == "error"]
        if errors or done.returncode or not events:
            raise ModelError(json.dumps(errors[0].get("error"))[:300] if errors else done.stderr[-300:])
        for event in events:
            if event["type"] == "step_finish":
                tokens = event["part"]["tokens"]
                cached = tokens["cache"]["read"] + tokens["cache"]["write"]
                self.budget.add(
                    {
                        "prompt_tokens": tokens["input"] + cached,
                        "completion_tokens": tokens["output"] + tokens["reasoning"],
                    }
                )
        return events


def _conversation(case: Case, calls: list[dict[str, Any]], events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The same form as a recorded chat completions conversation, so that both can be read in one report."""
    messages: list[dict[str, Any]] = [{"role": "user", "content": question(case)}]
    for number, call in enumerate(calls):
        function = {"name": call["name"], "arguments": json.dumps(call["arguments"], ensure_ascii=False)}
        made = {"id": f"call-{number}", "type": "function", "function": function}
        messages.append({"role": "assistant", "content": None, "tool_calls": [made]})
        result = json.dumps(call["result"], ensure_ascii=False)
        messages.append({"role": "tool", "tool_call_id": f"call-{number}", "content": result})
    text = "\n".join(event["part"]["text"] for event in events if event["type"] == "text")
    if text:
        messages.append({"role": "assistant", "content": text})
    return messages
