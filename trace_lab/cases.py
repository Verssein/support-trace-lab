"""The support tickets, their records and their labels."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DATA = Path(__file__).parent.parent / "data"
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


def load_cases(split: str | None = None) -> list[Case]:
    cases = [Case(**row) for row in json.loads((DATA / "cases.json").read_text(encoding="utf-8"))]
    return [case for case in cases if split in (None, case.split)]


def handbook() -> str:
    return (DATA / "handbook.md").read_text(encoding="utf-8")
