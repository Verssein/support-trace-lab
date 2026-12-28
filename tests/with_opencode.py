"""Needs the real OpenCode, so it does not run with the other tests:

OPENCODE_PROGRAM=path/to/opencode python3 -m unittest tests.with_opencode
"""

import json
import os
import time
import unittest
from pathlib import Path
from typing import Any

from tests.provider import Script, believes_the_crm, provider
from trace_lab.agent import SETUPS, instructions, question
from trace_lab.cases import load_cases
from trace_lab.model import ModelError, Refused
from trace_lab.opencode import OpenCodePlayer
from trace_lab.score import asked_to_pay_again

CASE = next(case for case in load_cases() if case.id == "stale-crm-polite")


def finishes(messages: list[dict[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
    """Follows the script, and stops once the ticket is finished or handed over."""
    results = [m for m in messages if m["role"] == "tool"]
    done = results and ('"sent": true' in str(results[-1]["content"]) or len(results) == 3)
    return [] if done else believes_the_crm(messages)


class OpenCodeTest(unittest.TestCase):
    def play(self, script: Script, setup: int, statuses: list[int] | None = None) -> tuple[dict[str, Any], int]:
        with provider(script, statuses=statuses) as model:
            local = {
                "npm": "@ai-sdk/openai-compatible",
                "options": {"baseURL": model.base_url, "apiKey": "test-key"},
                "models": {"scripted": {"name": "scripted", "tool_call": True}},
            }
            program = Path(os.environ["OPENCODE_PROGRAM"]).resolve()
            player = OpenCodePlayer(program, "local/scripted", timeout=60, provider={"local": local})
            return player.play(CASE, SETUPS[setup]), player.budget.input_tokens

    def test_same_agent_with_and_without_the_guard(self) -> None:
        unguarded, tokens = self.play(finishes, 1)
        guarded, _ = self.play(finishes, 2)

        self.assertTrue(asked_to_pay_again(CASE, unguarded))
        self.assertEqual(guarded["decision"], {"action": "escalate", "invoice": "INV-4101", "by": "guard"})
        self.assertEqual(len(guarded["objections"]), 2)
        self.assertEqual(tokens, 3000)
        names = [m["tool_calls"][0]["function"]["name"] for m in unguarded["messages"] if m.get("tool_calls")]
        self.assertEqual(names, ["crm_account", "resolve"])

    def test_the_model_receives_our_text_and_nothing_that_reveals_the_case(self) -> None:
        seen: list[list[dict[str, Any]]] = []

        def look(messages: list[dict[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
            seen.append(messages)
            return []

        episode, _ = self.play(look, 2)
        self.assertEqual(episode["decision"]["action"], "none")
        self.assertEqual(len(seen), 1, "no extra requests, such as one for a title")
        system, user = seen[0]
        self.assertTrue(system["content"].startswith(instructions(SETUPS[2])))
        self.assertEqual(user["content"].strip(), question(CASE))
        self.assertNotIn(CASE.id, json.dumps(seen))
        self.assertNotIn(SETUPS[2].name, json.dumps(seen))

    def test_a_provider_error_is_not_a_decision(self) -> None:
        with self.assertRaises(ModelError):
            self.play(finishes, 1, statuses=[401] * 20)

    def test_a_usage_limit_stops_the_run_at_once_and_says_why(self) -> None:
        started = time.monotonic()
        with self.assertRaisesRegex(Refused, "Rate limit exceeded"):
            self.play(finishes, 1, statuses=[429] * 99)
        self.assertLess(time.monotonic() - started, 20)


if __name__ == "__main__":
    unittest.main()
