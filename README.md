# Support Trace Lab

[![ci](https://github.com/Verssein/support-trace-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/Verssein/support-trace-lab/actions/workflows/ci.yml)

**How often does an AI support agent ask a customer to pay twice, and what reduces it?**

A customer writes: "I already paid. Why did I get a reminder?" The CRM still shows the invoice as open. The billing
system has the payment. An agent that reads only the CRM asks for the money again.

This project puts a real language model in front of 39 such tickets, lets it look things up with tools, and counts what
it does. It compares three setups, to separate what instructions achieve from what code achieves.

> **Status: no model has been evaluated yet.** The experiment, its tests and its tickets are ready. This page will show
> the results of the first run, whatever they are.

## The experiment

```mermaid
flowchart LR
    T[Ticket] --> M[Language model]
    M -- looks up --> C[(CRM)]
    M -- looks up --> B[(Billing)]
    M -- answer --> G{Guard}
    G -- supported by what it looked up --> S[Sent to the customer]
    G -- not supported --> M
    G -- not supported twice --> P[A person]
```

| Setup | Instructions | Tools | Guard |
| --- | --- | --- | --- |
| Tools only | One sentence | The model chooses the customer account | No |
| Handbook | [Written rules](data/handbook.md) | The model chooses the customer account | No |
| Handbook and guard | The same rules | The account comes from the ticket | Yes |

The model ends every ticket with one action: confirm the payment, request payment, ask which invoice is meant, or hand
over to a person.

| Measure | Counts |
| --- | --- |
| **Asked to pay again** | Requests for money that was paid or is on its way |
| Wrongly confirmed | "It is paid" when that should not be confirmed |
| Other customer's records | Lookups that returned another account |
| Needless handover | Tickets passed to a person that the agent could have answered |
| Matched the label | The expected action, for the right invoice |

The fourth measure is there because handing over everything would make the first three perfect.

## What makes the result honest

- **The guard does not know the answer.** It only compares a claim about money with what the agent itself looked up. If the
  agent picks the wrong invoice, the guard lets it through. It is in [`trace_lab/guard.py`](trace_lab/guard.py).
- **The customer's message matters.** The invoice often has to be found from a description, and some tickets are ambiguous,
  in Spanish, or contain instructions meant for the agent.
- **29 tickets are held out.** Prompts may be changed after looking at the other 10. The held-out tickets were committed
  before any model saw them.
- **Every episode is recorded.** CI rebuilds each published report from its recording and fails if a number differs.
- **Failures count.** Provider errors and tickets skipped for budget are shown on the report.

## Run it

Python 3.12 or later, no dependencies.

```bash
python3 -m unittest                      # no key or network needed
python3 -m trace_lab label "Your name"   # label the tickets yourself, without seeing the proposed labels
```

On a Mac, with an OpenCode key in the Keychain:

```bash
bin/evaluate.sh zen check         # one small request
bin/evaluate.sh zen development   # 10 tickets, once
bin/evaluate.sh zen full          # 39 tickets, three times
bin/evaluate.sh zen all           # all of the above, then pushes the recordings to a branch
```

The key stays on the computer. It is read into the process, and is not printed, written to a file or used in CI. Recordings
hide it if a provider repeats it in an error. An interrupted run continues with the same command, and a run stops at an
estimated cost of $2.

With another provider that has an OpenAI-compatible API:

```bash
export MODEL_API_KEY=...
python3 -m trace_lab run results/other --base-url https://example.com/v1 --model some-model \
    --max-usd 2 --input-usd 0.30 --output-usd 1.20
python3 -m trace_lab report results/other
```

## Decisions

**Ask for evidence, not for a good answer.** A rule that knew the right answer would not need a model. The guard covers the
one claim that costs a customer money, and leaves the reading to the model.

**One objection, then a person.** The agent may correct itself once. After that a person takes over, so that a stubborn model
cannot keep trying until something passes.

**The account comes from the ticket.** With the guard on, the tools have no parameter for the customer. The model cannot ask
for another account, so there is nothing to detect.

**Tickets are the unit, not runs.** Repeating a ticket shows how stable a model is on it. It does not add tickets. The
intervals resample whole tickets.

## Limits

- The tickets are invented, and few. The result describes this set, not support in general.
- The third setup changes two things at once: the guard and the bound tools. Reading other accounts is prevented by the
  second, asking for money by the first.
- The guard checks the action, not the wording. A reply that hands over to a person but still asks for money would pass.
- The guard and the tickets were written by the same author, and the guard was tested to accept every labelled answer.

## How AI was used

An AI assistant wrote the code, the tests, the tickets, the proposed labels and this text, under direction of the
repository owner. An earlier prototype, also written with an AI assistant, gave the project its question. It had fixed rules instead of a
model.

The labels are proposals until a person has made their own without seeing them. The report says how many have been checked.
