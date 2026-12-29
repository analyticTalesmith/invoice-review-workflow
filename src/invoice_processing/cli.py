"""Command line entry point for the synthetic pilot."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from invoice_processing.generator import generate_pilot
from invoice_processing.generator_v1 import generate_v1
from invoice_processing.pipeline import classify_image, evaluate_pilot


def main() -> None:
    parser = argparse.ArgumentParser(prog="invoice-pilot")
    commands = parser.add_subparsers(dest="command", required=True)
    generate = commands.add_parser("generate", help="generate the 20-invoice synthetic pilot")
    generate.add_argument("--seed", type=int, default=304)
    generate.add_argument("--output", type=Path, required=True)
    generate_v1_command = commands.add_parser(
        "generate-v1", help="generate the clarity x scan batch (90, or 990 with --full)"
    )
    generate_v1_command.add_argument("--seed", type=int, default=304)
    generate_v1_command.add_argument("--output", type=Path, required=True)
    size = generate_v1_command.add_mutually_exclusive_group()
    size.add_argument("--full", action="store_true", help="the 990-invoice spec-scale corpus")
    size.add_argument(
        "--history", action="store_true", help="the ordered history corpus (ADR 0010)"
    )
    classify = commands.add_parser("classify", help="classify one local invoice PNG")
    classify.add_argument("image", type=Path)
    evaluate = commands.add_parser("evaluate", help="measure the generated pilot against truth")
    evaluate.add_argument("--input-dir", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "generate":
        generate_pilot(args.output, seed=args.seed)
        print(f"Generated 20 synthetic invoices in {args.output}")
        return
    if args.command == "generate-v1":
        composition = "full" if args.full else "history" if args.history else "demo"
        generate_v1(args.output, seed=args.seed, composition=composition)
        print(f"Generated the {composition} batch in {args.output}")
        return
    if args.command == "evaluate":
        report: dict[str, object] = evaluate_pilot(args.input_dir)
    else:
        extraction, result = classify_image(args.image)
        report = {
            "fields": extraction.fields.model_dump(),
            "evidence": {key: value.model_dump() for key, value in extraction.evidence.items()},
            "classification": result.model_dump(),
        }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
