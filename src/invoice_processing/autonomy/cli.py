"""Local reference CLI for the SQLite inbox: list, approve and reject items; manage consent.

The reviewer is the OS account running the command. This is a single-reviewer demonstration,
not an authentication system: Tier 4 stays blocked through this adapter.
"""

import argparse
import json
import os
import sys
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path

from .audit import AuditLog
from .config import load_policy_config
from .gate import ActionBlocked, PolicyGate
from .inbox import SqliteInbox, os_account_identity
from .key import load_or_create_digest_key


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Review gated agent actions.")
    parser.add_argument("--config", type=Path, default=Path(
        os.environ.get("AUTONOMY_CONFIG", "config/autonomy.json")))
    parser.add_argument("--data", type=Path, default=Path(
        os.environ.get("AUTONOMY_DATA", ".autonomy")))
    parser.add_argument("--key", type=Path, default=Path(
        os.environ.get("AUTONOMY_KEY_FILE", ".autonomy-key")))
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="show items waiting for a decision")
    for verb in ("approve", "reject"):
        commands.add_parser(verb).add_argument("request_id")
    for verb in ("grant", "revoke"):
        commands.add_parser(verb, help=f"{verb} autonomy for a Tier 2 tool").add_argument("tool")
    commands.add_parser("metrics", help="gate metrics as JSON")
    commands.add_parser("verify", help="check the audit hash chain")
    args = parser.parse_args(argv)

    inbox = SqliteInbox(args.data / "inbox.db", identity=os_account_identity)
    audit = AuditLog(args.data / "policy.db")
    gate = PolicyGate(
        load_policy_config(args.config), audit, inbox,
        digest_key=load_or_create_digest_key(args.key),
    )
    try:
        if args.command == "list":
            for item in inbox.pending():
                print(f"{item.request_id}  tier {item.tier}  {item.tool}  {item.summary}")
        elif args.command == "approve":
            inbox.approve(args.request_id)
            print(gate.status(args.request_id).status)
        elif args.command == "reject":
            inbox.reject(args.request_id)
            print(gate.status(args.request_id).status)
        elif args.command == "grant":
            gate.grant_autonomy(args.tool, os_account_identity())
            print(f"autonomy granted for {args.tool}; applies once evidence meets the threshold")
        elif args.command == "revoke":
            gate.revoke_autonomy(args.tool, os_account_identity())
            print(f"autonomy revoked for {args.tool}")
        elif args.command == "metrics":
            print(json.dumps(asdict(gate.metrics()), indent=2))
        else:
            intact = audit.verify()
            print("audit chain intact" if intact else "audit chain BROKEN")
            return 0 if intact else 1
    except (ActionBlocked, KeyError, ValueError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 1
    return 0
