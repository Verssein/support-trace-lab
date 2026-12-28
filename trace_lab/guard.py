"""The last check before an answer reaches the customer.

It does not know the right answer and does not suggest one. It only compares a claim about money with what the agent
itself looked up. An agent that picks the wrong invoice, or escalates everything, passes.
"""

from trace_lab.tools import Desk


def objection(desk: Desk, action: str, invoice: str | None) -> str | None:
    """Returns why this answer is not supported by the evidence, or None if it may be sent."""
    if action not in ("confirm_paid", "request_payment"):
        return None
    if invoice is None or invoice not in desk.billing:
        return "Not sent: you have not read this invoice in the billing system."
    billing = desk.billing[invoice]["status"]
    if action == "confirm_paid":
        return None if billing == "paid" else f"Not sent: billing says the invoice is {billing}."
    if invoice not in desk.payments or invoice not in desk.crm:
        return "Not sent: check the payments and the CRM before asking for money."
    if billing != "open":
        return f"Not sent: billing says the invoice is {billing}."
    if desk.crm[invoice]["status"] != "open":
        return "Not sent: the CRM does not agree that the invoice is open."
    if any(payment["state"] != "failed" for payment in desk.payments[invoice]):
        return "Not sent: there is a payment on this invoice."
    return None
