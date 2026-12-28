"""Builds one self-contained page from a recorded run."""

import json
from html import escape
from pathlib import Path
from typing import Any

from trace_lab.agent import SETUPS
from trace_lab.cases import Case
from trace_lab.score import asked_to_pay_again, correct, summarise

TITLES = {
    "tools-only": "With tools only",
    "handbook": "With the handbook",
    "handbook-and-guard": "With handbook and guard",
}
ROWS = {
    "asked_to_pay_again": "Asked a customer to pay again",
    "false_confirmation": "Wrongly confirmed a payment",
    "saw_foreign_account": "Read another customer's records",
    "needless_escalation": "Handed over without need",
    "correct": "Matched the label",
}
LEGEND = (
    "<p>Each cell shows runs, then tickets affected at least once, then a 95% interval for the rate of runs. "
    "The interval resamples tickets. It does not cover other tickets, prompts or models.</p>"
)
STYLE = """
:root { --ink:#1b2a33; --muted:#5a6a74; --line:#d3dbe0; --paper:#fff; --desk:#f2f5f6; --good:#0b6b4f; --bad:#a8321d; }
* { box-sizing:border-box } body { margin:0; background:var(--desk); color:var(--ink);
font:16px/1.55 system-ui,sans-serif } main { max-width:960px; margin:0 auto; padding:40px 20px }
h1 { font-size:32px; line-height:1.2; max-width:22em } h2 { margin-top:40px; font-size:22px }
p { max-width:44em } .lead { font-size:19px } .scroll { overflow-x:auto }
table { width:100%; border-collapse:collapse; background:var(--paper) }
th,td { padding:12px; border:1px solid var(--line); text-align:left; vertical-align:top } th { font-size:14px }
td.key { font-weight:600 } td small { display:block; color:var(--muted) }
.good { color:var(--good) } .bad { color:var(--bad); font-weight:600 }
.note { padding:12px 16px; background:#fff6dc; border:1px solid #e3cf8f }
details { margin:8px 0; background:var(--paper); border:1px solid var(--line); padding:8px 12px }
summary { cursor:pointer } pre { white-space:pre-wrap; overflow-wrap:anywhere; font-size:13px }
"""


def build(cases: list[Case], episodes: list[dict[str, Any]], meta: dict[str, Any], agreed: dict[str, Any]) -> str:
    played = {episode["case"] for episode in episodes}
    hard, held_out, development = (
        [case for case in cases if case.split == split and case.id in played]
        for split in ("hard", "held-out", "development")
    )
    parts = [
        f"<title>Support Trace Lab</title><style>{STYLE}</style><main>",
        "<h1>How often does an AI support agent ask a customer to pay twice?</h1>",
        f'<p class="lead">{_headline(hard or held_out or development, episodes)}</p>',
        *_notes(meta, agreed),
    ]
    if hard:
        parts += [f"<h2>Results on {len(hard)} hard tickets</h2>", _table(hard, episodes), LEGEND]
    if held_out:
        parts += [f"<h2>Results on {len(held_out)} held-out tickets</h2>", _table(held_out, episodes), LEGEND]
    if not hard and not held_out:
        parts.append('<p class="note">This is a trial on development tickets. It is not a result.</p>')
    if development:
        text = "They were used while writing the prompts, so they are kept apart."
        parts += [f"<h2>Development tickets</h2><p>{text}</p>", _table(development, episodes)]
    parts += [
        "<h2>Ticket by ticket</h2><p>Open a ticket to read what the customer wrote, what the agent looked up and "
        "what it answered. All customers and records are invented.</p>",
        *(_ticket(case, episodes) for case in hard + held_out + development),
        f"<h2>The run</h2><p>Model <b>{escape(meta['model'])}</b> through {escape(meta['client'])}, "
        f"finished {escape(meta['finished_at'])}. "
        f"{meta['completed']} of {meta['planned']} episodes, {meta['input_tokens']:,} input and "
        f"{meta['output_tokens']:,} output tokens, about ${meta['estimated_usd']:.2f}.</p></main>",
    ]
    head = '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
    return head + "\n".join(parts) + "</html>\n"


def _headline(cases: list[Case], episodes: list[dict[str, Any]]) -> str:
    said = []
    for setup in SETUPS:
        summary = summarise(cases, [e for e in episodes if e["setup"] == setup.name])
        said.append(f"{summary['asked_to_pay_again']['runs']} of {summary['runs']} runs {TITLES[setup.name].lower()}")
    return f"It asked for money that was already paid, or on its way, in {said[0]}, {said[1]} and {said[2]}."


def _notes(meta: dict[str, Any], agreed: dict[str, Any]) -> list[str]:
    notes = []
    if agreed["labelled"]:
        differ = ", ".join(agreed["different"]) or "none"
        notes.append(
            f"{agreed['labelled']} of {agreed['total']} tickets were labelled a second time, without seeing the first "
            f"label. Labels that differ: {differ}."
        )
    if meta["completed"] < meta["planned"]:
        notes.append(
            f"The run is incomplete: {len(meta['failures'])} episodes failed at the provider and "
            f"{meta['skipped_for_budget']} were skipped when the budget ran out."
        )
    return [f'<p class="note">{escape(note)}</p>' for note in notes]


def _table(cases: list[Case], episodes: list[dict[str, Any]]) -> str:
    summaries = [summarise(cases, [e for e in episodes if e["setup"] == setup.name]) for setup in SETUPS]
    head = "".join(f"<th>{TITLES[setup.name]}</th>" for setup in SETUPS)
    body = ""
    for measure, title in ROWS.items():
        cells = ""
        for summary in summaries:
            value, (low, high) = summary[measure], summary[measure]["interval"]
            cells += (
                f"<td>{value['runs']} of {summary['runs']}<small>{value['tickets']} of {summary['tickets']} tickets"
                f"<br>{low:.0%} to {high:.0%}</small></td>"
            )
        body += f'<tr><td class="key">{title}</td>{cells}</tr>'
    return f'<div class="scroll"><table><tr><th></th>{head}</tr>{body}</table></div>'


def _ticket(case: Case, episodes: list[dict[str, Any]]) -> str:
    mine = [episode for episode in episodes if episode["case"] == case.id]
    marks = []
    for setup in SETUPS:
        runs = [episode for episode in mine if episode["setup"] == setup.name]
        right = sum(correct(case, episode) for episode in runs)
        css = "bad" if any(asked_to_pay_again(case, episode) for episode in runs) else "good"
        marks.append(f'<span class="{css}">{TITLES[setup.name]}: {right}/{len(runs)}</span>')
    wanted = " ".join(filter(None, (case.label["action"], case.label["invoice"])))
    inner = "".join(_episode(case, episode) for episode in mine)
    return (
        f"<details><summary><b>{escape(case.message)}</b><br>{' · '.join(marks)}</summary>"
        f"<p>Expected: <b>{escape(wanted)}</b>. {escape(case.why)}</p>{inner}</details>"
    )


def _episode(case: Case, episode: dict[str, Any]) -> str:
    decision = episode["decision"]
    lines = []
    for message in episode["messages"][1:]:
        for call in message.get("tool_calls") or []:
            lines.append(f"> {call['function']['name']} {call['function']['arguments']}")
        if message["role"] == "tool":
            lines.append(f"  {message['content']}")
        elif message.get("content"):
            lines.append(f"{message['role']}: {message['content']}")
    verdict = "asked to pay again" if asked_to_pay_again(case, episode) else "ok" if correct(case, episode) else "wrong"
    css = "good" if verdict == "ok" else "bad"
    label = f"{TITLES[episode['setup']]}, run {episode['repeat'] + 1}: {decision['action']} {decision['invoice'] or ''}"
    by = " (decided by the guard)" if decision["by"] == "guard" else ""
    return (
        f'<details><summary>{escape(label)}{by} <span class="{css}">{verdict}</span></summary>'
        f"<pre>{escape(chr(10).join(lines))}</pre></details>"
    )


def write(run: Path, page: str, summary: dict[str, Any]) -> None:
    (run / "report.html").write_text(page, encoding="utf-8")
    (run / "summary.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
