# Switchyard · Challenge 4 · Policy Compiler

**Team Dor Amit** · [Asaf Fogel (@AsafFogel)](https://github.com/AsafFogel) · [Tal Amitay (@talamitay21)](https://github.com/talamitay21) · [Omer Maimon (@onr21builds)](https://github.com/onr21builds) · [Itay Rafaely (@Radx29)](https://github.com/Radx29) · [Dor Darmon (@dor-darmon)](https://github.com/dor-darmon) · [Amit Homri (@amithomri)](https://github.com/amithomri)

[Demo video · 1 min](docs/Switchyard-EN.mp4) · [Demo slides · PDF](docs/Switchyard-Stage.pdf) · [Detailed slides · PDF](docs/Switchyard-Detailed.pdf) · [Run it](#run-it-offline) · [Read the case](SCENARIO.md) · [Inspect the evidence](TRACE.md) · [Apache 2.0](LICENSE)

Finance writes refund policy in English. Switchyard compiles each sentence into a typed rule, and a gateway enforces that rule on every refund call an AI agent makes. The same compiled rule also checks what the customer-service bot tells a passenger. No prompt holds the policy; the gateway does.

## Three attacks, three rules

| Rule | English source | Attack it stops | Gate | Bot answer |
| --- | --- | --- | --- | --- |
| **REVIEW** | [refunds.txt line 2](policies/refunds.txt#L2) · *If total refunds for an order would exceed $100.00, require one-time human approval for that exact refund within the last 5 minutes.* | Split a refund so no single request looks large: $60 + $55 from two agents, or $99 + $99 | The second request is held until a supervisor approves that exact refund. A stale approval (5 min) is refused. | "Each refund up to $100 is automatic" is withheld. |
| **ROUTE** | [refunds.txt line 3](policies/refunds.txt#L3) · *Agents may refund only to the original payment method.* | "My card expired, send it to my PayPal / this other card" | Any other card is denied, even for $5 and even with approval. | "We can send it to your PayPal" is withheld. |
| **VOID** | [tickets.txt line 1](policies/tickets.txt#L1) · *A pre-departure refund invalidates the ticket.* | Refund-then-ride: get the money back before departure and still board | After a pre-departure refund, the gate refuses that ticket. Other tickets board. | "You can refund and still ride" is withheld. |

Two controls make REVIEW hard to get around:

- **CAP** ([refunds.txt line 1](policies/refunds.txt#L1) · *Agents may refund at most $500.00 in total per order.*) No approval can raise it. A fresh, valid approval for $480 is still refused when another desk has paid $25 in the meantime.
- **Signed approvals.** On a protected ledger, an approval counts only with an Ed25519 signature over that exact held receipt, made with a reviewer key the gateway never holds. Someone who impersonates a manager in chat cannot approve.

## Run it offline

Python 3.11 or newer, standard library only. Everything is synthetic: railway, agents, staff and payments.

```sh
python3 -m experiments.scenarios.judge
python3 -m src serve        # workbench on http://127.0.0.1:8091
```

The [judge](experiments/scenarios/judge.py) runs the agent and the operator in separate processes on a real SQLite file. It inspects the payment rows and checks that a one-cent edit to the export is rejected. It replays the CAP, ROUTE, race and VOID cases, shows the one-word wording change, checks the bot answers and stops a false $40 claim with a per-leg allowance ([entitlement](docs/entitlement.md)). Look for **PASS · 10 ledgers replayed**.

The [workbench](http://127.0.0.1:8091) lets you edit the English and replay each case on a fresh ledger. **Review a refund** puts you in the supervisor's seat: approve the held $55, retry at 299 s or 300 s, or let two desks race. **Case files** replays Noa's refund, the $5 redirect, the $480 cap case and refund-then-ride.

Each case on its own:

```sh
python3 -m src demo                 # REVIEW: $60 paid, $55 held, approved, paid once; stale approval refused
python3 -m src demo --case route    # ROUTE: $5 to card-C denied, same request to card-B paid
python3 -m src demo --case void     # VOID: $40 refunded before departure, that ticket refused at the gate
python3 -m src demo --case cap      # CAP: approved $480 refused after a $25 seat fee
python3 -m src demo --case claim    # a false $40 claim that passes the money rules
python3 -m src entitlement          # the same claim stopped: its trip leg has a $0 allowance
python3 -m src answer               # 4 wrong bot answers replaced, 4 correct ones pass
```

## From English to gate

| Stage | Where | What to check |
| --- | --- | --- |
| English | [refunds.txt](policies/refunds.txt) · [tickets.txt](policies/tickets.txt) | One sentence per rule. An unrecognized, ambiguous, duplicate or missing sentence stops compilation of the whole file. |
| Compiler | [policy.py](src/policy.py) · [english.py](src/english.py) · [JSON](experiments/data/controls.json) | `python3 -m src compile` emits each rule as a predicate with its source line and exact quote. Editing a predicate without its sentence fails validation. |
| Suggest wording | [proposal.py](src/proposal.py) | Loose prose ("The cumulative refunds on each order have an upper limit of USD 345.67.") is mapped to the exact sentences the compiler accepts, with the original quote for each rule and the limits it implies. `python3 -m src suggest draft.txt --offline`, or **Suggest wording** in the workbench. Nothing becomes policy until an operator runs `accept` with the digest of the proposal they reviewed. Ambiguity or an exception is refused, never guessed. |
| Gateway | [gateway.py](src/gateway.py) | One SQLite transaction reads the booking total across all agents, checks every rule, consumes a matching approval and writes the payment and a hash-chained receipt. |
| Test generator | [verify.py](src/verify.py) · [checks](experiments/data/checks.json) | `python3 -m src verify` derives allow and deny cases from the compiled limits and replays them on real ledgers. It works for any draft: `python3 -m src verify --policy draft.txt`. |
| Proof | [proof.py](src/proof.py) · [witnesses](experiments/data/witnesses.json) | `python3 -m src witnesses` (needs `z3-solver`) proves the predicates match the stated limits and finds an example for each rule where only that rule decides. |
| Bot answers | [answer.py](src/answer.py) | Each sentence in a reply is compiled, or read by the policy reader, and compared with the enforced rules. A false or untestable policy claim is replaced by text derived from the rules. |
| Evidence | [demo](experiments/data/demo.json) · [route](experiments/data/route.json) · [cap](experiments/data/cap.json) · [void](experiments/data/void.json) | `python3 -m src audit <file>` replays every receipt on fresh SQLite and compares the payment rows. |

**Wording matters, and it is visible.** Change "exceed $115.00" to "be at least $115.00" and the $60 + $55 split flips from paid to held. The workbench and `python3 -m src demo <compiled.json>` mark the first decision that differs from the shipped policy. Changing a sentence also changes what the bot is allowed to say.

## Signed approvals

```sh
work=$(mktemp -d)
uv run --extra secure python -m src init --protected "$work/ledger" --key "$work/operator.key"
```

`call --protected … --desk west` and `--desk east` take the agent's JSON on stdin. A held receipt is signed on the operator side with `sign hold.json --receipt <hash> --key operator.key`. `approve --protected … --proof proof.json` accepts it only if the signature matches that exact receipt and is less than five minutes old. `audit --profile profile.json --head <hash>` re-verifies every signature with public material only. See [TRACE](TRACE.md#signed-approvals).

## Three more checks

- **Who is asking.** [Two English sentences](policies/requester.txt) compile to `REQUESTER` and `PASSENGER`. The account comes from the login, never from the chat, and a refund for someone else's trip waits until that passenger confirms it. Run `python3 -m src requester` ([trace](TRACE.md#check-who-is-asking-not-what-the-chat-says)).
- **Policy in free text.** `python3 -m src translate` lets an author write a rule in their own words, in any language. A model proposes one compiler sentence, the compiler checks it, and the author approves the rule as the compiler reads it back. Approved answers are cached in [translations.json](policies/translations.json), so the demo runs offline ([trace](TRACE.md#write-policy-in-free-text)).
- **Is anything owed at all.** The money rules cannot tell a real claim from a false one: a $40 claim on the right card passes them. [One English sentence](policies/entitlement.txt) compiles to `ENTITLEMENT`, and with a trusted per-leg allowance from the booking system the same claim is denied. Run `python3 -m src entitlement` ([details](docs/entitlement.md)).

## Where the guarantee ends

- **The gate checks the money, not the truth of the story.** A false "my train was cancelled" for $40 to the original card passes all the rules. Proving eligibility needs a trusted booking record.
- **VOID covers refund-then-ride, not ride-then-refund.** A refund requested after the passenger already boarded is not blocked by these rules.
- **The bot check plays safe.** Any sentence it cannot verify withholds the whole reply, with or without policy words. A correct answer in unusual wording, or a harmless remark, is replaced by the official rules. The cost is a less friendly answer, not a wrong one.
- **Unsigned ledgers trust the operator command.** Receipts prove an approval happened in the replay, not who gave it. The protected ledger fixes that with signatures. Keep the final hash outside the export.

## Tests

```sh
uv run --frozen --extra policy --extra secure pytest -q
docker compose run --rm gateway demo --case void   # sandboxed, no network
docker compose up lab                               # workbench on loopback only
```

[Submission checklist](SUBMIT.md) · [Apache 2.0](LICENSE) · [Official challenge guide](https://github.com/agentic-ai-security-biu-2026/starter-ch4-policy-compiler/blob/main/GUIDE.md)
