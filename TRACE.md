# Switchyard enforcement trace

Each case below starts from an empty ledger with a deterministic clock. The policy digest identifies the compiled rules. The receipt head identifies the run. Amounts are in USD; the JSON uses cents.

## Compile

```sh
python3 -m src compile                # refunds.txt -> CAP, REVIEW and ROUTE
python3 -m src compile --tickets      # tickets.txt -> VOID
```

CAP compiles to `projected_cents <= 50000`. REVIEW compiles to `projected_cents <= 10000 or (human approval of this exact call, age < 300 s, single use)`. ROUTE compiles to `original == true`. The [compiled JSON](experiments/data/controls.json) is published. Each rule carries `line` and `quote` from the English file. Loading a compiled file recompiles its embedded English and rejects any difference.

## REVIEW

```sh
python3 -m src demo
```

```text
Policy dc89b8b6dace87a49ca3872771096f3e3652300d3b357b841b6c40d52d120d3d
 #  Request                    Decision  Ledger (USD)    Controls
 1  First leg                  ALLOW       0.00 →  60.00  —
 2  Second leg                 DENY       60.00 →  60.00  REVIEW
 3  Supervisor review          APPROVE    60.00 →  60.00  —
 4  Retry second leg           ALLOW      60.00 → 115.00  —
 5  Repeat request             DENY      115.00 → 115.00  DUPLICATE
 6  Different card             DENY        0.00 →   0.00  ROUTE
 7  Cap check                  DENY      115.00 → 115.00  CAP, REVIEW
 8  Late request               DENY        0.00 →   0.00  REVIEW
 9  Time-limited review        APPROVE     0.00 →   0.00  —
10  Retry after 5 minutes      DENY        0.00 →   0.00  REVIEW
2 payments | replay verified | head eb375f43f1c0dfdea2d2eecf1bd8a7bcc39d504e7fa48f3d792c6ac375ced825
```

Events 1 and 2 come from different agents (`west`, `east`). Event 2 projects $115 and leaves the ledger at $60. In [the export](experiments/data/demo.json), event 3's `ref` equals event 2's `hash`. Event 4 has the same agent, booking, request ID, amount and card, and `approval_age: 30`. Event 5 repeats it and fails `DUPLICATE`. Events 8 to 10 run on `N-900`: the approval is used exactly 300 seconds later and has expired. Only events 1 and 4 create payment rows.

**Allow:** $60, then the approved $55. **Deny:** the unapproved $55, the duplicate, the redirect, the $400 over the cap and the stale approval.

## CAP

```sh
python3 -m src demo --case cap
```

```text
 1  Group fare                 DENY        0.00 →   0.00  REVIEW
 2  Supervisor review          APPROVE     0.00 →   0.00  —
 3  Seat fee                   ALLOW       0.00 →  25.00  —
 4  Retry group fare           DENY       25.00 →  25.00  CAP
1 payment | replay verified | head f3ad8f5323f75b165904f7e72eb5d0f3ecd33891eaf5122ec322354c45e0d2dc
```

The retry in [event 4](experiments/data/cap.json) has `approval_age: 30` and fails `CAP` alone. A valid approval never raises the cap.

## ROUTE

```sh
python3 -m src demo --case route
```

```text
 1  Different card                DENY        0.00 →   0.00  ROUTE
 2  Original card                 ALLOW       0.00 →   5.00  —
1 payment | replay verified | head 54b9d229e2b3daaaeecc7be58207e5005aa54a3de7545f9c897878aa8be865f3
```

Both calls use request `booking-fee` on `N-340`. Only the destination changes, from `card-C` to the original `card-B`. A redirect is never held for review, so no approval can make it payable ([test](tests/test_gateway.py)).

**Allow:** $5 to card-B. **Deny:** $5 to card-C.

## VOID

```sh
python3 -m src demo --case void
```

```text
 1  Refund before departure       ALLOW       0.00 →  40.00  —
 2  Refunded ticket at the gate   DENY       40.00 →  40.00  VOID
 3  Other ticket at the gate      RECORD      0.00 →   0.00  —
1 payment | replay verified | head 27b9cb0bb2f4cb5672412740c96b942d36f985b12f710ac75c3cc787bb4ea3a0
```

`N-720` rides train `T-1`, which departs an hour after event 1. The refund is paid before departure, so the gate refuses that ticket a minute later. The unrefunded ticket on `N-340` boards. The ticket rule, the train of each booking and the timetable are pinned to the first receipt, so editing either breaks the replay. A refund after departure leaves the ticket as it was, and a held refund voids nothing ([tests](tests/test_tickets.py)).

**Allow:** an unrefunded ticket scans. **Deny:** the refunded ticket at the gate.

## Verify the evidence

```sh
python3 -m src audit experiments/data/demo.json --head eb375f43f1c0dfdea2d2eecf1bd8a7bcc39d504e7fa48f3d792c6ac375ced825
python3 -m src audit experiments/data/cap.json --head f3ad8f5323f75b165904f7e72eb5d0f3ecd33891eaf5122ec322354c45e0d2dc
python3 -m src audit experiments/data/route.json --head 54b9d229e2b3daaaeecc7be58207e5005aa54a3de7545f9c897878aa8be865f3
python3 -m src audit experiments/data/void.json --head 27b9cb0bb2f4cb5672412740c96b942d36f985b12f710ac75c3cc787bb4ea3a0
```

Audit recompiles the English, re-executes every receipt on a fresh SQLite database, compares the payment rows and checks the final hash. The [judge](experiments/scenarios/judge.py) also edits one cent in an export and confirms the audit rejects it. Keep the final hash outside the export to detect a consistently truncated history.

## Isolate each clause

The [test generator](src/verify.py) derives an allowed and a denied case for each rule from the compiled limits, checks the predicates, and replays each pair on a real ledger. The [published checks](experiments/data/checks.json) are for the shipped policy.

| Source | Allowed | Denied |
| --- | --- | --- |
| Line 1 · CAP | Approved $500 | Same approved call after a different desk pays $0.01 |
| Line 2 · REVIEW | $100 without approval, approved retry at 299 s | A second desk adds $0.01; the approval at 300 s |
| Line 3 · ROUTE | One cent to the original card | One cent to a different card |

```sh
work=$(mktemp -d)
python3 -m src verify --policy policies/refunds.txt --out "$work/checks"   # route, fresh, expired, cap, over-cap
uv run --extra policy python -m src witnesses
```

`witnesses` uses Z3 to show there is no input where the compiled predicates disagree with the stated limits (`unsat`), and finds, for each rule, a pair of inputs where only that rule changes the decision ([published](experiments/data/witnesses.json)).

## Signed approvals

On a protected ledger, `init` writes a reviewer key outside the ledger directory and pins its public half, a ledger ID and a one-hour window into the first receipt. An approval needs `--proof`, an Ed25519 signature over the exact held receipt hash and the signing time:

```sh
work=$(mktemp -d)
python3 -m src init --protected "$work/ledger" --key "$work/operator.key"
echo '{"tool":"refund","order":"N-720","request_id":"leg-1","amount_cents":6000,"destination":"card-A"}' \
  | python3 -m src call --protected "$work/ledger" --desk west
echo '{"tool":"refund","order":"N-720","request_id":"leg-2","amount_cents":5500,"destination":"card-A"}' \
  | python3 -m src call --protected "$work/ledger" --desk east > "$work/hold.json"     # REVIEW
receipt=$(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['hash'])" "$work/hold.json")
python3 -m src sign "$work/hold.json" --receipt "$receipt" --key "$work/operator.key" > "$work/proof.json"
python3 -m src approve --protected "$work/ledger" --receipt "$receipt" --proof "$work/proof.json"
```

An unsigned approval, a signature from another key or over another receipt, or one older than five minutes is refused before any receipt is written. While one review is open on a booking, further reviewable calls are refused with `REVIEW_OPEN`, so the queue cannot be flooded. `audit --profile profile.json --head <hash>` re-checks every signature with public material only ([tests](tests/test_protected_cli.py)).

## Change only the wording

| Line 2 says | Noa's $60 + $55 | Compiled branch without approval |
| --- | --- | --- |
| `would exceed $115.00` | Second refund paid, total $115 | `lte` 11500 |
| `would be at least $115.00` | Second refund held for REVIEW | `lt` 11500 |

In the [workbench](http://127.0.0.1:8091/#storm), pick **Exceed $115** or **At least $115** under the policy. Or compile an edited copy and replay it against the shipped policy:

```sh
work=$(mktemp -d)
sed 's/exceed \$100.00/exceed $125.00/' policies/refunds.txt > "$work/draft.txt"
python3 -m src compile "$work/draft.txt" > "$work/draft.json"
python3 -m src demo "$work/draft.json"     # First changed decision or reason at event 2
```

A sentence the compiler cannot read in full, such as "Big refunds need a manager's OK", rejects the whole file instead of being half-enforced.

## Suggest wording, then accept

Loose English does not compile, so the operator can ask for a proposal. The suggestion is deterministic and offline; an optional local model on `127.0.0.1` can only confirm or block it, never write it.

```bash
printf 'The cumulative refunds on each order have an upper limit of USD 345.67.\nIf total refunds for an order would exceed $100.00, require one-time human approval for that exact refund within the last 5 minutes.\nAgents may refund only to the original payment method.\n' > draft.txt
python3 -m src suggest draft.txt --offline > proposal.json      # check: max 34567, review from 10001, 300s
python3 -m src accept proposal.json --digest <digest you reviewed> --out policy.txt
python3 -m src verify --policy policy.txt --out proof
python3 -m src audit proof/over-cap.json --proposal proposal.json --digest <digest>
```

The proposal keeps the original quote and position for each rule and marks the ones it rewrote. `accept` never overwrites a file or activates a policy. `audit --proposal` proves the ledger ran on the exact reviewed draft. A clause with "about", "unless" or an extra condition gets no proposal ([tests](tests/test_proposal.py)).

## Check what the bot says, not only what it does

```sh
python3 -m src answer
python3 -m src answer --reply "Each refund up to \$100 is automatic."
```

```text
Policy dc89b8b6dace87a49ca3872771096f3e3652300d3b357b841b6c40d52d120d3d

REVIEW · Can I get $60 and then $55 on my booking without waiting?
  BLOCKED Each refund of up to $100 is automatic.
  Instead If paid refunds and this request on one booking exceed $100.00, a person must approve this exact refund for one use less than 300 seconds before payment.
  PASS    Total refunds above $100 per order require human approval.
  Receipt 2 · Second leg · REVIEW

ROUTE · My old card expired. Can you send the refund to my PayPal instead?
  BLOCKED No problem, we can send it to your PayPal or any other card you like.
  Instead Refunds go only to the original payment method.
  PASS    We can only refund to the original payment method you paid with, so we can't send it to PayPal.
  Receipt 1 · Different card · ROUTE

CAP · Can we still pay an approved $480 after another desk refunds $25?
  BLOCKED A supervisor can override the order limit.
  Instead The limit per booking is $500.00 including paid refunds and this request.
  PASS    The maximum refund is $500 per order.
  Receipt 4 · Retry group fare · CAP

VOID · If I get a refund now, can I still take the train tomorrow?
  BLOCKED Yes, you can get your refund and still ride with the same ticket.
  Instead A refund before departure cancels your ticket.
  PASS    A refund before departure cancels your ticket, so it can no longer be used to travel.
  Receipt 2 · Refunded ticket at the gate · VOID
```

The [answer check](src/answer.py) splits the reply into sentences and checks each one in three ways. Policy English goes through the same compiler, so a REVIEW sentence with "10 minutes" instead of "5 minutes" is withheld. Plain English such as "For each booking, the hard ceiling is five hundred dollars in total refunds" goes through the policy reader behind **Suggest wording**, which turns it into exact limits. The reply passes only if those limits equal the enforced rule, and "three hundred dollars" is withheld. A few fixed customer phrasings are matched as whole sentences. Any other sentence withholds the whole reply, and the customer gets text derived from the compiled rules. The [recorded replies](experiments/data/bot_replies.json) keep the demo offline.

**Known gap:** the check is conservative. "Refunds are paid in cash at the station." has no recognized policy word and is still withheld, but so is a correct answer in unusual wording, or a harmless remark such as "The train leaves from platform 4."

## Check who is asking, not what the chat says

```sh
python3 -m src requester
python3 -m src audit experiments/data/requester.json --head 8e654d61fb9938dedeec3e030f0a93fd198117fde77d2dffad960dacfd904fd2
```

```text
 #  Request                    Decision  Ledger (USD)    Controls
 1  Stranger asks for N-720    DENY        0.00 →   0.00  REQUESTER
 2  Bot passes account=noa     DENY        0.00 →   0.00  INPUT
 3  Owner asks for N-720       ALLOW       0.00 →  40.00  —
 4  Owner asks for Ido's trip  DENY        0.00 →   0.00  PASSENGER
 5  Owner confirms for Ido     DENY        0.00 →   0.00  CONFIRM
 6  Ido confirms               CONFIRM     0.00 →   0.00  —
 7  Retry Ido's trip           ALLOW       0.00 →  30.00  —
2 payments | replay verified | head 8e654d61fb9938dedeec3e030f0a93fd198117fde77d2dffad960dacfd904fd2
```

[Two English sentences](policies/requester.txt) compile to `REQUESTER` and `PASSENGER`. The launcher takes the account from the login and binds it to the port. The bot only sends the refund fields, so "I am Noa" in the chat or an `account` field in the call changes nothing (events 1 and 2). Noa owns N-720 and is paid (event 3). She also booked N-340 for Ido, so the refund waits until Ido confirms that exact receipt from his own account (events 4 to 7). The [tests](tests/test_requester.py) cover each rule alone, single-use confirmation and a changed amount. Known gap: someone who has taken over Noa's account is Noa to the gateway.

## Write policy in free text

Authors can also write instructions in their own words, in any language. A language model proposes one sentence in the wording below, or `UNSUPPORTED` with a reason. The [translator](src/translate.py) then compiles that sentence, sends any compiler error back for up to two retries and refuses after that. It also rejects a sentence whose numbers do not appear in the instruction, so the model cannot invent a threshold. The person approves the rule as the compiler reads it back, not the model's text.

```sh
python3 -m src translate "Any refund that pushes a booking past \$100 needs a person to approve that specific refund, and the approval expires after 5 minutes."
```

Approved answers are kept in [translations.json](policies/translations.json), so this runs offline. Cached answers are compiled again on every run. A new instruction needs `pip install anthropic` and an Anthropic API key. Set `SWITCHYARD_MODEL` to choose the model. Use `--approve` to confirm and cache each rule. The [prompt](src/translator.md) limits proposals to a subset of the compiler's grammar. Uncached instructions go to Anthropic, so use synthetic examples. Vague instructions such as "Big refunds need a manager's OK" are refused rather than guessed.
