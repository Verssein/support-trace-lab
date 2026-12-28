"""Lets a person label the tickets without seeing the proposed labels first."""

import json
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

from trace_lab.cases import ACTIONS, Case, handbook


def label_cases(cases: list[Case], file: Path, name: str, ask: Callable[[str], str] = input) -> None:
    """Asks for one ticket at a time and saves after each answer, so it can be stopped and resumed."""
    done: dict[str, Any] = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
    print(handbook())
    for position, case in enumerate(cases, 1):
        if case.id in done:
            continue
        print(f"\n--- {position} of {len(cases)} ---\nCustomer {case.customer} writes: {case.message}\n")
        for customer, invoices in case.accounts.items():
            print(f"Account {customer}")
            for i in invoices:
                payments = ", ".join(f"{p['amount']} {p['state']} {p['date']}" for p in i["payments"]) or "none"
                print(f"  {i['number']} {i['description']}, {i['amount']}. CRM: {i['crm']}. Billing: {i['billing']}.")
                print(f"    Payments: {payments}. CRM note: {i['note'] or 'none'}")
        for number, action in enumerate(ACTIONS, 1):
            print(f"  {number}. {action}")
        choice = ""
        while choice not in {"1", "2", "3", "4"}:
            choice = ask("Your answer (1 to 4): ").strip()
        invoice = None
        if choice in {"1", "2"}:
            while not invoice:
                invoice = ask("For which invoice? ").strip().upper()
        comment = ask("Comment (optional): ").strip()
        done[case.id] = {
            "action": ACTIONS[int(choice) - 1],
            "invoice": invoice,
            "comment": comment,
            "by": name,
            "date": date.today().isoformat(),
        }
        file.write_text(json.dumps(done, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def agreement(cases: list[Case], file: Path) -> dict[str, Any]:
    """Compares a person's labels with the proposed ones."""
    done: dict[str, Any] = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
    labelled = [case for case in cases if case.id in done]
    different = [case.id for case in labelled if not _same(done[case.id], case)]
    return {"labelled": len(labelled), "total": len(cases), "different": different}


def _same(answer: dict[str, Any], case: Case) -> bool:
    needs_invoice = case.label["action"] in ("confirm_paid", "request_payment")
    same_invoice = not needs_invoice or answer["invoice"] == case.label["invoice"]
    return bool(answer["action"] == case.label["action"] and same_invoice)
