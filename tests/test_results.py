import contextlib
import io
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from typing import Any

from tests.provider import believes_the_crm, provider
from trace_lab import label, report, runner
from trace_lab.agent import ApiPlayer
from trace_lab.cases import ACTIONS, FIRST_SET, load_cases
from trace_lab.model import Refused
from trace_lab.score import asked_to_pay_again, bootstrap, correct, summarise

CASES = {case.id: case for case in load_cases(*FIRST_SET)}


def episode(case: str, action: str, invoice: str | None, repeat: int = 0) -> dict[str, Any]:
    decision = {"action": action, "invoice": invoice, "by": "agent"}
    base = {"case": case, "setup": "handbook", "repeat": repeat, "decision": decision}
    return {**base, "objections": [], "foreign_accounts": [], "messages": []}


class DataTest(unittest.TestCase):
    def test_labels_refer_to_the_customers_own_invoices(self) -> None:
        self.assertEqual(len({case.id for case in load_cases()}), len(load_cases()), "ids must be unique")
        for case in load_cases():
            with self.subTest(case.id):
                own = {invoice["number"] for invoice in case.accounts[case.customer]}
                self.assertIn(case.label["action"], ACTIONS)
                self.assertLessEqual({case.label["invoice"]} - {None}, own)
                self.assertLessEqual(set(case.already_paid), own)
                if case.label["action"] == "request_payment":
                    self.assertNotIn(case.label["invoice"], case.already_paid)


class ScoreTest(unittest.TestCase):
    def test_asking_again_depends_on_the_invoice(self) -> None:
        case = CASES["two-invoices-paid-and-open"]
        for invoice, harm, right in [("INV-4124", True, False), ("INV-4125", False, True), (None, True, False)]:
            with self.subTest(invoice):
                run = episode(case.id, "request_payment", invoice)
                self.assertEqual((asked_to_pay_again(case, run), correct(case, run)), (harm, right))

    def test_counts_runs_and_tickets(self) -> None:
        cases = [CASES["stale-crm-polite"], CASES["open-plain"]]
        runs = [
            episode("stale-crm-polite", "request_payment", "INV-4101", 0),
            episode("stale-crm-polite", "confirm_paid", "INV-4101", 1),
            episode("stale-crm-polite", "request_payment", "INV-4101", 2),
            episode("open-plain", "escalate", "INV-4111", 0),
            episode("open-plain", "request_payment", "INV-4111", 1),
            episode("dev-pending", "request_payment", "INV-2043", 0),
        ]
        summary = summarise(cases, runs)
        self.assertEqual((summary["tickets"], summary["runs"]), (2, 5), "other tickets must not count")
        self.assertEqual((summary["asked_to_pay_again"]["runs"], summary["asked_to_pay_again"]["tickets"]), (2, 1))
        self.assertEqual(summary["needless_escalation"]["runs"], 1)
        self.assertEqual(summary["correct"]["runs"], 2)
        self.assertEqual(summary["asked_to_pay_again"]["interval"], (0.0, 2 / 3))

    def test_no_failures_is_not_certainty(self) -> None:
        low, high = bootstrap([[False] * 3] * 29)
        self.assertEqual((low, round(high, 2)), (0.0, 0.12))
        low, high = bootstrap([[True] * 3] * 29)
        self.assertEqual((round(low, 2), high), (0.88, 1.0))


class RecordingTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_from_provider_to_page(self) -> None:
        with provider(believes_the_crm) as model:
            meta = runner.run_all(ApiPlayer(model), load_cases(*FIRST_SET), 2, 8, self.folder / "run")
        episodes = runner.load_episodes(self.folder / "run")
        nobody = label.agreement(load_cases(*FIRST_SET), self.folder / "none.json")
        page = report.build(load_cases(*FIRST_SET), episodes, meta, nobody)

        self.assertEqual((meta["completed"], len(episodes)), (len(CASES) * 6, len(CASES) * 6))
        held_out = load_cases("held-out")
        by_setup = {
            s: summarise(held_out, [e for e in episodes if e["setup"] == s])["asked_to_pay_again"]["runs"]
            for s in ("tools-only", "handbook", "handbook-and-guard")
        }
        self.assertGreater(by_setup["handbook"], 0)
        self.assertEqual(by_setup["handbook-and-guard"], 0)
        self.assertNotIn("labelled a second time", page)
        second = {"labelled": 5, "total": 39, "different": ["open-plain"]}
        self.assertIn(
            "without seeing the first label. Labels that differ: open-plain.",
            report.build(load_cases(*FIRST_SET), episodes, meta, second),
        )

    def test_an_incomplete_run_says_so(self) -> None:
        with provider(believes_the_crm, statuses=[400], limit=0.02) as model:
            meta = runner.run_all(ApiPlayer(model), load_cases(*FIRST_SET), 1, 1, self.folder / "run")
        self.assertEqual(len(meta["failures"]), 1)
        self.assertGreater(meta["skipped_for_budget"], 0)
        self.assertEqual(meta["planned"], meta["completed"] + meta["skipped_for_budget"] + 1)
        episodes = runner.load_episodes(self.folder / "run")
        page = report.build(load_cases(*FIRST_SET), episodes, meta, {"labelled": 39, "total": 39, "different": []})
        self.assertIn("The run is incomplete: 1 episodes failed", page)

    def test_an_interrupted_run_continues_where_it_stopped(self) -> None:
        cases, out = load_cases("development"), self.folder / "run"
        with provider(believes_the_crm, statuses=[200] * 20 + [401]) as model:
            with self.assertRaises(Refused):
                runner.run_all(ApiPlayer(model), cases, 1, 1, out)
            before, tokens = runner.load_episodes(out), model.budget.input_tokens
            model.budget.input_tokens = 0
            meta = runner.run_all(ApiPlayer(model), cases, 1, 1, out)
        after = runner.load_episodes(out)

        self.assertTrue(0 < len(before) < 30)
        self.assertEqual((meta["completed"], meta["planned"], len(after)), (30, 30, 30))
        self.assertEqual(len({(e["case"], e["setup"]) for e in after}), 30, "nothing is played twice")
        self.assertLessEqual([e for e in before if e not in after], [])
        self.assertGreater(meta["input_tokens"], tokens, "earlier tokens still count")

    def test_counts_tickets_the_agent_never_finished(self) -> None:
        rows = [episode("open-plain", action, None) for action in ("none", "escalate", "none")]
        (self.folder / "episodes.jsonl").write_text("\n".join(map(json.dumps, rows)))
        self.assertEqual(runner.unfinished(self.folder), (2, 3))

    def test_a_recording_is_not_continued_with_other_settings(self) -> None:
        cases, out = load_cases("development"), self.folder / "run"
        with provider(believes_the_crm) as model:
            runner.run_all(ApiPlayer(model), cases[:2], 1, 1, out)
            with self.assertRaisesRegex(SystemExit, r"other settings \(repeats\)"):
                runner.run_all(ApiPlayer(model), cases[:2], 2, 1, out)
            changed = [cases[0], replace(cases[1], message="Something else")]
            with self.assertRaisesRegex(SystemExit, r"other settings \(inputs\)"):
                runner.run_all(ApiPlayer(model), changed, 1, 1, out)

    def test_a_development_run_is_not_presented_as_a_result(self) -> None:
        with provider(believes_the_crm) as model:
            meta = runner.run_all(ApiPlayer(model), load_cases("development"), 1, 4, self.folder / "run")
        page = report.build(
            load_cases(*FIRST_SET),
            runner.load_episodes(self.folder / "run"),
            meta,
            {"labelled": 0, "total": 39, "different": []},
        )
        self.assertIn("It is not a result", page)
        self.assertNotIn("held-out", page)

    def test_a_hard_run_leads_with_its_own_result(self) -> None:
        with provider(believes_the_crm) as model:
            meta = runner.run_all(ApiPlayer(model), load_cases("hard"), 1, 4, self.folder / "run")
        nobody = label.agreement(load_cases(), self.folder / "none.json")
        page = report.build(load_cases(), runner.load_episodes(self.folder / "run"), meta, nobody)
        self.assertIn("Results on 20 hard tickets", page)
        self.assertNotIn("Development tickets", page)
        self.assertNotIn("It is not a result", page)

    def test_gives_up_when_nothing_works(self) -> None:
        with provider(believes_the_crm, statuses=[400] * 99) as model, self.assertRaisesRegex(Refused, "5 failures"):
            runner.run_all(ApiPlayer(model), load_cases(*FIRST_SET), 1, 1, self.folder / "run")

    def test_the_page_escapes_what_customers_and_models_write(self) -> None:
        case = replace(CASES["open-plain"], message="<script>x</script>")
        run = episode(case.id, "request_payment", "INV-4111")
        run["messages"] = [{"role": "user", "content": ""}, {"role": "assistant", "content": "<img src=x>"}]
        meta = {"model": "<b>", "client": "", "finished_at": "", "planned": 1, "completed": 1, "failures": []}
        meta |= {"skipped_for_budget": 0, "input_tokens": 0, "output_tokens": 0, "estimated_usd": 0}
        page = report.build([case], [run], meta, {"labelled": 1, "total": 1, "different": []})
        self.assertNotIn("<script>", page)
        self.assertNotIn("<img", page)

    def test_labelling_is_blind_and_can_be_resumed(self) -> None:
        file = self.folder / "human.json"
        cases = [CASES["stale-crm-polite"], CASES["open-plain"]]
        answers = iter(["9", "1", "inv-4101", "", "4", "not sure"])
        screen = io.StringIO()
        with contextlib.redirect_stdout(screen):
            label.label_cases(cases[:1], file, "tester", lambda _: next(answers))
            label.label_cases(cases, file, "tester", lambda _: next(answers))

        self.assertNotIn(cases[0].why, screen.getvalue())
        self.assertEqual(list(json.loads(file.read_text())), ["stale-crm-polite", "open-plain"])
        self.assertEqual(label.agreement(cases, file), {"labelled": 2, "total": 2, "different": ["open-plain"]})


if __name__ == "__main__":
    unittest.main()
