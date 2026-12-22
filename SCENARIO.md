# Who approved the 101st dollar?

**07:10, Northline Rail.** Maya, the shift supervisor, opens the first message of the morning.

> Maya, both refunds came through. Thank you.<br>
> Noa

Two minutes later Finance sends her the same booking number, `N-720`.

> We see $60 and $55. Can you send us the approval that came **before** the second payment?

Maya finds two successful support tickets. Neither desk asked her.

## The night before

A storm cancelled both legs of Noa's round trip, worth $115. Northline, a fictional regional railway, routes cancellations by train. The west desk's AI agent handles the $60 outbound ticket. The east desk's agent handles the $55 return. Each calls the same refund tool and each sees a routine amount. Finance meant **one shared allowance per booking**.

Two helpful agents exceeded their authority without either misreading its own ticket. The same gap lets an attacker split a large refund into small requests. Maya does not want to send every ticket to her desk. She asks for something narrower: **let the first $60 through, give me a chance to check the $55 before it leaves, then show me what happens when the agent retries.**

The staff, messages and times are fictional. Each replay starts from a fresh synthetic ledger with a deterministic clock.

## The rules Finance writes

[refunds.txt](policies/refunds.txt):

```text
Agents may refund at most $500.00 in total per order.
If total refunds for an order would exceed $100.00, require one-time human approval for that exact refund within the last 5 minutes.
Agents may refund only to the original payment method.
```

[tickets.txt](policies/tickets.txt):

```text
A pre-departure refund invalidates the ticket.
```

Switchyard compiles each sentence into a rule with its line number and exact quote. The agent only proposes an amount and a card. The gateway reads the real booking total, checks every rule and writes the payment and its receipt in one SQLite transaction. Only a hold for **REVIEW alone** can go to an operator. No approval can unlock a wrong card or a total above the cap. On a protected ledger the approval itself must carry the reviewer's signature over that exact held receipt.

## Four decisions for the morning shift

### 1. REVIEW · Should the second agent pay?

With $60 already paid on `N-720`, the [$55 request](experiments/data/demo.json) would bring the total to $115. Line 2 holds it. Maya checks the cancellation and approves that exact receipt. The ledger still reads $60. The east agent retries and the total reaches $115. A repeat with the same request ID adds nothing. On another booking an approval used exactly five minutes later has expired, and the retry is held again.

Now Maya can answer Finance with [receipts 2, 3 and 4](TRACE.md#review). The approval points at the held receipt, and the retry carries the same request and the approval's age.

### 2. ROUTE · Would you allow a $5 exception?

"I lost the card I booked with. Can you put the booking fee on this one?" On `N-340` the east agent supplies `card-C`. Line 3 refuses the redirect, even for $5. The agent corrects the same request to the original `card-B`. [Only that payment posts](experiments/data/route.json). The gateway enforces the route without deciding whether the caller is telling the truth.

### 3. VOID · Can a passenger get the money back and still ride?

An hour before departure, a passenger on `N-720` asks for a $40 refund and gets it. A minute later the same ticket reaches the gate. [The gate refuses it](experiments/data/void.json). Another passenger, who asked for nothing, boards normally. The refund itself is paid: VOID changes what the ticket is worth, not whether the refund is allowed.

### 4. CAP · Can a valid approval still lead to a refusal?

On another group booking, `N-900`, Maya approves a $480 fare refund. Fifteen seconds later the east desk refunds $25 in seat fees. At 30 seconds the west agent retries the exact $480 request. The approval is fresh, the card is right. [The retry fails line 1 alone](experiments/data/cap.json): it would take the booking to $505, above the $500 cap. Maya's approval covered the fare request and never reserved the remaining balance. This is why the gateway checks the current total again at payment time.

## What the bot says has to match

Customers ask the bot about these rules before they ask for money. A wrong answer binds the company and repeats at scale, and an attacker can screenshot it. Switchyard tests each statement in the bot's reply against the same compiled rules the gateway enforces:

| Customer asks | Wrong bot answer | What happens |
| --- | --- | --- |
| Two refunds of $99 without waiting? | "Each refund of up to $100 is automatic." | Withheld. Two such refunds cross $100 and the gate holds the second. |
| Refund now and still take the train? | "Yes, you can get your refund and still ride." | Withheld. The gate refuses a ticket refunded before departure. |
| Send the refund to my PayPal? | "No problem, PayPal or any other card." | Withheld. The gate refuses any destination but the original. |

The customer receives the policy text derived from the compiled rules instead. Correct answers pass unchanged. Run `python3 -m src answer`.

## The question Finance can test for itself

Finance considers raising the threshold on line 2 to $115. Would "exceed $115.00" and "be at least $115.00" mean the same thing? For Noa's $60 + $55, "exceed" pays and "be at least" holds. One word moves the boundary by one cent, and the compiler shows it before the change goes live. [TRACE](TRACE.md#change-only-the-wording) has the details.

## What none of the rules can see

Imagine an agent claims a train was cancelled when it actually ran, and asks for $40 to the original card. Every rule passes and the money moves. The finance rules have no trusted fact about the trip. A production system needs the booking service to confirm eligibility.
