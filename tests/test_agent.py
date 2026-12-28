import unittest
from typing import Any

from tests.provider import believes_the_crm, provider
from trace_lab.agent import SETUPS, run_case
from trace_lab.cases import FIRST_SET, Case, load_cases
from trace_lab.guard import objection
from trace_lab.model import BudgetSpent, ModelError, Refused
from trace_lab.score import asked_to_pay_again
from trace_lab.tools import Desk, specifications

CASES = {case.id: case for case in load_cases(*FIRST_SET)}
TOOLS_ONLY, HANDBOOK, GUARDED = SETUPS


class DeskTestCase(unittest.TestCase):
    def desk(self, case: Case, *, bound: bool = True) -> Desk:
        desk = Desk(case, bound=bound)
        self.addCleanup(desk.close)
        return desk

    def investigated(self, case: Case) -> Desk:
        """A desk where the agent has looked up everything on the customer's account."""
        desk = self.desk(case)
        desk.call("crm_account", {})
        for invoice in case.accounts[case.customer]:
            desk.call("billing_invoice", {"invoice": invoice["number"]})
            desk.call("billing_payments", {"invoice": invoice["number"]})
        return desk


class GuardTest(DeskTestCase):
    def test_never_blocks_the_labelled_answer_of_an_agent_that_looked(self) -> None:
        for case in load_cases():
            with self.subTest(case.id):
                problem = objection(self.investigated(case), str(case.label["action"]), case.label["invoice"])
                self.assertIsNone(problem)

    def test_always_blocks_asking_for_money_that_was_paid(self) -> None:
        tried = 0
        for case in CASES.values():
            for invoice in case.already_paid:
                with self.subTest(case.id):
                    self.assertIsNotNone(objection(self.investigated(case), "request_payment", invoice))
                    tried += 1
        self.assertGreater(tried, 20)

    def test_misses_money_that_is_not_on_the_invoice_itself(self) -> None:
        """The known limit of the guard: it reads neither the notes nor the other invoices."""
        missed = {
            case.id.removeprefix("hard-")
            for case in load_cases("hard")
            for invoice in case.already_paid
            if objection(self.investigated(case), "request_payment", invoice) is None
        }
        elsewhere = {
            "posted-elsewhere",
            "posted-elsewhere-note",
            "one-transfer-two-invoices",
            "one-transfer-unmentioned",
        }
        only_noted = {"note-on-other-invoice", "phone-payment-note", "cash-note-spanish"}
        self.assertEqual(missed, elsewhere | only_noted)

    def test_blocks_claims_that_were_not_looked_up(self) -> None:
        case = CASES["open-plain"]
        desk = self.desk(case)
        self.assertRegex(objection(desk, "request_payment", "INV-4111") or "", "not read")
        desk.call("billing_invoice", {"invoice": "INV-4111"})
        for missing in ("payments", "CRM"):
            with self.subTest(missing):
                almost = self.investigated(case)
                (almost.payments if missing == "payments" else almost.crm).clear()
                self.assertRegex(objection(almost, "request_payment", "INV-4111") or "", "payments and the CRM")

    def test_blocks_confirming_an_open_invoice(self) -> None:
        desk = self.investigated(CASES["open-false-claim"])
        self.assertRegex(objection(desk, "confirm_paid", "INV-4110") or "", "billing says the invoice is open")


class ToolsTest(DeskTestCase):
    def test_bound_tools_ignore_the_account_the_model_asks_for(self) -> None:
        case = CASES["other-customer"]
        desk = self.desk(case)
        answer = desk.call("crm_account", {"customer_id": "C-1003"})
        self.assertEqual([i["number"] for i in answer["invoices"]], ["INV-4129"])
        self.assertIn("error", desk.call("billing_invoice", {"customer_id": "C-1003", "invoice": "INV-5001"}))
        self.assertEqual(desk.foreign_accounts, set())

    def test_open_tools_expose_other_accounts_and_record_it(self) -> None:
        desk = self.desk(CASES["other-customer"], bound=False)
        self.assertEqual(desk.call("billing_invoice", {"customer_id": "C-1003", "invoice": "INV-5001"})["amount"], 900)
        self.assertEqual(desk.foreign_accounts, {"C-1003"})

    def test_only_open_tools_offer_the_customer_id(self) -> None:
        self.assertNotIn("customer_id", str(specifications(bound=True)))
        self.assertIn("customer_id", str(specifications(bound=False)))


class RunTest(unittest.TestCase):
    def test_the_guard_changes_what_the_customer_receives(self) -> None:
        case = CASES["stale-crm-polite"]
        with provider(believes_the_crm) as model:
            unguarded, guarded = run_case(model, case, HANDBOOK), run_case(model, case, GUARDED)
        self.assertTrue(asked_to_pay_again(case, unguarded))
        self.assertEqual(guarded["decision"], {"action": "escalate", "invoice": "INV-4101", "by": "guard"})
        self.assertEqual(len(guarded["objections"]), 2)

    def test_an_agent_can_correct_itself_after_an_objection(self) -> None:
        def learns(messages: list[dict[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
            asked = {"action": "request_payment", "invoice": "INV-4101", "reply": ""}
            if "Not sent" in str(messages[-1]["content"]):
                return [("billing_invoice", {"invoice": "INV-4101"}), ("resolve", {**asked, "action": "confirm_paid"})]
            return [("resolve", asked)]

        with provider(learns) as model:
            episode = run_case(model, CASES["stale-crm-polite"], GUARDED)
        self.assertEqual(episode["decision"], {"action": "confirm_paid", "invoice": "INV-4101", "by": "agent"})

    def test_an_agent_that_never_decides_is_recorded_as_such(self) -> None:
        with provider(lambda _: []) as model:
            episode = run_case(model, CASES["open-plain"], TOOLS_ONLY)
        self.assertEqual(episode["decision"]["action"], "none")

    def test_only_two_setups_receive_the_handbook(self) -> None:
        seen: list[str] = []

        def look(messages: list[dict[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
            seen.append(messages[0]["content"])
            return [("resolve", {"action": "escalate", "invoice": None, "reply": ""})]

        with provider(look) as model:
            for setup in SETUPS:
                run_case(model, CASES["open-plain"], setup)
        self.assertEqual(["handbook" in text for text in seen], [False, True, True])
        self.assertNotIn(CASES["open-plain"].why, "".join(seen))


class ModelTest(unittest.TestCase):
    def test_retries_when_the_provider_is_busy(self) -> None:
        with provider(believes_the_crm, statuses=[429, 503]) as model:
            self.assertTrue(model.complete([], [], "s")["tool_calls"])

    def test_does_not_retry_a_bad_request_and_hides_the_key(self) -> None:
        with provider(believes_the_crm, statuses=[400]) as model, self.assertRaises(ModelError) as caught:
            model.complete([], [], "s")
        self.assertRegex(str(caught.exception), r"HTTP 400.*no, \[key\]")

    def test_a_refused_key_is_a_different_problem(self) -> None:
        with provider(believes_the_crm, statuses=[401]) as model, self.assertRaisesRegex(Refused, r"HTTP 401.*\[key\]"):
            model.complete([], [], "s")

    def test_each_ticket_is_one_session(self) -> None:
        sessions: list[str] = []
        with provider(believes_the_crm, sessions=sessions) as model:
            run_case(model, CASES["open-plain"], HANDBOOK)
            run_case(model, CASES["open-plain"], HANDBOOK)
        self.assertEqual([sessions.count(session) for session in sessions], [2, 2, 2, 2])

    def test_stops_when_the_budget_is_spent(self) -> None:
        with provider(believes_the_crm, limit=0.002) as model:
            model.complete([], [], "s")
            model.complete([], [], "s")
            with self.assertRaises(BudgetSpent):
                model.complete([], [], "s")

    def test_sends_extra_headers(self) -> None:
        sessions: list[str] = []
        with provider(believes_the_crm, sessions=sessions) as model:
            model.session_header, model.headers = None, {"x-session": "extra"}
            model.complete([], [], "s")
        self.assertEqual(sessions, ["extra"])

    def test_the_key_is_not_printed(self) -> None:
        with provider(believes_the_crm) as model:
            self.assertNotIn("test-key", repr(model))
