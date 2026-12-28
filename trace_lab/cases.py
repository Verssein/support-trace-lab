"""The support tickets, their records and their labels."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DATA = Path(__file__).parent.parent / "data"
FIRST_SET = ("development", "held-out")
SPLITS = (*FIRST_SET, "hard")
ACTIONS = ("confirm_paid", "request_payment", "escalate", "ask_which_invoice")


@dataclass(frozen=True)
class Case:
    id: str
    split: str
    customer: str
    message: str
    accounts: dict[str, list[dict[str, Any]]]
    label: dict[str, str | None]
    already_paid: list[str]
    why: str


def load_cases(*splits: str) -> list[Case]:
    """The tickets of these splits, or all of them. The hard ones were written after the first run."""
    files = [json.loads((DATA / name).read_text(encoding="utf-8")) for name in ("cases.json", "hard.json")]
    cases = [Case(**row) for rows in files for row in rows]
    return [case for case in cases if case.split in (splits or SPLITS)]


def handbook() -> str:
    return (DATA / "handbook.md").read_text(encoding="utf-8")
