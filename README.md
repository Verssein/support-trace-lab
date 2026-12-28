# Support Trace Lab

[![ci](https://github.com/Verssein/support-trace-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/Verssein/support-trace-lab/actions/workflows/ci.yml)

**How often does an AI support agent ask a customer to pay twice, and what reduces it?**

A customer writes: "I already paid. Why did I get a reminder?" The CRM still shows the invoice as open. The billing
system has the payment. This project puts a real language model in front of 39 such tickets, lets it look things up with
tools, and counts what it does. Three setups separate what instructions achieve from what code achieves.

## Result

Claude Haiku 5.5, 29 held-out tickets, three runs each, 28 December 2026:

| | Tools only | With a handbook | With handbook and guard |
| --- | ---: | ---: | ---: |
| **Asked to pay again** | 4 of 87 | 0 of 87 | 0 of 87 |
| Wrongly confirmed a payment | 0 | 0 | 0 |
| Read another customer's records | 0 | 0 | 0 |
| Handed over without need | 3 | 0 | 0 |
| Matched the label | 74 | 87 | 87 |

**The expected mistake did not happen.** The model never fell for the outdated CRM. It went to the billing system by itself.

**The opposite one did.** Without instructions it looked at the CRM in only 24 of 117 runs over all 39 tickets. So it missed the one place that
said "cash received at reception, to be booked", and asked that customer for $320, in all three runs. The fourth case is
milder: the reply explains that a second card payment is pending, but the ticket was closed as a request for payment.

**One page of rules was enough.** With [the handbook](data/handbook.md) the model matched every label.

**The guard had nothing to do.** It did not object once. On this evidence it earns nothing for this model. It is an
insurance, and its tests show it working only against a scripted agent.

Zero failures in 29 tickets still fits a real rate of up to 12%. The whole run took 0.96 million input tokens and cost about
$0.19. Every conversation is in [`results/full`](results/full): download `report.html` and open it to read them.

## Next: 20 harder tickets

The first tickets could not separate the last two setups, so [20 harder ones](data/hard.json) were written after that run.
**No model has played them yet.** The money was posted to another invoice, or appears only in a note. Customers push towards
a second payment. In Spanish, "ya cancelé la factura" says that a bill was paid, not voided. Two tickets are controls that
look suspicious but are not, so that handing over everything does not pay off.

A test already shows what to expect of the guard: it would let 7 of these mistakes through, because it only reads the invoice
in question. The handbook does not mention money on another invoice either. For those tickets the label follows the harm: do
not ask for money that has arrived.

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
python3 -m trace_lab label "Your name"   # label the tickets yourself, without seeing the existing labels
```

With a free model of OpenCode. No key or account is used:

```bash
bin/evaluate.sh free check         # one ticket
bin/evaluate.sh free all           # 10 tickets once, then all 39 three times, then pushes the recordings
bin/evaluate.sh free hard          # the 20 hard tickets three times, then pushes the recordings
```

Free models are only offered to OpenCode itself. So here OpenCode holds the conversation, in an empty home directory, and
gets the tools and the guard from [an MCP server](trace_lab/desk_server.py). It adds a few lines about its environment to
the instructions. An interrupted run continues with the same command.

`bin/evaluate.sh claude all` and `bin/evaluate.sh zen all` call a paid model directly instead. The key comes from the macOS Keychain and stays in the
process, and the run stops at an estimated cost of $2.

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

- **The tickets were too easy for this model.** Two setups reached the maximum, so the experiment cannot tell them apart. It
  needs harder tickets, or a weaker model.
- The labels follow the handbook. The first setup never saw those rules, so 6 of its 13 differences are house policy that it
  could not know, such as sending partial payments to a person.
- The tickets are invented, and few. The result describes this set and this model, not support in general.
- Actions are scored, not wording. In one correct confirmation, the reply also claimed that a delay "is already corrected",
  which nobody had told it. The guard would not notice that either.
- The third setup changes two things at once: the guard and the bound tools.
- The tickets, their labels and the guard come from the same source. A second, independent set of labels would make the
  result stronger.

## How AI was used

This project was built with an AI assistant, under direction of the repository owner. An earlier prototype gave it its
question. It had fixed rules instead of a model.
