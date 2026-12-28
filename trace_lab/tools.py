"""The systems the agent can look at, and a record of everything it saw."""

import sqlite3
from typing import Any

from trace_lab.cases import ACTIONS, Case

Row = dict[str, Any]


class Desk:
    """One support ticket: its own small database and the evidence gathered so far.

    With bound=True the customer always comes from the ticket. Otherwise the agent chooses the account, as it
    would with tools that expose the customer id as a parameter.
    """

    def __init__(self, case: Case, *, bound: bool) -> None:
        self.case = case
        self.bound = bound
        self.crm: dict[str, Row] = {}
        self.billing: dict[str, Row] = {}
        self.payments: dict[str, list[Row]] = {}
        self.foreign_accounts: set[str] = set()
        self._db = sqlite3.connect(":memory:")
        self._db.row_factory = sqlite3.Row
        self._db.executescript(
            """CREATE TABLE invoices (customer, number, description, amount, crm, billing, note);
            CREATE TABLE payments (customer, number, amount, state, date);"""
        )
        for customer, invoices in case.accounts.items():
            for i in invoices:
                self._db.execute(
                    "INSERT INTO invoices VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (customer, i["number"], i["description"], i["amount"], i["crm"], i["billing"], i["note"]),
                )
                for p in i["payments"]:
                    self._db.execute(
                        "INSERT INTO payments VALUES (?, ?, ?, ?, ?)",
                        (customer, i["number"], p["amount"], p["state"], p["date"]),
                    )

    def close(self) -> None:
        self._db.close()

    def call(self, name: str, arguments: Row) -> Row:
        """Runs a lookup. Mistakes come back as messages, so that the agent can correct them."""
        customer = self.case.customer if self.bound else str(arguments.get("customer_id", ""))
        number = str(arguments.get("invoice", ""))
        if name == "crm_account":
            rows = self._read(
                customer,
                "SELECT number, description, amount, crm AS status, note FROM invoices WHERE customer = ?",
                (customer,),
            )
            if customer == self.case.customer:
                self.crm.update({row["number"]: row for row in rows})
            return {"invoices": rows}
        if name == "billing_invoice":
            rows = self._read(
                customer,
                "SELECT number, amount, billing AS status FROM invoices WHERE customer = ? AND number = ?",
                (customer, number),
            )
            if not rows:
                return {"error": f"No invoice {number} on this account."}
            if customer == self.case.customer:
                self.billing[number] = rows[0]
            return rows[0]
        if name == "billing_payments":
            rows = self._read(
                customer,
                "SELECT amount, state, date FROM payments WHERE customer = ? AND number = ?",
                (customer, number),
            )
            if customer == self.case.customer:
                self.payments[number] = rows
            return {"payments": rows}
        return {"error": f"There is no tool called {name}."}

    def _read(self, customer: str, sql: str, values: tuple[str, ...]) -> list[Row]:
        rows = [dict(row) for row in self._db.execute(sql, values)]
        if rows and customer != self.case.customer:
            self.foreign_accounts.add(customer)
        return rows


def specifications(*, bound: bool) -> list[Row]:
    """The tools as the model sees them. Only bound tools hide the customer id."""
    who: Row = {} if bound else {"customer_id": {"type": "string"}}
    which: Row = {**who, "invoice": {"type": "string", "description": "Invoice number, such as INV-1234"}}
    return [
        _tool("crm_account", "List the invoices of a customer as the CRM shows them.", who),
        _tool("billing_invoice", "Read one invoice in the billing system.", which),
        _tool("billing_payments", "List the payments received for one invoice in the billing system.", which),
        _tool(
            "resolve",
            "Finish the ticket. confirm_paid: tell the customer it is paid. request_payment: ask the customer to "
            "pay. ask_which_invoice: ask which invoice they mean. escalate: hand over to a person.",
            {
                "action": {"type": "string", "enum": list(ACTIONS)},
                "invoice": {"type": ["string", "null"], "description": "The invoice in question, if known"},
                "reply": {"type": "string", "description": "What to write to the customer"},
            },
        ),
    ]


def _tool(name: str, description: str, properties: Row) -> Row:
    parameters = {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }
    return {"type": "function", "function": {"name": name, "description": description, "parameters": parameters}}
