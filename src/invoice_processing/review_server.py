"""Composition root for the review workflow: ``serve`` the review API, ``intake`` a folder,
``plant`` known-bad pages in the clean list to measure the reviewer (ADR 0016), or show the
``backlog`` (runbooks A.7 and A.14, docs/runbooks/).

Runs in the container (ADR 0013). Settings come from the environment Docker Compose sets:

- ``WORKBENCH_DIR``: working data (ledger, checkpoints, audit, inbox, digest key);
- ``PAGES_DIR``: the folder pages arrive in; runs store page paths relative to it;
- ``POLICY_FILE``: the trusted tier file, ``config/autonomy.json``;
- ``LIMITS_FILE``: the money limits, ``config/limits.json`` (ADR 0017);
- ``INVOICE_REVIEWER``: the reviewer's identity. The API answers only on this machine's
  loopback address, so whoever can reach it is the one local reviewer (ADR 0012, decision 6);
- ``OLLAMA_BASE_URL`` and ``VISION_MODEL``: the local vision reader;
- ``REVIEW_ORIGINS``: where the review screen is served, comma-separated, when not the
  default local ports (on k3d, ``http://localhost:8080``).
"""

from __future__ import annotations

import argparse
import os
from datetime import date
from pathlib import Path

from invoice_processing.autonomy import ActorIdentity, load_policy_config
from invoice_processing.extraction import OcrLine
from invoice_processing.generator_v1 import KNOWN_VENDOR_NAMES, RECURRING_CADENCES
from invoice_processing.limits import load_limits
from invoice_processing.ocr import RapidOcrReader
from invoice_processing.regions import LocalRegionReader
from invoice_processing.review_api import REVIEW_ORIGINS, create_app
from invoice_processing.vision import VisionFields, VisionReader, ollama_client
from invoice_processing.workflow import Workflow, WorkflowSettings, intake_folder


class LocalPageReader:
    """RapidOCR and the local vision model, as measured in milestones 2 to 5."""

    def __init__(self, ocr: RapidOcrReader, vision: VisionReader) -> None:
        self._ocr = ocr
        self._vision = vision

    def read(self, path: Path) -> tuple[VisionFields, list[OcrLine]]:
        return self._vision.read(path), self._ocr.read(path)


def review_origins() -> frozenset[str]:
    """The screen's origins: from ``REVIEW_ORIGINS`` when set, else the local defaults."""
    configured = os.environ.get("REVIEW_ORIGINS")
    if not configured:
        return REVIEW_ORIGINS
    return frozenset(origin.strip() for origin in configured.split(",") if origin.strip())


def workflow_settings() -> WorkflowSettings:
    """Thresholds for routing, with the money limits from ``LIMITS_FILE`` (ADR 0017)."""
    limits = load_limits(Path(os.environ.get("LIMITS_FILE", "config/limits.json")))
    return WorkflowSettings(
        KNOWN_VENDOR_NAMES,
        RECURRING_CADENCES,
        large_payment_cents=limits.large_payment_from_cents,
        auto_approve_limit_cents=limits.clean_list_max_cents,
    )


def build_workflow() -> Workflow:
    reviewer = os.environ.get("INVOICE_REVIEWER", "local-reviewer")
    policy = load_policy_config(Path(os.environ.get("POLICY_FILE", "config/autonomy.json")))
    if reviewer not in policy.reviewers:
        # Every decision would be ignored as untrusted; fail at start, not silently.
        raise ValueError(f"INVOICE_REVIEWER {reviewer!r} is not a reviewer in the policy file")
    ocr = RapidOcrReader()
    vision = VisionReader(ollama_client(), os.environ.get("VISION_MODEL", "qwen3-vl:4b-instruct"))
    return Workflow(
        Path(os.environ.get("WORKBENCH_DIR", ".workbench/state")),
        LocalPageReader(ocr, vision),
        policy,
        identity=lambda: ActorIdentity(reviewer, True),
        settings=workflow_settings(),
        pages_dir=Path(os.environ.get("PAGES_DIR", ".workbench/incoming")),
        regions=LocalRegionReader(ocr, vision),
    )


def print_backlog(workflow: Workflow) -> None:
    """Counts and oldest arrival per list, then the reviewer's measures (runbook A.14)."""
    for name, waiting in workflow.backlog().items():
        oldest = workflow.oldest_arrival(name) or "-"
        print(f"{name:7} {len(waiting):4} waiting, oldest arrived {oldest}")
    metrics = workflow.gate_metrics()
    rate = metrics.seeded_catch_rate
    print(
        f"decided {metrics.decided}, approval rate {metrics.approval_rate},"
        f" median seconds to decide {metrics.median_seconds_to_decide};"
        f" planted caught {'-' if rate is None else f'{rate:.0%}'}"
        f" of {metrics.seeded_decided}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(prog="invoice-review")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve", help="serve the review API on port 8000")
    intake = commands.add_parser("intake", help="read and route every page in a folder")
    intake.add_argument("folder", type=Path)
    plant = commands.add_parser(
        "plant",
        help="put every page in a folder of known-bad pages in the clean list; each file"
        " name shows as its invoice id, so name them like real ones",
    )
    plant.add_argument("folder", type=Path)
    commands.add_parser("backlog", help="what is waiting, by list, and the seeded catch rate")
    args = parser.parse_args()
    if args.command == "serve":
        import uvicorn

        # 0.0.0.0 inside the container only; Compose publishes the port on 127.0.0.1.
        uvicorn.run(create_app(build_workflow(), review_origins()), host="0.0.0.0", port=8000)  # noqa: S104
        return
    if args.command == "backlog":
        print_backlog(build_workflow())
        return
    if args.command == "plant":
        workflow = build_workflow()
        for page in sorted(args.folder.glob("*.png")):
            result = workflow.plant(page, date.today())
            if result.status == "already_received":
                print(f"{page.name}: not planted, already received as {result.invoice_id}")
            else:
                print(f"{result.invoice_id}: planted, {result.status}")
        return
    for result in intake_folder(build_workflow(), args.folder, today=date.today()):
        print(f"{result.invoice_id}: {result.status} {result.verdict or ''} {result.tool or ''}")


if __name__ == "__main__":
    main()
