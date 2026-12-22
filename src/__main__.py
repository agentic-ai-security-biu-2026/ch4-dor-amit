"""Switchyard CLI. The agent controls only the JSON on the call command's stdin."""

import argparse
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from threading import BrokenBarrierError

from .demo import CASES, SOURCE, TICKETS, audit, demo, load_tickets
from .gateway import Gateway
from .io_utils import canonical, decode
from .policy import compile_policy, compile_ticket_policy, load_artifact
from .verify import verify


def arguments():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="create an isolated protected railway ledger")
    init.add_argument("--protected", type=Path, required=True, help="new ledger directory")
    init.add_argument("--key", type=Path, required=True, help="new operator .key outside it")
    init.add_argument("--policy", type=Path, help="finance clauses in English, pinned at creation")
    sign = commands.add_parser("sign", help="sign an exact review receipt on the operator side")
    sign.add_argument("hold", type=Path)
    sign.add_argument(
        "--cancel", action="store_true", help="sign a cancellation of this hold or unpaid approval"
    )
    sign.add_argument("--key", type=Path, required=True)
    sign.add_argument("--receipt", required=True, help="hash of the hold you reviewed")
    compiler = commands.add_parser("compile", help="compile English to JSON")
    compiler.add_argument(
        "source", nargs="?", type=Path, default=SOURCE, help="English file or - for stdin"
    )
    compiler.add_argument("--tickets", action="store_true", help="compile the ticket rule (VOID)")
    words = commands.add_parser("translate", help="translate free-text instructions to rules")
    words.add_argument("instructions", nargs="*", help="omit to read one per line from stdin")
    words.add_argument("--approve", action="store_true", help="confirm and cache each new rule")
    proposal = commands.add_parser("suggest", help="produce a review-only English draft")
    proposal.add_argument("source", type=Path)
    checker = proposal.add_mutually_exclusive_group(required=True)
    checker.add_argument("--port", type=int, help="require a second check by a model on 127.0.0.1")
    checker.add_argument("--offline", action="store_true", help="extract a draft without a model")
    checker.add_argument("--questions", action="store_true", help="list sentences to clarify")
    checker.add_argument("--answers", type=Path, help="review a completed questions file offline")
    checker.add_argument(
        "--reading-form", action="store_true", help="export the sentences for a second reader"
    )
    checker.add_argument("--reading", type=Path, help="check a second reader's groupings offline")
    checker.add_argument(
        "--inspect-reading",
        type=Path,
        help="inspect unverified boundaries without producing a draft",
    )
    checker.add_argument(
        "--reader-port", type=int, help="request sentence groupings from a model on 127.0.0.1"
    )
    accept = commands.add_parser("accept", help="save the operator-reviewed draft as English")
    accept.add_argument("proposal", type=Path)
    accept.add_argument("--digest", required=True, help="digest of the exact proposal reviewed")
    accept.add_argument("--out", required=True, type=Path, help="new English file")
    race = commands.add_parser("race", help="run two agents concurrently on the same booking")
    race.add_argument("--json", action="store_true")
    for name, help_text in {
        "entitlement": "check the claim against per-leg booking records",
        "requester": "check who asks for a refund against the signed-in account",
        "demo": "replay a refund scenario on a fresh ledger",
        "answer": "check customer replies against the compiled refund and ticket rules",
        "verify": "generate guard and gateway checks",
        "witnesses": "find isolating examples with optional Z3",
        "call": "send one JSON object from stdin to the agent port",
        "approve": "approve one exact held receipt as the operator",
        "cancel": "retire an outstanding request by its current hold or approval receipt",
        "export": "export payments and receipts from a local ledger",
    }.items():
        command = commands.add_parser(name, help=help_text)
        inputs = command.add_mutually_exclusive_group() if name == "verify" else command
        inputs.add_argument(
            "artifact", type=Path, nargs="?", help="compiled JSON, defaults to refunds.txt"
        )
        if name == "verify":
            inputs.add_argument(
                "--policy", type=Path, help="compile English from a file or - for stdin"
            )
            command.add_argument(
                "--out", type=Path, help="new directory for replayable ledger exports"
            )
        if name in {"call", "approve", "cancel", "export"}:
            ledger = command.add_mutually_exclusive_group(required=True)
            ledger.add_argument("--db", type=Path, help="unsigned rehearsal database")
            ledger.add_argument("--protected", type=Path, help="existing protected directory")
        if name == "call":
            command.add_argument("--desk", help="launcher-bound desk identity")
        if name in ("approve", "cancel"):
            command.add_argument("--receipt", required=True)
            command.add_argument("--proof", type=Path, help="detached operator signature")
        if name == "demo":
            command.add_argument("--case", choices=CASES, default="storm")
        if name == "answer":
            command.add_argument("--reply", help="check one policy answer instead of the examples")
        if name in ("demo", "entitlement", "requester", "answer"):
            command.add_argument("--json", action="store_true")
    check = commands.add_parser("audit", help="replay a demo or ledger export against fresh SQLite")
    check.add_argument("evidence", type=Path)
    check.add_argument(
        "--proposal", type=Path, help="match original English to this ledger's policy"
    )
    check.add_argument("--digest", help="independent digest of the reviewed proposal")
    check.add_argument(
        "--head", help="independent last receipt hash, required for protected ledgers"
    )
    check.add_argument(
        "--profile", type=Path, help="expected public profile for a protected ledger"
    )
    lab = commands.add_parser("serve", help="run the isolated policy workbench")
    lab.add_argument("--port", type=int, default=8091)
    lab.add_argument(
        "--container", action="store_true", help="only with a loopback Compose mapping"
    )
    return cli.parse_args()


def print_demo(bundle):
    print(f"Policy {bundle['artifact']['digest']}")
    if "projection" in bundle["artifact"]:
        print("The ledger shows paid refunds. Cap and review also count other pending refunds.")
    print(" #  Request                    Decision  Ledger (USD)    Controls")
    for e in bundle["events"]:
        print(
            f"{e['seq']:2}  {e['label']:26} {e['decision'].upper():8}  "
            f"{e['before_cents'] / 100:6.2f} → {e['after_cents'] / 100:6.2f}  "
            f"{', '.join(e['failed']) or '—'}"
        )
    count = len(bundle["payments"])
    print(f"{count} payment{'s' if count != 1 else ''} | replay verified | head {audit(bundle)}")
    if bundle.get("first_change"):
        print("First changed decision or reason at event", bundle["first_change"])


def read_policy(path: Path) -> str:
    """Bound English inputs before compilation, including a pipe from Compose."""
    if path == Path("-"):
        # An allowed typographic apostrophe or hyphen takes three bytes.
        return sys.stdin.buffer.read(3 * 8192 + 1).decode("utf-8")
    with path.open(encoding="utf-8", newline="") as source:
        return source.read(8193)


def _response(path, blank, field, port=None):
    """Bind offline replies to the source. Give each model only its own question."""
    if port is not None:
        from .proposal import _local_reply

        try:
            answer = _local_reply(
                port, blank["instructions"], blank.get("sentences", blank["source"]), 192
            )
        except RuntimeError as error:
            raise ValueError(str(error)) from error
        return answer
    with path.open("rb") as response:
        raw = response.read(131073)
    if len(raw) > 131072:
        raise ValueError(f"Expected a {field} of at most 128 KiB")
    reply = decode(raw)
    if type(reply) is not dict or field not in reply or {**reply, field: None} != blank:
        raise ValueError(f"The {field} form must match the original sentences.")
    return reply[field]


def execute(args):
    if args.command == "suggest":
        from .proposal import clarify, questions, suggest

        source = read_policy(args.source)
        if (
            args.reading_form
            or args.reading
            or args.inspect_reading
            or args.reader_port is not None
        ):
            from .reading import form, from_model, inspect_reading, interpret

            if args.reading_form:
                return form(source)
            if args.reader_port is not None:
                try:
                    return from_model(source, args.reader_port)
                except RuntimeError as error:
                    raise ValueError(str(error)) from error
            reading = _response(args.reading or args.inspect_reading, form(source), "reading")
            if args.inspect_reading:
                return inspect_reading(source, reading)
            return interpret(source, reading)
        if args.questions:
            return questions(source)
        if args.answers:
            with args.answers.open("rb") as response:
                raw = response.read(131073)
            if len(raw) > 131072:
                raise ValueError("Expected a questions file of at most 128 KiB")
            answers = decode(raw)
            if (
                type(answers) is not dict
                or set(answers) != {"source", "answers"}
                or answers["source"] != source
            ):
                raise ValueError("Questions must match the exact original source")
            return clarify(source, answers["answers"])
        try:
            return suggest(source, args.port)
        except RuntimeError as error:
            raise ValueError(str(error)) from error
    if args.command == "accept":
        from .proposal import accept

        return accept(decode(args.proposal.read_bytes()), args.digest, args.out)
    if args.command == "init":
        from .protection import initialize

        return initialize(
            args.protected, args.key, policy=read_policy(args.policy) if args.policy else None
        )
    if args.command == "sign":
        from .protection import sign

        return sign(decode(args.hold.read_bytes()), args.receipt, args.key, cancel=args.cancel)
    if args.command == "serve":
        from .server import serve

        return serve("0.0.0.0" if args.container else "127.0.0.1", args.port)
    if args.command == "translate":
        return translate_command(args)
    if args.command == "race":
        from .rehearsal import rehearse

        result = rehearse("race", 0, 30, "")
        return result if args.json else print_demo(result)
    if args.command == "compile":
        if args.tickets:
            source = TICKETS if args.source == SOURCE else args.source
            return compile_ticket_policy(read_policy(source))
        return compile_policy(read_policy(args.source))
    if args.command == "audit":
        bundle = decode(args.evidence.read_bytes())
        if args.profile or (type(bundle) is dict and "protection" in bundle):
            from .protection import load_profile

            if not args.profile:
                raise ValueError("Supply the independently trusted --profile for this ledger")
            if not args.head:
                raise ValueError(
                    "Supply the independently retained --head for this protected ledger"
                )
            expected = load_profile(args.profile)
            if (
                type(bundle) is not dict
                or set(bundle) != expected.keys() | {"events", "head", "payments"}
                or any(canonical(bundle.get(k)) != canonical(v) for k, v in expected.items())
            ):
                raise ValueError("Evidence does not match the trusted profile")
        result = {"verified_head": audit(bundle, args.head)}
        if args.proposal is not None or args.digest is not None:
            from .proposal import verify_proposal

            if not args.proposal or not args.digest:
                raise ValueError("Supply both --proposal and its independently retained --digest")
            record = verify_proposal(decode(args.proposal.read_bytes()), args.digest)
            if "artifact" not in bundle or bundle["artifact"]["source"] != record["draft"]:
                raise ValueError("The exact reviewed draft is not the source of this ledger")
            result["proposal"] = {
                "digest": record["digest"],
                "policy": bundle["artifact"]["digest"],
            }
            if "clarification" in record:
                result["proposal"]["clarification"] = record["clarification"]
                result["proposal"]["clarified_clauses"] = record["evidence"]
            else:
                result["proposal"]["original_clauses"] = record["evidence"]
                if "reading" in record:
                    result["proposal"]["reading"] = record["reading"]
                    result["proposal"]["warning"] = record["warning"]
        return result
    if getattr(args, "protected", None):
        from .protection import load_profile

        if args.artifact:
            raise ValueError("Protected ledgers already pin their policies and registers")
        return ledger_command(args, load_profile(args.protected / "profile.json"))
    if args.command == "verify" and args.policy:
        artifact = compile_policy(read_policy(args.policy))
        return {"artifact": artifact, **verify(artifact, out=args.out)}
    artifact = (
        load_artifact(decode(args.artifact.read_bytes()))
        if args.artifact
        else compile_policy(SOURCE.read_text(encoding="utf-8"))
    )
    if args.command == "answer":
        from .answer import check_reply, replay

        if args.reply is not None:
            result = check_reply(artifact, args.reply, load_tickets())
            return result if args.json else print(result["reply"])
        cases = replay(artifact)
        if args.json:
            return {"policy": artifact["digest"], "cases": cases}
        print(f"Policy {artifact['digest']}")
        for case in cases:
            print(f"\n{case['scenario']} · {case['question']}")
            for result in case["replies"]:
                if result["verdict"] == "replace":
                    print("  BLOCKED", result["withheld"])
                    print("  Instead", result["reply"])
                else:
                    print("  PASS   ", result["reply"])
            event = case["gate"]
            decision = ", ".join(event["failed"]) or event["decision"].upper()
            print(f"  Receipt {event['seq']} · {event['label']} · {decision}")
        return
    if args.command == "entitlement":
        from .entitlement import entitlement_demo

        bundle = entitlement_demo(artifact)
        return bundle if args.json else print_demo(bundle)
    if args.command == "requester":
        from .requester import requester_demo

        bundle = requester_demo(artifact)
        return bundle if args.json else print_demo(bundle)
    if args.command == "demo":
        bundle = demo(artifact, args.case)
        return bundle if args.json else print_demo(bundle)
    if args.command == "verify":
        return verify(artifact, out=args.out)
    if args.command == "witnesses":
        from .proof import witnesses

        return witnesses(artifact)
    return ledger_command(args, {"artifact": artifact})


def translate_command(args):
    from .translate import anthropic_llm, approve, translate

    lines = args.instructions or [line for line in sys.stdin.read().splitlines() if line.strip()]
    clauses = {}
    for instruction in lines:
        result = translate(instruction, anthropic_llm())
        print(f"\n{instruction}")
        if "unsupported" in result:
            print(f"  UNSUPPORTED · {result['unsupported']}")
        else:
            print(f"  {result['rule']} · {result['clause']}\n  Reads as: {result['reads']}")
            clauses[result["rule"]] = result["clause"]
        if args.approve and input("  Approve? [y/N] ").strip().lower() == "y":
            approve(result)
    print("\n" + "\n".join(clauses.values()))
    finance = [clauses[r] for r in ("CAP", "REVIEW", "ROUTE") if r in clauses]
    if len(finance) == 3:
        digest = compile_policy("\n".join(finance) + "\n")["digest"]
        same = digest == compile_policy(SOURCE.read_text(encoding="utf-8"))["digest"]
        print(f"Compiled refund policy {digest}" + (" · same as refunds.txt" * same))


def ledger_command(args, profile):
    protected = args.protected
    if args.command == "call" and bool(protected) != (args.desk is not None):
        raise ValueError("Use --desk with --protected")
    if args.command in ("approve", "cancel") and bool(protected) != bool(args.proof):
        raise ValueError("Use --proof with --protected")
    db = protected / "refunds.sqlite" if protected else args.db
    with closing(Gateway(path=db, must_exist=bool(protected), **profile)) as gateway:
        if args.command == "call":
            port = gateway.port(args.desk if args.desk is not None else "desk")
            data = sys.stdin.buffer.read(8193)
            try:
                raw = decode(data) if len(data) <= 8192 else None
            except ValueError:
                raw = None  # Redacted denial, even for malformed JSON.
            return port.call(raw)
        if args.command in ("approve", "cancel"):
            proof = decode(args.proof.read_bytes()) if args.proof else None
            operation = gateway.approve if args.command == "approve" else gateway.cancel
            return operation(args.receipt, proof=proof)
        return gateway.export()


def main() -> int:
    args = arguments()
    try:
        result = execute(args)
        if result is not None:
            print(json.dumps(result, indent=2, ensure_ascii=True, allow_nan=False))
            if result.get("decision") == "deny":
                return 3
    except (
        ValueError,
        LookupError,
        OSError,
        sqlite3.Error,
        ImportError,
        BrokenBarrierError,
    ) as error:
        print(f"switchyard: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
