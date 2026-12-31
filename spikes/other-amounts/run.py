"""Read pages with today's prompt and with one that also asks for other amounts.

    python spikes/other-amounts/run.py <drawn_dir> <plain_corpus_dir> <output_dir> [pages]

``plain_corpus_dir``: generator v1 pages, of which only dev-split ones are used, to see
whether asking for more makes the ordinary fields worse. Each reading is saved, so a rerun
carries on. ``pages`` limits how many are read, for a timing check.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from invoice_processing import vision
from invoice_processing.ocr import RapidOcrReader

MODEL = "qwen3-vl:4b-instruct"
PLAIN_PAGES = 40


class OtherAmount(BaseModel):
    label: str = Field(description="The label exactly as printed")
    amount: float = Field(description="The amount in dollars")


class WiderFields(vision.VisionFields):
    # Last, so the ordinary fields are written before it.
    other_amounts: list[OtherAmount] = Field(default_factory=list[OtherAmount])


WIDER_PROMPT = vision.PROMPT.replace(
    "- Use null for any field",
    "- other_amounts: every other labelled amount printed outside the item table that is not\n"
    "  already in a field above, such as an earlier balance, a payment or deposit received, a\n"
    "  commission, or a gross or net amount. Copy each label exactly as printed.\n"
    "- Use null for any field",
)


class _Client:
    """Passes the call on with the wider prompt and schema, so both arms share the rest."""

    def __init__(self, client: Any) -> None:
        self._create = client.chat.completions.create
        self.chat = self.completions = self

    def create(self, **call: Any) -> Any:
        call["response_model"] = WiderFields
        call["messages"][0]["content"][0]["text"] = WIDER_PROMPT
        return self._create(**call)


def main(drawn_dir: str, plain_dir: str, output_dir: str, limit: str = "1000") -> None:
    assert WIDER_PROMPT != vision.PROMPT
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    plain = [
        path.with_suffix(".png")
        for path in sorted(Path(plain_dir).glob("inv-*.json"))
        if json.loads(path.read_text(encoding="utf-8"))["split"] == "dev"
    ][:PLAIN_PAGES]
    pages = [*sorted(Path(drawn_dir).glob("*.png")), *plain][: int(limit)]
    client = vision.ollama_client()
    arms = {
        "today": vision.VisionReader(client, MODEL),
        "wider": vision.VisionReader(_Client(client), MODEL),
    }
    ocr = RapidOcrReader()
    for page in pages:
        target = output / f"{page.stem}.json"
        if target.exists():
            continue
        record: dict[str, Any] = {"id": page.stem, "ocr": [vars(line) for line in ocr.read(page)]}
        for arm, reader in arms.items():
            started = time.perf_counter()
            try:
                record[arm] = reader.read(page).model_dump()
            except Exception as error:
                record[arm] = None
                record[f"{arm}_error"] = type(error).__name__
            record[f"{arm}_seconds"] = round(time.perf_counter() - started, 1)
        target.write_text(json.dumps(record), encoding="utf-8")
        print(page.stem, record["today_seconds"], record["wider_seconds"], flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:])
