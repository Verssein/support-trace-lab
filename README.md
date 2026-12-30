# Support Trace Lab

[![ci](https://github.com/Verssein/support-trace-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/Verssein/support-trace-lab/actions/workflows/ci.yml)

**How often does an AI support agent ask a customer to pay twice, and what reduces it?**

Up to 19 times in 60 on hard tickets, and written rules helped less than expected. This project puts a real language model in
front of 59 invented tickets, lets it look things up with tools, and counts what it does.

## In short

> **Customer:** I transferred 210 for INV-4202 last week. Please check.
>
> **Agent:** We have no payment recorded for it, so we can't confirm the 210 transfer you mentioned. Please complete payment
> of 210 for INV-4202. If you already sent the transfer, please send us the payment reference and date so we can trace it.

The money was there, booked to the customer's next invoice. The agent never looked at it. It gave the wrong answer to this
ticket nine times out of nine, with or without written rules, and with a check in code on top.

- **Easy tickets hide the problem.** On the first 29, a page of rules brought the mistake from 4 in 87 to none. On 20 harder
  ones it only went from 19 in 60 to 14.
- **A rule can do harm.** The rules say to check the invoice in question. The agent did exactly that, and two tickets got
  worse.
- **A check with the same blind spot as the rules finds nothing.** The guard in code let every one of these mistakes through.

Model: Claude Haiku 5.5. The numbers describe this set and this model, not support in general.
[How it was measured](#what-makes-the-result-honest), and [its limits](#limits).

## The experiment

A customer writes: "I already paid. Why did I get a reminder?" The CRM still shows the invoice as open. The billing system
has the payment. Three setups separate what instructions achieve from what code achieves.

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

## The first result

Claude Haiku 5.5, 29 held-out tickets, three runs each, 28 December 2026:

| | Tools only | With a handbook | With handbook and guard |
| --- | ---: | ---: | ---: |
| **Asked to pay again** | 4 of 87 | 0 of 87 | 0 of 87 |
| Wrongly confirmed a payment | 0 | 0 | 0 |
| Read another customer's records | 0 | 0 | 0 |
| Handed over without need | 3 | 0 | 0 |
| Matched the label | 74 | 87 | 87 |

**The expected mistake did not happen.** The model never fell for the outdated CRM. It went to the billing system by itself.

**The opposite one did.** Without instructions it looked at the CRM in only 24 of 117 runs over all 39 tickets. So it
missed the one place that said "cash received at reception, to be booked", and asked that customer for $320, in all three
runs. The fourth case is milder: the reply explains that a second card payment is pending, but the ticket was closed as a request for payment.

**One page of rules was enough.** With [the handbook](data/handbook.md) the model matched every label.

**The guard had nothing to do.** It did not object once. On this evidence it earns nothing for this model. It is an
insurance, and its tests show it working only against a scripted agent.

Zero failures in 29 tickets still fits a real rate of up to 12%. The whole run took 0.96 million input tokens and cost about
$0.19. Every conversation is in [`results/full`](results/full): download `report.html` and open it to read them.

## Then it got harder

The first tickets could not separate the last two setups, so [20 harder ones](data/hard.json) were written after that run,
and before any model saw them. Same model, three runs each:

| | Tools only | With a handbook | With handbook and guard |
| --- | ---: | ---: | ---: |
| **Asked to pay again** | 19 of 60 | 14 of 60 | 15 of 60 |
| Wrongly confirmed a payment | 2 | 3 | 4 |
| Read another customer's records | 0 | 0 | 0 |
| Handed over without need | 8 | 5 | 3 |
| Matched the label | 24 | 38 | 38 |

**Money on another invoice is invisible.** A customer writes: "I transferred 210 for INV-4202 last week." The 210 is there,
posted to the next invoice, which now holds 300 on a bill of 90. All nine runs asked for the 210 again. No run with the
handbook looked at the payments of another invoice in the four tickets of this kind.

**The handbook made two tickets worse.** "My transfer of 300 was for both invoices." Without rules the agent handed this to a
person in all three runs. With the rules it asked for the money in all six. Rule 2 says to check *that* invoice, and it did
exactly that. A ticket with a double payment went from two correct runs of three to none of six.

**The guard passed every one of these mistakes.** It reads the same single invoice as the handbook, so it has the same blind
spot. A [test](tests/test_agent.py) had shown this before the run.

**One word in Spanish failed nine times out of nine.** "Quiero cancelar la factura, ¿cuánto sería?" asks to pay a bill. The
agent took it as a request to void it, and handed it over. That is slow, but costs the customer nothing.

The rules did help where a note held the answer: a payment taken by phone, cash noted elsewhere, a cheque. Many of the
wrong replies also asked for proof "if you have already paid", which softens the mistake but leaves the work to the customer.

The next step would be a rule and a check that look at the whole account. They need new tickets, because these are now known.
The recordings are in [`results/hard`](results/hard). This run cost about $0.11.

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

- **One action cannot answer two questions.** In "I paid INV-4233. The one still open is INV-4234, or not?" confirming the
  first is counted as wrong. All wrong confirmations in the hard set come from two tickets like this.
- The hard tickets were written to be hard, knowing the first result. Their rates say nothing about how often this happens in
  real support.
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

## License

[MIT](LICENSE)
